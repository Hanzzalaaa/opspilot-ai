
from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import row
from app.db import get_db
from app.models import Call, Conversation, Lead, Meeting, ScheduledAction
from app.modules.sales import service
from app.security import Principal, allow, anyone

router = APIRouter(prefix="/api/sales", tags=["sales"])
sellers = allow("sales_manager", "sdr", "account_executive")
machines = allow("sales_manager", "sdr", "service")


class LeadIn(BaseModel):
    name: str = ""
    email: str | None = None
    phone: str | None = None
    company: str = ""
    website: str | None = None
    title: str = ""
    timezone: str = "UTC"
    consent_email: bool = False
    consent_voice: bool = False


class Reply(BaseModel):
    sender: str = Field(alias="from")
    subject: str = ""
    body: str = ""
    channel: str = "email"
    message_id: str | None = None


class Level(BaseModel):
    level: int


class Knowledge(BaseModel):
    title: str
    text: str



@router.post("/leads/webhook")
def lead_webhook(body: LeadIn, idempotency_key: str | None = Header(None), db: Session = Depends(get_db), _: Principal = Depends(machines)):
    """A new lead from a website form, HubSpot or n8n. Send an Idempotency-Key: the same key never creates two runs."""
    return service.ingest(db, body.model_dump(), "webhook", idempotency_key)


@router.post("/leads")
def create_lead(body: LeadIn, db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    return service.ingest(db, body.model_dump(), "manual")


@router.post("/leads/import")
async def import_leads(file: UploadFile = File(...), db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    return service.import_csv(db, await file.read())


@router.get("/leads")
def leads(status: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    q = select(Lead).order_by(Lead.created_at.desc()).limit(200)
    if status:
        q = q.where(Lead.status == status)
    return [row(x, "research") for x in db.scalars(q)]


@router.get("/leads/{lead_id}")
def lead(lead_id: str, db: Session = Depends(get_db), _: Principal = Depends(sellers)):
    found = db.get(Lead, lead_id)
    if found is None:
        raise HTTPException(404, "no such lead")
    return {
        **row(found),
        "conversation": [row(c) for c in db.scalars(select(Conversation).where(Conversation.party_id == lead_id).order_by(Conversation.at))],
        "meetings": [row(m) for m in db.scalars(select(Meeting).where(Meeting.lead_id == lead_id))],
        "calls": [row(c) for c in db.scalars(select(Call).where(Call.lead_id == lead_id))],
        "scheduled": [row(a) for a in db.scalars(select(ScheduledAction).where(ScheduledAction.entity_id == lead_id))],
    }


@router.post("/leads/{lead_id}/plan")
def replan(lead_id: str, db: Session = Depends(get_db), _: Principal = Depends(machines)):
    """Ask the planner for this lead's next action now."""
    return service.process_lead(db, lead_id)


@router.post("/leads/{lead_id}/blacklist")
def blacklist(lead_id: str, db: Session = Depends(get_db), who: Principal = Depends(allow("sales_manager"))):
    found = db.get(Lead, lead_id)
    if found is None:
        raise HTTPException(404, "no such lead")
    found.blacklisted = True
    service.audit(db, who.id, "lead.blacklisted", "lead", lead_id)
    db.commit()
    return {"blacklisted": True}


@router.post("/inbound")
def inbound(body: Reply, db: Session = Depends(get_db), _: Principal = Depends(machines)):
    key = f"sales-reply:{body.message_id}" if body.message_id else None
    return service.inbound(db, body.sender, body.subject, body.body, body.channel, key)


@router.get("/settings")
def settings(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return {"autonomy_level": service.autonomy_level(db)}


@router.put("/settings/autonomy")
def set_autonomy(body: Level, db: Session = Depends(get_db), who: Principal = Depends(allow("sales_manager"))):
    return {"autonomy_level": service.set_autonomy(db, body.level, who)}


@router.post("/knowledge")
def knowledge(body: Knowledge, db: Session = Depends(get_db), _: Principal = Depends(allow("sales_manager"))):
    ref = "".join(c if c.isalnum() else "-" for c in body.title.lower())[:60]
    return {"chunks": service.add_knowledge(db, body.title, body.text, ref)}


@router.post("/crm/flush")
def crm_flush(db: Session = Depends(get_db), _: Principal = Depends(machines)):
    return service.flush_crm(db)


@router.get("/reports/{period}")
def report(period: str, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    if period not in ("daily", "weekly"):
        raise HTTPException(404, "daily or weekly")
    return service.report(db, 1 if period == "daily" else 7)
