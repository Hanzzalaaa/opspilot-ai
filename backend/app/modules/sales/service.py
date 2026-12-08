"""Sales: a stateful agent per lead. Research, plan, policy, act; then the same loop on every reply.

The model proposes the next action (agents.sales.plan). modules.sales.policy decides whether it runs.
"""

import csv
import hashlib
import io
import ipaddress
import re
import socket
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import integrations
from app.agents import sales as agents
from app.config import get_settings
from app.core import Duplicate, audit, current_run, execution, notify, on_decision, request_approval, retryable
from app.integrations.crm_api import CrmError, CrmRejected
from app.models import (
    ApprovalRequest,
    Call,
    Conversation,
    CrmSync,
    KnowledgeBase,
    Lead,
    LlmUsage,
    Meeting,
    ScheduledAction,
    Workflow,
    WorkflowExecution,
    now,
)
from app.modules.sales import policy
from app.security import Principal
from app.shared import enqueue, free_slots, is_free, send_email, show_time

M = "sales"
OUTREACH = "sales.outreach"
MEETING_MINUTES = 30
TOOLS = ["email_send", "voice_call", "calendar_availability", "calendar_booking", "knowledge_search", "crm_update", "schedule", "notify"]


def lead_dict(lead: Lead) -> dict[str, Any]:
    return {
        "id": lead.id, "name": lead.name, "title": lead.title, "company": lead.company, "email": lead.email,
        "consent_email": lead.consent_email, "consent_voice": lead.consent_voice,
    }


def autonomy_level(db: Session) -> int:
    wf = db.get(Workflow, OUTREACH)
    return int((wf.config or {}).get("autonomy_level", 2)) if wf else 2


def set_autonomy(db: Session, level: int, who: Principal) -> int:
    if level not in (0, 1, 2, 3):
        raise HTTPException(422, "level must be 0, 1, 2 or 3")
    wf = db.get(Workflow, OUTREACH)
    if wf is None:
        wf = Workflow(key=OUTREACH, name="Sales outreach", module=M, config={})
        db.add(wf)
    wf.config = {**(wf.config or {}), "autonomy_level": level}
    audit(db, who.id, "autonomy.changed", "workflow", OUTREACH, level=level)
    db.commit()
    return level


# ------------------------------------------------------------------ ingestion


def ingest(db: Session, data: dict[str, Any], source: str, key: str | None = None) -> dict[str, Any]:
    email = (data.get("email") or "").strip().lower() or None
    try:
        with execution(db, "sales.ingest", M, key=key, input={"email": email, "company": data.get("company"), "source": source}) as run:
            before = db.scalar(select(Lead).where(Lead.email == email)) if email else None
            if before is not None:
                history = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.party_id == before.id))
                run.entity("lead", before.id)
                run.event("duplicate_lead", lead=before.id, history=history)
                out = {"lead_id": before.id, "duplicate": True, "status": before.status, "history_messages": history}
                run.row.result = out
                return out
            lead = Lead(
                name=data.get("name") or "", email=email, phone=data.get("phone"), company=data.get("company") or "",
                website=data.get("website"), title=data.get("title") or "", source=source,
                timezone=data.get("timezone") or "UTC", consent_email=bool(data.get("consent_email")),
                consent_voice=bool(data.get("consent_voice")),
            )
            db.add(lead)
            db.flush()
            run.entity("lead", lead.id)
            run.event("lead_created", lead=lead.id, source=source)
            audit(db, "system", "lead.created", "lead", lead.id, source=source)
            queue_crm(db, lead, "contact")
            out = {"lead_id": lead.id, "duplicate": False, "status": lead.status}
            run.row.result = out
    except Duplicate as d:
        return {**d.execution.result, "replayed": True}
    enqueue("process_lead", lead.id)
    return out


def import_csv(db: Session, data: bytes) -> dict[str, Any]:
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    out = [ingest(db, {**r, "consent_email": str(r.get("consent_email", "")).lower() in ("1", "true", "yes"), "consent_voice": str(r.get("consent_voice", "")).lower() in ("1", "true", "yes")}, "csv") for r in rows]
    return {"rows": len(rows), "created": sum(not o["duplicate"] for o in out), "duplicates": sum(o["duplicate"] for o in out)}


# ------------------------------------------------------------------ research


def _public(url: str) -> bool:
    """Only public http(s) addresses are fetched: never localhost or a private network."""
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        return all(ipaddress.ip_address(info[4][0]).is_global for info in socket.getaddrinfo(parts.hostname, None))
    except (OSError, ValueError):
        return False


def fetch_site(url: str) -> str:
    """The visible text of a company's home page, or "" when it cannot be read."""
    if not url.startswith("http"):
        url = "https://" + url
    if not _public(url):
        return ""
    try:
        r = httpx.get(url, timeout=8, follow_redirects=True, headers={"User-Agent": "OpsPilotResearch/0.1"})
        if r.status_code >= 400 or "html" not in r.headers.get("content-type", ""):
            return ""
    except httpx.HTTPError:
        return ""
    text = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", r.text)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()[:20000]


# ------------------------------------------------------------------ the agent loop


class State(TypedDict, total=False):
    lead_id: str
    intent: str | None
    intent_detail: dict[str, Any]
    replying: bool
    action: dict[str, Any]
    decision: dict[str, Any]
    outcome: dict[str, Any]


def _db() -> Session:
    return current_run().db


def _research(state: State) -> State:
    db, run = _db(), current_run()
    lead = db.get(Lead, state["lead_id"])
    if lead.research:
        return {}
    text = fetch_site(lead.website) if lead.website else ""
    out = agents.research(lead_dict(lead), text, lead.website)
    lead.research = out.model_dump()
    lead.status = "RESEARCHED"
    run.event("research_completed" if out.research_status == "completed" else "research_partial", facts=len(out.verified_facts), sources=out.source_urls)
    db.commit()
    return {}


def _history(db: Session, lead: Lead) -> list[dict[str, Any]]:
    rows = db.scalars(select(Conversation).where(Conversation.party_id == lead.id).order_by(Conversation.at))
    return [{"direction": r.direction, "channel": r.channel, "subject": r.subject, "body": r.body} for r in rows]


def _plan(state: State) -> State:
    db, run = _db(), current_run()
    lead = db.get(Lead, state["lead_id"])
    history = _history(db, lead)
    detail = state.get("intent_detail") or {}
    question = detail.get("question") or (history[-1]["body"] if history and history[-1]["direction"] == "in" else "")
    # A question is answered from what matches it; a first message still needs to know what we sell.
    hits = integrations.vectors().search(agents.PRODUCT_COLLECTION, question or "what the product does and who it is for", limit=3)
    scheduled = [a.kind for a in db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead.id, ScheduledAction.status == "pending"))]
    action = agents.plan(
        {
            "lead": lead_dict(lead), "research": lead.research, "crm_stage": lead.status, "history": history,
            "intent": state.get("intent"), "scheduled": scheduled, "autonomy_level": autonomy_level(db),
            "knowledge": "\n".join(h["text"] for h in hits), "tools": TOOLS, **detail,
        }
    )
    plain = action.model_dump()
    lead.next_action = {"lead_id": lead.id, **{k: plain[k] for k in ("next_action", "reason", "required_tools", "requires_approval")}}
    run.event("action_proposed", action=action.next_action, reason=action.reason)
    db.commit()
    return {"action": plain}


def facts(lead: Lead) -> policy.LeadFacts:
    return policy.LeadFacts(lead.status, lead.consent_email, lead.consent_voice, lead.blacklisted, lead.timezone, lead.email, lead.phone)


def check(db: Session, lead: Lead, action: dict[str, Any], replying: bool, approved: bool = False) -> policy.Decision:
    s = get_settings()
    week_ago = now() - timedelta(days=7)
    sent = db.scalar(select(func.count()).select_from(Conversation).where(Conversation.party_id == lead.id, Conversation.direction == "out", Conversation.at >= week_ago)) or 0
    digest = _digest(action)
    already = bool(digest) and any((c.meta or {}).get("digest") == digest for c in db.scalars(select(Conversation).where(Conversation.party_id == lead.id, Conversation.direction == "out")))
    return policy.evaluate(
        action["next_action"], facts(lead),
        policy.Context(
            now=now(), autonomy_level=autonomy_level(db), outreach_last_7_days=sent, already_sent=already,
            replying=replying, planner_wants_approval=bool(action.get("requires_approval")), approved_by_human=approved,
            quiet_start_hour=s.quiet_start_hour, quiet_end_hour=s.quiet_end_hour, max_per_week=s.outreach_max_per_week,
            voice_test_number=s.voice_test_number,
        ),
    )


def _digest(action: dict[str, Any]) -> str:
    body = action.get("email_body")
    return hashlib.sha256(f"{action.get('email_subject')}\n{body}".encode()).hexdigest()[:24] if body else ""


def _policy(state: State) -> State:
    db, run = _db(), current_run()
    lead = db.get(Lead, state["lead_id"])
    decision = check(db, lead, state["action"], bool(state.get("replying")))
    run.event("policy_validated" if decision.allowed else "policy_blocked", "ok" if decision.allowed else "blocked", **decision.as_dict())
    return {"decision": decision.as_dict()}


def _act(state: State) -> State:
    db, run = _db(), current_run()
    lead = db.get(Lead, state["lead_id"])
    action, decision = state["action"], state["decision"]
    name = action["next_action"]
    if not decision["allowed"]:
        audit(db, "policy", "action.blocked", "lead", lead.id, action=name, blocked_by=decision["blocked_by"])
        if decision["retry_at"]:
            db.add(ScheduledAction(module=M, kind="replan", entity_type="lead", entity_id=lead.id, due_at=datetime.fromisoformat(decision["retry_at"]), payload={"why": "quiet_hours"}))
        elif "no_email_address" in decision["blocked_by"]:
            lead.status = "MANUAL_REVIEW"
            notify(db, "sdr", M, f"{lead.name or lead.company}: contact details need checking")
        return {"outcome": {"executed": False, "blocked_by": decision["blocked_by"]}}
    if decision["requires_approval"]:
        lead.status = "OUTREACH_PREPARED" if lead.status in ("NEW", "RESEARCHED") else lead.status
        approval = request_approval(
            db, M, "outreach", "lead", lead.id, f"{name.replace('_', ' ').title()}: {lead.name} at {lead.company}",
            "sales_manager", ["approve", "reject"], {"action": action, "replying": bool(state.get("replying")), "research": lead.research},
        )
        run.event("approval_requested", approval=approval.id, action=name)
        run.waiting()
        return {"outcome": {"executed": False, "approval_id": approval.id}}
    return {"outcome": perform(db, lead, action)}


def _graph():
    g = StateGraph(State)
    for name, fn in (("research", _research), ("plan", _plan), ("policy", _policy), ("act", _act)):
        g.add_node(name, fn)
    g.add_edge(START, "research")
    g.add_edge("research", "plan")
    g.add_edge("plan", "policy")
    g.add_edge("policy", "act")
    g.add_edge("act", END)
    return g.compile()


agent = _graph()


@retryable("sales.process")
def _retry_process(db: Session, input: dict[str, Any], attempts: int) -> None:
    process_lead(db, input["lead_id"], attempts=attempts)


def process_lead(
    db: Session, lead_id: str, intent: str | None = None, detail: dict[str, Any] | None = None, replying: bool = False,
    attempts: int = 1, workflow: str = "sales.process",
) -> dict[str, Any]:
    lead = db.get(Lead, lead_id)
    if lead is None or lead.status in ("UNSUBSCRIBED", "CLOSED"):
        return {"executed": False, "blocked_by": ["unsubscribed" if lead else "no_lead"]}
    try:
        with execution(db, workflow, M, "lead", lead.id, input={"lead_id": lead.id, "intent": intent}, attempts=attempts) as run:
            state = agent.invoke({"lead_id": lead.id, "intent": intent, "intent_detail": detail or {}, "replying": replying})
            run.row.result = state.get("outcome", {})
            return run.row.result
    except Exception:
        lead = db.get(Lead, lead_id)
        if lead.status in ("NEW", "RESEARCHED"):
            lead.status = "FAILED"
            db.commit()
        raise


# ------------------------------------------------------------------ doing an authorised action


def perform(db: Session, lead: Lead, action: dict[str, Any]) -> dict[str, Any]:
    run, name = current_run(), action["next_action"]
    out: dict[str, Any] = {"executed": True, "action": name}
    if name in policy.EMAIL:
        row = send_email(db, M, "lead", lead.id, lead.email, action["email_subject"] or "Hello", action["email_body"] or "", kind=name.lower())
        row.meta = {**row.meta, "digest": _digest(action)}
        lead.status = "CONTACTED" if lead.status in ("NEW", "RESEARCHED", "OUTREACH_PREPARED", "FOLLOW_UP_PENDING") else lead.status
        if action.get("follow_up_in_days"):
            _schedule_follow_up(db, lead, action["follow_up_in_days"])
        queue_crm(db, lead, "note", f"Email sent: {action['email_subject']}\n\n{action['email_body']}")
    elif name == "VOICE_CALL":
        from app.modules.voice import service as voice

        out["call_id"] = voice.start_call(db, lead)
        lead.status = "CONTACTED" if lead.status in ("NEW", "RESEARCHED", "OUTREACH_PREPARED") else lead.status
    elif name == "BOOK_MEETING":
        out.update(book_meeting(db, lead, action.get("proposed_slot"), "email"))
    elif name == "HUMAN_HANDOFF":
        lead.status = "HANDED_OFF"
        notify(db, "sdr", M, f"Handoff: {lead.name} at {lead.company}", action.get("reason", ""), f"/sales?lead={lead.id}")
        queue_crm(db, lead, "note", f"Handed to a sales representative: {action.get('reason', '')}")
    elif name == "STOP_COMMUNICATION":
        unsubscribe(db, lead, "planner")
    elif name == "WAIT":
        _schedule_follow_up(db, lead, action.get("follow_up_in_days") or 7)
        lead.status = "FOLLOW_UP_PENDING"
    queue_crm(db, lead, "contact")
    audit(db, "ai:planner", f"action.{name.lower()}", "lead", lead.id, reason=action.get("reason"))
    if run:
        run.event("action_executed", action=name)
    db.commit()
    flush_crm(db)
    return out


def _schedule_follow_up(db: Session, lead: Lead, days: int) -> None:
    for old in db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead.id, ScheduledAction.kind == "follow_up", ScheduledAction.status == "pending")):
        old.status = "cancelled"
    db.add(ScheduledAction(module=M, kind="follow_up", entity_type="lead", entity_id=lead.id, due_at=now() + timedelta(days=max(1, int(days)))))


def book_meeting(db: Session, lead: Lead, wanted: str | None, via: str) -> dict[str, Any]:
    """Book the time the lead asked for when it is free; otherwise offer the next free times."""
    start = None
    if wanted:
        try:
            start = datetime.fromisoformat(wanted.replace("Z", "+00:00"))
            start = start if start.tzinfo else start.replace(tzinfo=UTC)
        except ValueError:
            start = None
    if start is None or start < datetime.now(UTC) or not is_free(start, start + timedelta(minutes=MEETING_MINUTES)):
        slots = free_slots(lead.timezone, MEETING_MINUTES, 3)
        if start is None and slots and via == "voice":
            return {"booked": False, "alternative_slots": [s.isoformat() for s in slots]}
        lines = "\n".join(f"  {show_time(s, lead.timezone)}  [{s.isoformat()}]" for s in slots)
        if lead.email and via == "email":
            send_email(db, M, "lead", lead.id, lead.email, "Times for a demo", f"Hi {lead.name.split()[0] if lead.name else 'there'},\n\n" + ("That time is taken, sorry. " if start else "") + f"These times are open:\n\n{lines}\n\nReply with the one that suits you.\n\n{get_settings().company_name} team", kind="slots")
        if run := current_run():
            run.event("alternative_slots_offered", wanted=wanted, slots=len(slots))
        return {"booked": False, "alternative_slots": [s.isoformat() for s in slots]}
    end = start + timedelta(minutes=MEETING_MINUTES)
    event = integrations.google().create_event(f"Demo: {lead.company} x {get_settings().company_name}", f"Lead {lead.id}: {lead.name} ({lead.title})", start, end, [lead.email] if lead.email else [])
    meeting = Meeting(lead_id=lead.id, starts_at=start, ends_at=end, calendar_event_id=event["id"], meeting_link=event["link"], booked_via=via)
    db.add(meeting)
    lead.status = "MEETING_BOOKED"
    for pending in db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead.id, ScheduledAction.status == "pending")):
        pending.status = "cancelled"
    if lead.email:
        send_email(db, M, "lead", lead.id, lead.email, "Your demo is booked", f"Hi {lead.name.split()[0] if lead.name else 'there'},\n\nYour demo is booked for {show_time(start, lead.timezone)}.\nJoin: {event['link']}\n\n{get_settings().company_name} team", kind="confirmation")
    notify(db, "account_executive", M, f"Meeting booked: {lead.name} at {lead.company}", show_time(start, None), f"/sales?lead={lead.id}")
    queue_crm(db, lead, "note", f"Meeting booked for {start.isoformat()} ({via})")
    audit(db, f"ai:{via}", "meeting.booked", "lead", lead.id, start=start.isoformat(), event=event["id"])
    if run := current_run():
        run.event("calendar_event_created", event=event["id"], start=start.isoformat())
    db.flush()
    return {"booked": True, "meeting_id": meeting.id, "starts_at": start.isoformat(), "meeting_link": event["link"]}


@on_decision("outreach")
def _outreach_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    lead = db.get(Lead, approval.entity_id)
    if approval.decision != "approve":
        lead.status = "MANUAL_REVIEW"
        return {"executed": False}
    action = approval.payload["action"]
    with execution(db, "sales.approved_action", M, "lead", lead.id, input={"approval": approval.id}) as run:
        # Approval answers "may the AI do this"; every other policy still applies at the moment of sending.
        decision = check(db, lead, action, bool(approval.payload.get("replying")), approved=True)
        if not decision.allowed:
            run.event("policy_blocked", "blocked", **decision.as_dict())
            audit(db, "policy", "action.blocked", "lead", lead.id, action=action["next_action"], blocked_by=decision.blocked_by)
            return {"executed": False, "blocked_by": decision.blocked_by}
        return perform(db, lead, action)


# ------------------------------------------------------------------ replies


def inbound(db: Session, sender: str, subject: str, body: str, channel: str = "email", key: str | None = None) -> dict[str, Any]:
    lead = db.scalar(select(Lead).where(Lead.email == sender.strip().lower()))
    if lead is None:
        return {"handled": False, "reason": "no lead with this address"}
    try:
        with execution(db, "sales.inbound", M, "lead", lead.id, key=key, input={"from": sender, "subject": subject}) as run:
            if agents.says_opt_out(f"{subject}\n{body}"):
                intent, detail = "unsubscribe", {}
            else:
                found = agents.classify_reply(body)
                intent, detail = found.intent, found.model_dump(exclude={"intent"})
            db.add(Conversation(module=M, party_type="lead", party_id=lead.id, channel=channel, direction="in", subject=subject, body=body, intent=intent))
            run.event("intent_identified", intent=intent)
            if lead.status in ("CONTACTED", "FOLLOW_UP_PENDING", "OUTREACH_PREPARED"):
                lead.status = "RESPONDED"
            if intent in ("interested", "meeting_request"):
                lead.status = "QUALIFIED"
            db.commit()
            if intent == "unsubscribe":
                unsubscribe(db, lead, "lead")
                out = {"handled": True, "intent": intent, "executed": True, "action": "STOP_COMMUNICATION"}
                run.row.result = out
                return out
    except Duplicate as d:
        return {**d.execution.result, "replayed": True}
    result = process_lead(db, lead.id, intent, detail, replying=True, workflow="sales.respond")
    return {"handled": True, "intent": intent, **result}


def unsubscribe(db: Session, lead: Lead, by: str) -> None:
    """Everything planned for this lead is cancelled, now and for good."""
    lead.status, lead.consent_email, lead.consent_voice = "UNSUBSCRIBED", False, False
    cancelled = 0
    for pending in db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead.id, ScheduledAction.status == "pending")):
        pending.status = "cancelled"
        cancelled += 1
    for approval in db.scalars(select(ApprovalRequest).where(ApprovalRequest.entity_id == lead.id, ApprovalRequest.status == "pending")):
        approval.status, approval.decision, approval.note = "decided", "cancelled", "lead unsubscribed"
    audit(db, by, "lead.unsubscribed", "lead", lead.id, cancelled_actions=cancelled)
    queue_crm(db, lead, "contact")
    queue_crm(db, lead, "note", "Unsubscribed: all outreach stopped")
    if run := current_run():
        run.event("unsubscribed", cancelled_actions=cancelled)
    db.commit()
    flush_crm(db)


def due_action(db: Session, action: ScheduledAction) -> None:
    process_lead(db, action.entity_id, workflow="sales.follow_up")


# ------------------------------------------------------------------ CRM


def queue_crm(db: Session, lead: Lead, kind: str, text: str = "") -> None:
    payload = {"text": text, "at_ms": int(now().timestamp() * 1000)} if kind == "note" else {}
    db.add(CrmSync(lead_id=lead.id, kind=kind, payload=payload))


def flush_crm(db: Session) -> dict[str, int]:
    """Send what is waiting, oldest first. When the CRM is down everything stays queued for the next run; a record
    the CRM refuses is marked failed and does not hold up the ones behind it."""
    crm, sent = integrations.crm(), 0
    waiting = list(db.scalars(select(CrmSync).where(CrmSync.status == "pending").order_by(CrmSync.id)))
    for item in waiting:
        lead = db.get(Lead, item.lead_id)
        try:
            if item.kind == "contact" or not lead.crm_id:
                lead.crm_id = crm.upsert_contact(lead.email, _crm_contact(lead))
            if item.kind == "note":
                try:
                    crm.add_note(lead.crm_id, item.payload["text"], item.payload["at_ms"])
                except CrmRejected:  # the contact was deleted in the CRM since we last saw it: make it again, once
                    lead.crm_id = crm.upsert_contact(lead.email, _crm_contact(lead))
                    crm.add_note(lead.crm_id, item.payload["text"], item.payload["at_ms"])
            item.status = "synced"
            sent += 1
        except CrmRejected as e:  # this record is the problem, not the CRM: set it aside and go on
            item.attempts += 1
            item.status, item.error = "failed", str(e)[:300]
        except CrmError as e:
            item.attempts += 1
            item.error = str(e)[:300]
            break
    db.commit()
    return {"synced": sent, "waiting": len(waiting) - sent}


def _crm_contact(lead: Lead) -> dict[str, str]:
    first, _, last = lead.name.partition(" ")
    return {"firstname": first, "lastname": last, "company": lead.company, "jobtitle": lead.title, "phone": lead.phone or "", "hs_lead_status": _crm_status(lead.status)}


def _crm_status(status: str) -> str:
    return {"NEW": "NEW", "RESEARCHED": "NEW", "OUTREACH_PREPARED": "OPEN", "CONTACTED": "ATTEMPTED_TO_CONTACT", "RESPONDED": "CONNECTED", "QUALIFIED": "OPEN_DEAL", "MEETING_BOOKED": "OPEN_DEAL", "HANDED_OFF": "IN_PROGRESS", "UNSUBSCRIBED": "UNQUALIFIED"}.get(status, "OPEN")


# ------------------------------------------------------------------ knowledge and reporting


def add_knowledge(db: Session, title: str, text: str, ref: str) -> int:
    n = integrations.vectors().index(agents.PRODUCT_COLLECTION, ref, text, title)
    kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.collection == agents.PRODUCT_COLLECTION))
    if kb is None:
        kb = KnowledgeBase(name="Product knowledge", module=M, collection=agents.PRODUCT_COLLECTION)
        db.add(kb)
    kb.chunks = (kb.chunks or 0) + n
    db.commit()
    return n


def report(db: Session, days: int = 1) -> dict[str, Any]:
    since = now() - timedelta(days=days)

    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    emails = count(Conversation, Conversation.module == M, Conversation.direction == "out", Conversation.channel == "email", Conversation.at >= since)
    calls = count(Call, Call.started_at >= since)
    contacted = db.scalar(select(func.count(func.distinct(Conversation.party_id))).where(Conversation.module == M, Conversation.direction == "out", Conversation.at >= since)) or 0
    replied = db.scalar(select(func.count(func.distinct(Conversation.party_id))).where(Conversation.module == M, Conversation.direction == "in", Conversation.at >= since)) or 0
    llm = float(db.scalar(select(func.coalesce(func.sum(LlmUsage.cost_usd), 0)).where(LlmUsage.module == M, LlmUsage.at >= since)) or 0)
    voice = float(db.scalar(select(func.coalesce(func.sum(Call.cost_usd), 0)).where(Call.started_at >= since)) or 0)
    interactions = emails + calls
    return {
        "period_days": days,
        "leads_processed": count(Lead, Lead.created_at >= since),
        "outreach_executed": {"emails": emails, "calls": calls},
        "response_rate": round(replied / contacted, 3) if contacted else None,
        "meetings_booked": count(Meeting, Meeting.created_at >= since),
        "pending_follow_ups": count(ScheduledAction, ScheduledAction.module == M, ScheduledAction.status == "pending"),
        "cost_per_interaction_usd": round((llm + voice) / interactions, 4) if interactions else None,
        "cost_usd": {"llm": round(llm, 4), "voice": round(voice, 4)},
        "failed_executions": count(WorkflowExecution, WorkflowExecution.module == M, WorkflowExecution.status == "failed", WorkflowExecution.started_at >= since),
        "crm_updates_waiting": count(CrmSync, CrmSync.status == "pending"),
    }
