"""The sales voice agent: placing the call, the tools it has during it, and what is kept afterwards."""

import asyncio
import json
import logging
import time
from decimal import Decimal
from typing import Any

import jwt
import websockets
from sqlalchemy.orm import Session

from app import integrations
from app.agents import sales as agents
from app.config import Settings, get_settings
from app.core import audit, execution
from app.db import session
from app.integrations.phone_api import stream_twiml
from app.models import Call, Conversation, Lead, now
from app.modules.voice.bridge import LiveBridge, check_token, make_token

log = logging.getLogger("opspilot.voice")
M = "sales"


class NotAuthorised(Exception):
    pass


def start_call(db: Session, lead: Lead) -> str:
    """Ring the lead. Whatever the planner or the policy said, the only number ever rung is VOICE_TEST_NUMBER."""
    s = get_settings()
    if not s.voice_test_number or lead.phone != s.voice_test_number:
        raise NotAuthorised("outbound calls go only to the authorised test number")
    call = Call(lead_id=lead.id)
    db.add(call)
    db.flush()
    call.twilio_sid = integrations.phone().place_call(lead.phone, s.twilio_from_number, _stream_twiml(call.id, s), f"{s.public_url.rstrip('/')}/api/voice/status")
    audit(db, "ai:voice", "call.placed", "lead", lead.id, call=call.id)
    db.commit()
    return call.id


def _stream_twiml(call_id: str, s: Settings) -> str:
    ws = s.public_url.rstrip("/").replace("https://", "wss://").replace("http://", "ws://") + "/api/voice/stream"
    return stream_twiml(ws, {"token": make_token(call_id, s.stream_secret), "call": call_id})


def start_browser_call(db: Session, lead: Lead, who: str) -> dict[str, str]:
    """A call the person takes in the dashboard, with the computer's microphone. No phone rings and no number is
    dialled. Returns the call and a five-minute Twilio token that can do one thing: open that call."""
    s = get_settings()
    if not (s.twilio_api_key_sid and s.twilio_api_key_secret and s.twilio_twiml_app_sid):
        raise NotAuthorised("browser calls need TWILIO_API_KEY_SID, TWILIO_API_KEY_SECRET and TWILIO_TWIML_APP_SID")
    call = Call(lead_id=lead.id, direction="browser")
    db.add(call)
    db.flush()
    at = int(time.time())
    token = jwt.encode(
        {
            "jti": f"{s.twilio_api_key_sid}-{at}", "iss": s.twilio_api_key_sid, "sub": s.twilio_account_sid, "iat": at, "exp": at + 300,
            "grants": {"identity": f"opspilot-{who}", "voice": {"outgoing": {"application_sid": s.twilio_twiml_app_sid}}},
        },
        s.twilio_api_key_secret, algorithm="HS256", headers={"cty": "twilio-fpa;v=1"},
    )
    audit(db, who, "call.browser_started", "lead", lead.id, call=call.id)
    db.commit()
    return {"call_id": call.id, "token": token}


def browser_twiml(db: Session, call_id: str, twilio_sid: str) -> str | None:
    """Twilio asks what to do with the browser's call: connect it to the agent, once, if we started it."""
    call = db.get(Call, call_id)
    if call is None or call.direction != "browser" or call.status != "queued" or call.twilio_sid:
        return None
    call.twilio_sid = twilio_sid
    db.commit()
    return _stream_twiml(call.id, get_settings())


# ------------------------------------------------------------------ the tools GPT-6 Luna may call


def _fn(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function", "name": name, "description": description, "strict": True,
        "parameters": {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False},
    }


_text = {"type": "string"}
_maybe = {"type": ["string", "null"]}
TOOLS = [
    _fn("search_knowledge", "Look up product facts before answering any product, pricing or capability question.", {"query": _text}),
    _fn("qualify_lead", "Record what the lead said about their need, timeline, budget and decision role. Null for anything not said.", {"need": _maybe, "timeline": _maybe, "budget": _maybe, "decision_role": _maybe}),
    _fn("offer_slots", "Get the next free meeting times to read out to the lead.", {}),
    _fn("book_meeting", "Book a demo at one of the offered times, once the lead has agreed to it. slot is the ISO time exactly as offer_slots returned it.", {"slot": _text}),
    _fn("hand_over", "The lead asks for a person, or asks something you cannot handle. A sales representative will follow up.", {"reason": _text}),
    _fn("opt_out", "The lead asks not to be contacted again.", {}),
    _fn("hang_up", "End the call, only after you have said goodbye and the lead is done.", {"reason": _text}),
]


def run_tool(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """One tool, on its own database session (it runs in a worker thread during the call)."""
    from app.modules.sales import service as sales
    from app.shared import free_slots, show_time

    with session() as db:
        call = db.get(Call, call_id)
        lead = db.get(Lead, call.lead_id)
        if name == "search_knowledge":
            hits = integrations.vectors().search(agents.PRODUCT_COLLECTION, args.get("query", ""), limit=3)
            return {"ok": True, "facts": [h["text"][:500] for h in hits]} if hits else {"ok": True, "facts": [], "note": "Nothing found. Say a colleague will follow up with the answer."}
        if name == "qualify_lead":
            lead.qualification = {**(lead.qualification or {}), **{k: v for k, v in args.items() if v}}
            db.commit()
            return {"ok": True}
        if name == "offer_slots":
            slots = free_slots(lead.timezone, sales.MEETING_MINUTES, 3)
            return {"ok": True, "slots": [{"slot": s.isoformat(), "say": show_time(s, lead.timezone)} for s in slots]}
        if name == "book_meeting":
            out = sales.book_meeting(db, lead, args.get("slot"), "voice")
            db.commit()
            # A link is no use read aloud: the agent says where it went, and the email carries it.
            heard = {k: v for k, v in out.items() if k not in ("link", "meeting_link")}
            return {"ok": out["booked"], **heard, **({"say": "It is booked. The invite and the link are in your email."} if out["booked"] else {})}
        if name == "hand_over":
            sales.perform(db, lead, {"next_action": "HUMAN_HANDOFF", "reason": f"On a call: {args.get('reason', '')}"})
            return {"ok": True, "say": "A colleague will follow up shortly."}
        if name == "opt_out":
            sales.unsubscribe(db, lead, "lead")
            return {"ok": True, "say": "You will not be contacted again."}
        if name == "hang_up":
            return {"ok": True}
        return {"ok": False, "error": f"unknown tool {name}"}


def prompts(s: Settings, lead: Lead) -> tuple[str, str, str]:
    """(the voice model's instructions, the backend's instructions, the opening line)."""
    first = lead.name.split()[0] if lead.name else "there"
    facts = "; ".join((lead.research or {}).get("verified_facts", [])[:3]) or "nothing verified"
    about = f"You are calling {lead.name or 'a lead'}, {lead.title or 'a contact'} at {lead.company or 'their company'}. Verified facts about them: {facts}."
    voice = (
        f"You are a friendly, concise sales development representative for {s.company_name}, on a phone call. {about} "
        "Speak in short natural sentences, one question at a time, and let the lead interrupt. Your goal: learn "
        "whether automating recruitment, sales follow-up or finance operations is useful to them, and offer a "
        "30-minute demo. Hand anything that needs a fact, a booking or an action to your backend; never invent "
        "product facts, prices or meeting times. If they are not interested, thank them and end the call. "
        "You are an AI assistant: say so if asked."
    )
    backend = (
        f"You act for a voice agent of {s.company_name} during a live sales call. {about} Use the tools; answer in one "
        "or two short sentences for the agent to say. search_knowledge before any product answer. qualify_lead "
        "whenever the lead states need, timeline, budget or role. To book: offer_slots, read the times, and only "
        "after the lead agrees to one, book_meeting with that slot. opt_out if they ask not to be contacted. "
        "Never read a link or a web address aloud; say it has been sent by email. "
        "hand_over for anything else you cannot do. hang_up only after goodbyes."
    )
    opening = f"Hi {first}, this is the AI assistant from {s.company_name}. Do you have a minute?"
    return voice, backend, opening


# ------------------------------------------------------------------ the stream


async def connect_live() -> Any:
    s = get_settings()
    return await websockets.connect(s.live_url, additional_headers={"Authorization": f"Bearer {s.openai_api_key}"}, max_size=None)


async def handle_stream(twilio: Any, connect=connect_live) -> str | None:
    """One Twilio media stream, from its first message to the saved record. Returns the call id, or None if refused."""
    s = get_settings()
    first: dict[str, Any] = {}
    for _ in range(5):  # "connected" comes first, then "start"
        first = json.loads(await twilio.receive_text())
        if first.get("event") == "start":
            break
    else:
        return None
    params = first["start"].get("customParameters") or {}
    call_id = params.get("call", "")
    if not check_token(params.get("token", ""), call_id, s.stream_secret):
        log.warning("stream refused: bad token")
        return None
    with session() as db:
        call = db.get(Call, call_id)
        if call is None or call.status not in ("queued", "in_progress"):
            return None
        lead = db.get(Lead, call.lead_id)
        voice, backend, opening = prompts(s, lead)
        call.status = "in_progress"
        db.commit()

    async def tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(run_tool, call_id, name, args)

    bridge = LiveBridge(s, twilio, connect, voice, backend, TOOLS, tool, opening)
    await bridge.run(first)
    if bridge.ended_by != "caller":
        # Our side ended it: hang up through Twilio, or the TwiML after <Connect> would play its lost-connection line.
        sid = first["start"].get("callSid", "")
        try:
            await asyncio.to_thread(integrations.phone().end_call, sid)
        except Exception as e:  # noqa: BLE001 - the record is saved whether or not the hang-up reached Twilio
            log.warning("could not end call %s: %s", sid, e)
    await asyncio.to_thread(finish, call_id, bridge)
    return call_id


def call_cost(s: Settings, usage: dict[str, Any]) -> float:
    """Dollars for one call: GPT-Live by the minute, its backend by tokens, Twilio's minutes and media stream."""
    minutes = float(usage.get("live_seconds") or 0) / 60
    tokens = int(usage.get("backend_in") or 0) * s.cost_text_in + int(usage.get("backend_out") or 0) * s.cost_text_out
    return minutes * (s.cost_live_per_minute + s.cost_call_out_per_minute + s.cost_stream_per_minute) + tokens / 1_000_000


def finish(call_id: str, bridge: LiveBridge) -> None:
    """Keep the transcript, tools, usage and cost; summarise; update the lead and the CRM."""
    from app.modules.sales import service as sales

    s = get_settings()
    with session() as db:
        call = db.get(Call, call_id)
        lead = db.get(Lead, call.lead_id)
        with execution(db, "sales.voice_call", M, "lead", lead.id, input={"call": call.id}) as run:
            call.transcript, call.tool_calls, call.usage = bridge.transcript, bridge.tool_calls, bridge.usage
            call.duration_s = round(float(bridge.usage.get("live_seconds") or 0))
            call.cost_usd = Decimal(str(round(call_cost(s, bridge.usage), 6)))
            call.status = "failed" if bridge.error and not bridge.transcript else "completed"
            call.ended_at = now()
            run.event("call_ended", ended_by=bridge.ended_by, turns=len(bridge.transcript), tools=[t["tool"] for t in bridge.tool_calls], error=bridge.error or None)
            booked = any(t["tool"] == "book_meeting" and t["result"].get("booked") for t in bridge.tool_calls)
            handed = any(t["tool"] == "hand_over" for t in bridge.tool_calls)
            summary = agents.summarise_call(bridge.transcript, booked)
            call.summary, call.outcome = summary.summary, "handed_over" if handed and not booked else summary.outcome
            text = "\n".join(f"{t['speaker']}: {t['text']}" for t in bridge.transcript)
            db.add(Conversation(module=M, party_type="lead", party_id=lead.id, channel="voice", direction="out", subject=f"Call: {call.outcome}", body=text, meta={"call": call.id, "cost_usd": float(call.cost_usd), "summary": call.summary}))
            if call.status == "completed" and not bridge.transcript and lead.status == "CONTACTED":
                # Disconnected before anything was said: the planner looks again tomorrow (policy decides what it may do).
                sales._schedule_follow_up(db, lead, 1)
            elif call.outcome == "interested" and lead.status in ("CONTACTED", "RESPONDED"):
                lead.status = "QUALIFIED"
            sales.queue_crm(db, lead, "note", f"Voice call ({call.duration_s}s, ${call.cost_usd}): {call.summary}\nNext step: {summary.next_step}")
            sales.queue_crm(db, lead, "contact")
            run.row.result = {"call": call.id, "outcome": call.outcome, "cost_usd": float(call.cost_usd)}
        sales.flush_crm(db)
