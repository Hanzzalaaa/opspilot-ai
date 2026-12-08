from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import integrations
from app.config import get_settings
from app.core import audit, row
from app.db import get_db
from app.integrations.phone_api import PhoneError, signature_ok
from app.models import Call, Lead
from app.modules.sales import service as sales
from app.modules.voice import service
from app.security import Principal, allow

router = APIRouter(prefix="/api/voice", tags=["voice"])
sellers = allow("sales_manager", "sdr", "account_executive")


@router.post("/outbound/{lead_id}")
def outbound(lead_id: str, db: Session = Depends(get_db), who: Principal = Depends(allow("sales_manager"))):
    """A sales manager starts a call by hand. It still passes the policy engine, as a human-approved action."""
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "no such lead")
    decision = sales.check(db, lead, {"next_action": "VOICE_CALL"}, replying=False, approved=True)
    if not decision.allowed:
        audit(db, "policy", "action.blocked", "lead", lead.id, action="VOICE_CALL", blocked_by=decision.blocked_by, by=who.id)
        db.commit()
        raise HTTPException(403, {"blocked_by": decision.blocked_by})
    try:
        call_id = service.start_call(db, lead)
    except service.NotAuthorised as e:
        raise HTTPException(403, str(e)) from e
    except PhoneError as e:  # the phone company refused the call: say why, plainly
        raise HTTPException(502, f"the call could not be placed: {e}") from e
    return {"call_id": call_id}


@router.post("/browser/{lead_id}")
def browser(lead_id: str, db: Session = Depends(get_db), who: Principal = Depends(allow("sales_manager"))):
    """A sales manager talks to the agent from the dashboard, as the lead would. Voice consent is still required."""
    lead = db.get(Lead, lead_id)
    if lead is None:
        raise HTTPException(404, "no such lead")
    if not lead.consent_voice or lead.status == "UNSUBSCRIBED":
        raise HTTPException(403, {"blocked_by": ["no_voice_consent"]})
    try:
        return service.start_browser_call(db, lead, who.id)
    except service.NotAuthorised as e:
        raise HTTPException(409, str(e)) from e


@router.post("/browser-twiml")
async def browser_twiml(request: Request, db: Session = Depends(get_db)):
    """Twilio calls this when the dashboard's call connects. The answer joins it to the agent's audio stream."""
    s = get_settings()
    form = {k: str(v) for k, v in (await request.form()).items()}
    url = s.public_url.rstrip("/") + request.url.path
    if not signature_ok(s.twilio_auth_token, url, form, request.headers.get("X-Twilio-Signature", "")):
        raise HTTPException(403, "bad signature")
    twiml = service.browser_twiml(db, form.get("call", ""), form.get("CallSid", ""))
    if twiml is None:
        twiml = '<?xml version="1.0" encoding="UTF-8"?><Response><Say>This call is not available.</Say><Hangup/></Response>'
    return Response(twiml, media_type="application/xml")


@router.post("/status")
async def status(request: Request, db: Session = Depends(get_db)):
    """Twilio's call progress. A call that never connected is closed here; a connected one is closed by its stream."""
    s = get_settings()
    form = {k: str(v) for k, v in (await request.form()).items()}
    if s.real("twilio"):
        url = s.public_url.rstrip("/") + request.url.path
        if not signature_ok(s.twilio_auth_token, url, form, request.headers.get("X-Twilio-Signature", "")):
            raise HTTPException(403, "bad signature")
    call = db.scalar(select(Call).where(Call.twilio_sid == form.get("CallSid", "")))
    if call and call.status == "queued" and form.get("CallStatus") in ("busy", "no-answer", "failed", "canceled"):
        call.status, call.outcome = "failed", form["CallStatus"]
        lead = db.get(Lead, call.lead_id)
        sales._schedule_follow_up(db, lead, 1)
        db.commit()
    return {"ok": True}


@router.websocket("/stream")
async def stream(ws: WebSocket):
    await ws.accept()
    try:
        await service.handle_stream(ws)
    finally:
        try:
            await ws.close()
        except Exception:  # noqa: BLE001 - the other side has usually hung up already; there is nothing left to close
            pass


@router.get("/calls")
def calls(lead_id: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    q = select(Call).order_by(Call.started_at.desc()).limit(100)
    if lead_id:
        q = q.where(Call.lead_id == lead_id)
    return [row(c) for c in db.scalars(q)]


@router.post("/calls/{call_id}/end")
def end(call_id: str, db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    call = db.get(Call, call_id)
    if call is None or not call.twilio_sid:
        raise HTTPException(404, "no such call")
    integrations.phone().end_call(call.twilio_sid)
    return {"ended": call_id}
