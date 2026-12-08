"""PRD 02 acceptance criteria (the first ten tests, in the PRD's order) and edge cases."""

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import integrations
from app.models import AuditLog, Call, Conversation, CrmSync, Lead, Meeting, ScheduledAction, WorkflowExecution
from app.modules.sales import policy
from app.modules.sales import service as sales_service
from app.modules.voice import bridge as bridge_module
from app.modules.voice import service as voice
from tests.conftest import SERVICE, decide, pending

FARAH = {
    "name": "Farah Example", "email": "farah@demo-technologies.example", "company": "Demo Technologies",
    "website": "https://demo-technologies.example", "title": "Head of Operations", "timezone": "Europe/London",
    "consent_email": True, "consent_voice": False,
}
TEST_NUMBER = "+15550001111"


def level(client, auth, n):
    assert client.put("/api/sales/settings/autonomy", json={"level": n}, headers=auth("sales_manager")).status_code == 200


def new_lead(client, key="hook-1", **changes):
    r = client.post("/api/sales/leads/webhook", json={**FARAH, **changes}, headers={**SERVICE, "Idempotency-Key": key})
    assert r.status_code == 200, r.text
    return r.json()["lead_id"]


def reply(client, body, sender=FARAH["email"]):
    r = client.post("/api/sales/inbound", json={"from": sender, "subject": "Re: hello", "body": body}, headers=SERVICE)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ acceptance criteria


def test_1_new_lead_webhook_triggers_the_workflow(client, db):
    lead_id = new_lead(client)
    keys = [e.workflow_key for e in db.scalars(select(WorkflowExecution).where(WorkflowExecution.entity_id == lead_id).order_by(WorkflowExecution.started_at))]
    assert keys == ["sales.ingest", "sales.process"]


def test_2_research_is_structured_with_facts_apart_from_assumptions(client, db):
    research = db.get(Lead, new_lead(client)).research
    assert research["research_status"] == "completed" and research["company"] == "Demo Technologies"
    assert research["source_urls"] == ["https://demo-technologies.example"]
    assert any("300 logistics teams" in f for f in research["verified_facts"])
    assert research["assumptions"] and not set(research["assumptions"]) & set(research["verified_facts"])


def test_3_personalised_outreach_draft_is_created(client, auth, db, google):
    lead_id = new_lead(client)  # level 2: a first-touch email is drafted and waits for the sales manager
    action = pending(client, auth, lead_id)["payload"]["action"]
    assert action["next_action"] == "SEND_EMAIL" and "Demo Technologies" in action["email_subject"]
    assert "freight brokers" in action["email_body"] and "unsubscribe" in action["email_body"].lower()
    assert google.sent == [] and db.get(Lead, lead_id).status == "OUTREACH_PREPARED"
    assert decide(client, auth, lead_id, "approve", "sales_manager").json()["executed"] is True
    assert [m["to"] for m in google.sent] == [FARAH["email"]] and db.get(Lead, lead_id).status == "CONTACTED"


def test_4_policy_engine_blocks_unauthorised_actions(client, auth, db, google, llm):
    level(client, auth, 3)
    no_consent = new_lead(client, "h1", email="hira@no-consent.example", consent_email=False)
    assert db.get(Lead, no_consent).status == "RESEARCHED" and google.sent == []
    blocked = db.scalar(select(AuditLog).where(AuditLog.action == "action.blocked", AuditLog.entity_id == no_consent))
    assert blocked.detail["blocked_by"] == ["consent"]

    # The model proposes a call to a number that is not the authorised test number: blocked, nobody is rung.
    llm.script["NextAction"] = [{"next_action": "VOICE_CALL", "reason": "call them", "required_tools": ["voice_call"], "requires_approval": False, "email_subject": None, "email_body": None, "follow_up_in_days": None, "proposed_slot": None}]
    rogue = new_lead(client, "h2", email="x@other.example", phone="+15559990000", consent_voice=True)
    blocked = db.scalar(select(AuditLog).where(AuditLog.action == "action.blocked", AuditLog.entity_id == rogue))
    assert blocked.detail["blocked_by"] == ["not_the_authorised_test_number"] and integrations.phone().calls == []

    # An action the engine does not know is refused whatever else is true.
    facts = policy.LeadFacts("NEW", True, True, False, "UTC", "a@b.example", TEST_NUMBER)
    ctx = policy.Context(datetime.now(UTC), 3, 0, False, False, False, quiet_start_hour=0, quiet_end_hour=0, voice_test_number=TEST_NUMBER)
    assert policy.evaluate("DELETE_CRM_RECORDS", facts, ctx).blocked_by == ["unknown_action"]


def test_5_voice_call_runs_on_the_authorised_test_number(client, auth, db):
    lead_id = new_lead(client, phone=TEST_NUMBER, consent_voice=True)
    r = client.post(f"/api/voice/outbound/{lead_id}", headers=auth("sales_manager"))
    assert r.status_code == 200, r.text
    placed = integrations.phone().calls
    assert [c["to"] for c in placed] == [TEST_NUMBER] and "/api/voice/stream" in placed[0]["twiml"]
    other = new_lead(client, "h2", email="y@other.example", phone="+15559990000", consent_voice=True)
    assert client.post(f"/api/voice/outbound/{other}", headers=auth("sales_manager")).status_code == 403
    assert len(placed) == 1


def test_browser_call_needs_consent_and_connects_once_to_the_agent(client, auth, db, monkeypatch):
    import base64
    import hashlib
    import hmac

    import jwt

    from app.config import get_settings

    no = new_lead(client, "b0", email="no@voice.example")
    assert client.post(f"/api/voice/browser/{no}", headers=auth("sales_manager")).status_code == 403
    lead_id = new_lead(client, "b1", email="yes@voice.example", consent_voice=True)  # no phone number is needed
    assert client.post(f"/api/voice/browser/{lead_id}", headers=auth("recruiter")).status_code == 403
    out = client.post(f"/api/voice/browser/{lead_id}", headers=auth("sales_manager")).json()
    grants = jwt.decode(out["token"], "test-twilio-key-secret-long-enough-for-hs256", algorithms=["HS256"])["grants"]
    assert grants["voice"] == {"outgoing": {"application_sid": "APtest"}}
    assert integrations.phone().calls == []  # nothing is dialled

    monkeypatch.setattr(get_settings(), "twilio_auth_token", "twilio-test-token")
    form = {"CallSid": "CAbrowser1", "call": out["call_id"]}

    def post(fields, sign=True):
        data = "http://localhost:8000/api/voice/browser-twiml" + "".join(k + fields[k] for k in sorted(fields))
        sig = base64.b64encode(hmac.new(b"twilio-test-token", data.encode(), hashlib.sha1).digest()).decode()
        return client.post("/api/voice/browser-twiml", data=fields, headers={"X-Twilio-Signature": sig if sign else "wrong"})

    assert post(form, sign=False).status_code == 403
    first = post(form)
    assert first.status_code == 200 and "/api/voice/stream" in first.text and out["call_id"] in first.text
    assert "/api/voice/stream" not in post(form).text  # the same call cannot be opened twice
    assert "/api/voice/stream" not in post({"CallSid": "CAother", "call": "call_unknown"}).text


def test_6_reply_intent_is_identified(client, auth, db):
    level(client, auth, 3)
    lead_id = new_lead(client)
    assert reply(client, "Does it integrate with HubSpot?")["intent"] == "product_question"
    assert reply(client, "Can you circle back next quarter? Not now.")["intent"] == "follow_up_later"
    assert reply(client, "I need to check the contract terms with our lawyer.")["intent"] == "complex"
    intents = [c.intent for c in db.scalars(select(Conversation).where(Conversation.party_id == lead_id, Conversation.direction == "in").order_by(Conversation.at))]
    assert intents == ["product_question", "follow_up_later", "complex"]
    assert db.get(Lead, lead_id).status == "HANDED_OFF"


def test_7_calendar_meeting_is_created(client, auth, db, google):
    level(client, auth, 3)
    lead_id = new_lead(client)
    when = (datetime.now(UTC) + timedelta(days=4)).replace(hour=10, minute=0, second=0, microsecond=0)
    out = reply(client, f"Sounds good, let's book a demo at {when.isoformat()}")
    assert out["intent"] == "meeting_request" and out["booked"] is True
    meeting = db.scalar(select(Meeting).where(Meeting.lead_id == lead_id))
    assert meeting.calendar_event_id in google.events and google.events[meeting.calendar_event_id]["start"] == when
    assert db.get(Lead, lead_id).status == "MEETING_BOOKED"


def test_8_crm_record_is_updated_automatically(client, auth, db):
    level(client, auth, 3)
    lead_id = new_lead(client)
    crm = integrations.crm()
    lead = db.get(Lead, lead_id)
    assert crm.contacts[lead.crm_id]["email"] == FARAH["email"]
    assert crm.contacts[lead.crm_id]["hs_lead_status"] == "ATTEMPTED_TO_CONTACT"
    assert any(n["contact_id"] == lead.crm_id and n["text"].startswith("Email sent") for n in crm.notes)


def test_9_unsubscribe_cancels_all_future_outreach(client, auth, db, google):
    level(client, auth, 3)
    lead_id = new_lead(client)
    assert db.scalar(select(ScheduledAction).where(ScheduledAction.entity_id == lead_id, ScheduledAction.status == "pending")) is not None
    sent_before = len(google.sent)
    assert reply(client, "Please remove me from your list. Stop emailing me.")["action"] == "STOP_COMMUNICATION"
    db.expire_all()
    lead = db.get(Lead, lead_id)
    assert lead.status == "UNSUBSCRIBED" and not lead.consent_email
    assert db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead_id, ScheduledAction.status == "pending")).all() == []
    # Nothing can reach them afterwards: not the planner, not a later reply, not a manual call.
    assert client.post(f"/api/sales/leads/{lead_id}/plan", headers=SERVICE).json()["blocked_by"] == ["unsubscribed"]
    reply(client, "Actually, tell me more?")
    assert len(google.sent) == sent_before


def test_10_cost_and_audit_logs_are_available(client, auth, db):
    level(client, auth, 3)
    lead_id = new_lead(client)
    run = db.scalar(select(WorkflowExecution).where(WorkflowExecution.workflow_key == "sales.process"))
    detail = client.get(f"/api/executions/{run.id}", headers=auth("sales_manager")).json()
    assert [u["purpose"] for u in detail["llm_usage"]] == ["lead_research", "next_action"]
    assert [e["step"] for e in detail["events"]] == ["research_completed", "action_proposed", "policy_validated", "email_sent", "action_executed"]
    audit = client.get(f"/api/audit?entity_id={lead_id}", headers=auth("sales_manager")).json()
    assert {"lead.created", "action.send_email"} <= {a["action"] for a in audit}
    report = client.get("/api/sales/reports/daily", headers=auth("sales_manager")).json()
    assert report["leads_processed"] == 1 and report["outreach_executed"] == {"emails": 1, "calls": 0}
    assert report["cost_per_interaction_usd"] is not None and report["failed_executions"] == 0


# ------------------------------------------------------------------ edge cases


def test_duplicate_webhook_and_duplicate_lead(client, auth, db, google):
    level(client, auth, 3)
    a = new_lead(client, "same-key")
    b = client.post("/api/sales/leads/webhook", json=FARAH, headers={**SERVICE, "Idempotency-Key": "same-key"}).json()
    c = client.post("/api/sales/leads/webhook", json=FARAH, headers={**SERVICE, "Idempotency-Key": "other-key"}).json()
    assert b["lead_id"] == a and b["replayed"] is True
    assert c["lead_id"] == a and c["duplicate"] is True and c["history_messages"] == 1
    assert len(db.scalars(select(Lead)).all()) == 1 and len(google.sent) == 1


def test_website_unavailable_marks_research_partial(client, db):
    research = db.get(Lead, new_lead(client, website="https://unreachable.example")).research
    assert research["research_status"] == "partial" and research["verified_facts"] == [] and research["source_urls"] == []


def test_crm_unavailable_queues_updates(client, auth, db):
    level(client, auth, 3)
    crm = integrations.crm()
    crm.down = True
    lead_id = new_lead(client)
    assert db.get(Lead, lead_id).status == "CONTACTED"  # the outreach still went out
    assert crm.contacts == {} and len(db.scalars(select(CrmSync).where(CrmSync.status == "pending")).all()) >= 2
    crm.down = False
    assert client.post("/api/sales/crm/flush", headers=SERVICE).json()["waiting"] == 0
    assert len(crm.contacts) == 1 and any(n["text"].startswith("Email sent") for n in crm.notes)


def test_a_record_the_crm_refuses_does_not_hold_up_the_rest(client, auth, db):
    level(client, auth, 3)
    crm = integrations.crm()
    crm.refuse.add("bad@address.example")
    new_lead(client, key="hook-bad", email="bad@address.example")
    good = new_lead(client, key="hook-good", email="good@address.example")
    client.post("/api/sales/crm/flush", headers=SERVICE)
    assert db.get(Lead, good).crm_id in crm.contacts
    assert [c["email"] for c in crm.contacts.values()] == ["good@address.example"]
    failed = db.scalars(select(CrmSync).where(CrmSync.status == "failed")).all()
    assert failed and all("invalid" in f.error for f in failed)
    assert db.scalars(select(CrmSync).where(CrmSync.status == "pending")).all() == []


def test_a_note_for_a_contact_deleted_in_the_crm_recreates_the_contact(client, auth, db):
    level(client, auth, 3)
    crm = integrations.crm()
    lead = db.get(Lead, new_lead(client))
    client.post("/api/sales/crm/flush", headers=SERVICE)
    db.refresh(lead)
    crm.contacts.pop(lead.crm_id)  # someone deleted it in the CRM
    gone, before = lead.crm_id, len(crm.notes)
    sales_service.queue_crm(db, lead, "note", "Called, no answer")
    db.commit()
    client.post("/api/sales/crm/flush", headers=SERVICE)
    db.refresh(lead)
    assert lead.crm_id != gone and crm.notes[before:] == [{"contact_id": lead.crm_id, "text": "Called, no answer", "at_ms": crm.notes[-1]["at_ms"]}]
    assert db.scalars(select(CrmSync).where(CrmSync.status == "failed")).all() == []


def test_meeting_slot_unavailable_offers_alternatives(client, auth, db, google):
    level(client, auth, 3)
    new_lead(client)
    when = (datetime.now(UTC) + timedelta(days=4)).replace(hour=10, minute=0, second=0, microsecond=0)
    google.busy_spans.append((when, when + timedelta(hours=1)))
    out = reply(client, f"Let's book a demo at {when.isoformat()}")
    assert out["booked"] is False and len(out["alternative_slots"]) == 3
    assert db.scalars(select(Meeting)).all() == [] and google.sent[-1]["subject"] == "Times for a demo"


def test_quiet_hours_and_frequency_limit():
    facts = policy.LeadFacts("CONTACTED", True, True, False, "America/New_York", "a@b.example", None)
    night = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)  # 23:00 in New York
    ctx = policy.Context(night, 3, 0, False, False, False, voice_test_number=TEST_NUMBER)
    quiet = policy.evaluate("FOLLOW_UP", facts, ctx)
    assert quiet.blocked_by == ["quiet_hours"] and quiet.retry_at.hour == 8
    assert policy.evaluate("FOLLOW_UP", facts, policy.Context(night, 3, 0, False, True, False)).allowed  # a reply to them
    day = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
    assert policy.evaluate("FOLLOW_UP", facts, policy.Context(day, 3, 3, False, False, False)).blocked_by == ["frequency_limit"]
    assert policy.evaluate("FOLLOW_UP", facts, policy.Context(day, 3, 0, True, False, False)).blocked_by == ["duplicate"]


def test_autonomy_levels():
    facts = policy.LeadFacts("NEW", True, True, False, "UTC", "a@b.example", TEST_NUMBER)

    def at(n, action, replying=False, approved=False):
        ctx = policy.Context(datetime(2026, 12, 7, 12, 0, tzinfo=UTC), n, 0, False, replying, False, approved_by_human=approved, voice_test_number=TEST_NUMBER)
        return policy.evaluate(action, facts, ctx)

    assert at(0, "SEND_EMAIL").blocked_by == ["autonomy_disabled"] and at(0, "HUMAN_HANDOFF").allowed
    assert all(at(1, a).requires_approval for a in ("SEND_EMAIL", "FOLLOW_UP", "VOICE_CALL", "BOOK_MEETING"))
    assert at(2, "SEND_EMAIL").requires_approval and at(2, "VOICE_CALL").requires_approval
    assert not at(2, "FOLLOW_UP").requires_approval and not at(2, "BOOK_MEETING", replying=True).requires_approval
    assert not any(at(3, a).requires_approval for a in ("SEND_EMAIL", "VOICE_CALL", "BOOK_MEETING"))
    assert at(1, "SEND_EMAIL", approved=True) == policy.Decision(True)


def test_follow_up_runs_when_due_and_never_repeats_a_message(client, auth, db, google):
    from app.workers.tasks import due_actions

    level(client, auth, 3)
    lead_id = new_lead(client)
    action = db.scalar(select(ScheduledAction).where(ScheduledAction.entity_id == lead_id, ScheduledAction.status == "pending"))
    action.due_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert due_actions() == 1
    subjects = [m["subject"] for m in google.sent]
    assert len(subjects) == 2 and subjects[1].startswith("Following up") and subjects[0] != subjects[1]


# ------------------------------------------------------------------ the voice bridge, against a scripted GPT-Live


class FakeTwilio:
    def __init__(self, frames: int) -> None:
        self.sent: list[dict] = []
        self._in: asyncio.Queue = asyncio.Queue()
        silence = base64.b64encode(b"\xff" * 160).decode()
        for _ in range(frames):
            self._in.put_nowait({"event": "media", "media": {"payload": silence}})

    async def receive_text(self) -> str:
        return json.dumps(await self._in.get())

    async def send_text(self, data: str) -> None:
        self.sent.append(json.loads(data))


class FakeLive:
    """Plays GPT-Live and its backend: greets when asked, then offers slots, books the first one, and hangs up."""

    def __init__(self) -> None:
        self.got: list[dict] = []
        self._out: asyncio.Queue = asyncio.Queue()

    def _call(self, call_id: str, name: str, args: dict) -> None:
        item = {"type": "function_call", "call_id": call_id, "name": name, "arguments": json.dumps(args)}
        self._out.put_nowait({"type": "response.event", "delegation_id": "d1", "event": {"type": "response.output_item.done", "item": item}})

    async def send(self, message: str) -> None:
        msg = json.loads(message)
        self.got.append(msg)
        kind = msg["type"]
        if kind == "session.start":
            self._out.put_nowait({"type": "session.started", "session": {"id": "sess_1"}})
        elif kind == "session.commentary.append":
            audio = base64.b64encode(b"\x00\x10" * 2400).decode()  # 0.1 s of 24 kHz PCM
            self._out.put_nowait({"type": "session.output_audio.delta", "delta": audio})
            self._out.put_nowait({"type": "session.output_transcript.delta", "delta": "Hi Farah, do you have a minute?"})
            self._out.put_nowait({"type": "session.input_transcript.delta", "delta": "Yes, I would like a demo."})
            self._call("c1", "offer_slots", {})
        elif kind == "response.item.create":
            output = json.loads(msg["item"]["output"])
            if msg["item"]["call_id"] == "c1":
                self._out.put_nowait({"type": "session.output_transcript.delta", "delta": "I can do " + output["slots"][0]["say"]})
                self._out.put_nowait({"type": "session.input_transcript.delta", "delta": "That works."})
                self._call("c2", "book_meeting", {"slot": output["slots"][0]["slot"]})
            elif msg["item"]["call_id"] == "c2":
                self._out.put_nowait({"type": "response.event", "delegation_id": "d1", "event": {"type": "response.completed", "response": {"usage": {"input_tokens": 900, "output_tokens": 60}}}})
                self._out.put_nowait({"type": "session.usage.updated", "usage": {"seconds": 42}})
                self._out.put_nowait({"type": "session.output_transcript.delta", "delta": "You are booked. Goodbye!"})
                self._call("c3", "hang_up", {"reason": "done"})

    async def recv(self) -> str:
        return json.dumps(await self._out.get())

    async def close(self) -> None:
        pass


def test_voice_call_books_a_meeting_and_keeps_transcript_summary_and_cost(client, auth, db, google, monkeypatch):
    monkeypatch.setattr(bridge_module, "GOODBYE_S", 0.0)
    lead_id = new_lead(client, phone=TEST_NUMBER, consent_voice=True)
    call_id = client.post(f"/api/voice/outbound/{lead_id}", headers=auth("sales_manager")).json()["call_id"]
    twiml = integrations.phone().calls[0]["twiml"]
    token = twiml.split('name="token" value="')[1].split('"')[0]
    twilio, live = FakeTwilio(frames=3), FakeLive()

    async def connect():
        return live

    async def run(start_token):
        t = FakeTwilio(frames=3) if start_token != token else twilio
        t._in._queue.appendleft({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CA1", "customParameters": {"token": start_token, "call": call_id}}})
        return await voice.handle_stream(t, connect)

    assert asyncio.run(run("1.forged")) is None  # a stream without our signed token is refused
    assert asyncio.run(run(token)) == call_id

    start = live.got[0]["session"]
    assert start["model"] == "gpt-live-1" and start["delegation"]["responses"]["model"] == "gpt-6-luna"
    assert {t["name"] for t in start["delegation"]["responses"]["tools"]} >= {"offer_slots", "book_meeting", "hang_up"}
    assert sum(m["type"] == "session.input_audio.append" for m in live.got) == 3  # the caller's audio reached the model
    assert any(m["event"] == "media" for m in twilio.sent)  # and the model's audio reached the phone
    assert [m["type"] for m in live.got if m["type"].startswith("response.")] == ["response.item.create", "response.create"] * 3

    db.expire_all()
    call = db.get(Call, call_id)
    assert call.status == "completed" and call.outcome == "meeting_booked"
    assert [t["speaker"] for t in call.transcript] == ["agent", "lead", "agent", "lead", "agent"]
    assert [t["tool"] for t in call.tool_calls] == ["offer_slots", "book_meeting", "hang_up"]
    assert call.usage == {"live_seconds": 42.0, "backend_in": 900, "backend_out": 60, "responses": 1}
    assert float(call.cost_usd) == round(42 / 60 * (0.05 + 0.014 + 0.0044) + (900 * 0.10 + 60 * 0.50) / 1e6, 6)
    assert db.scalar(select(Meeting).where(Meeting.lead_id == lead_id)).booked_via == "voice" and len(google.events) == 1
    assert db.get(Lead, lead_id).status == "MEETING_BOOKED"
    assert any("Voice call (42s" in n["text"] for n in integrations.crm().notes)
    assert integrations.phone().ended == ["CA1"]  # our side hung up through Twilio
