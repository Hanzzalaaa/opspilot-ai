import base64
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import row
from app.db import get_db
from app.models import Candidate, Conversation, Employee, Interview, Job, OnboardingTask
from app.modules.recruitment import service
from app.security import Principal, allow, anyone

router = APIRouter(prefix="/api/recruitment", tags=["recruitment"])
recruiters = allow("recruiter", "hiring_manager", "hr_manager")
machines = allow("recruiter", "service")


class JobIn(BaseModel):
    title: str
    description: str
    required_skills: list[str] = []
    min_experience_years: int = 0
    employment_type: str = "full_time"
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    currency: str = "USD"
    interview_stages: list[str] = ["Technical interview"]
    hiring_manager_id: str | None = None
    required_documents: list[str] = []
    location: str = "Remote"
    timezone: str = "Asia/Karachi"


class ApplicationIn(BaseModel):
    """An application from n8n or another system. The résumé is base64 (file_base64) or plain text (text)."""

    job_id: str
    name: str | None = None
    email: str | None = None
    source: str = "webhook"
    filename: str = "resume.txt"
    file_base64: str | None = None
    text: str | None = None


class InboundEmail(BaseModel):
    sender: str = Field(alias="from")
    subject: str = ""
    body: str = ""
    message_id: str | None = None


class SlotIn(BaseModel):
    slot: str



@router.post("/jobs")
def create_job(body: JobIn, db: Session = Depends(get_db), who: Principal = Depends(allow("recruiter"))):
    return row(service.create_job(db, body.model_dump(), who))


@router.get("/jobs")
def jobs(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return [row(j) for j in db.scalars(select(Job).order_by(Job.created_at.desc()))]


@router.post("/applications")
async def apply(
    job_id: str = Form(...),
    name: str | None = Form(None),
    email: str | None = Form(None),
    source: str = Form("form"),
    file: UploadFile = File(...),
    idempotency_key: str | None = Header(None),
    db: Session = Depends(get_db),
):
    """The public application form. No sign-in: candidates use it."""
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "file too large (10 MB at most)")
    return service.intake(db, job_id, file.filename or "resume", data, name, email, source, idempotency_key)


@router.post("/applications/webhook")
def apply_webhook(
    body: ApplicationIn,
    idempotency_key: str | None = Header(None),
    db: Session = Depends(get_db),
    _: Principal = Depends(machines),
):
    if body.file_base64:
        try:
            data = base64.b64decode(body.file_base64, validate=True)
        except ValueError as e:
            raise HTTPException(422, "file_base64 is not base64") from e
    elif body.text:
        data = body.text.encode()
    else:
        raise HTTPException(422, "send file_base64 or text")
    return service.intake(db, body.job_id, body.filename, data, body.name, body.email, body.source, idempotency_key)


@router.post("/inbound-email")
def inbound(body: InboundEmail, db: Session = Depends(get_db), _: Principal = Depends(machines)):
    key = f"rec-email:{body.message_id}" if body.message_id else None
    return service.inbound_email(db, body.sender, body.subject, body.body, key)


@router.get("/candidates")
def candidates(job_id: str | None = None, status: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(recruiters)):
    q = select(Candidate).order_by(Candidate.created_at.desc()).limit(200)
    if job_id:
        q = q.where(Candidate.job_id == job_id)
    if status:
        q = q.where(Candidate.status == status)
    return [row(c, "extracted", "review") for c in db.scalars(q)]


@router.get("/candidates/{candidate_id}")
def candidate(candidate_id: str, db: Session = Depends(get_db), _: Principal = Depends(recruiters)):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "no such candidate")
    return {
        **row(cand),
        "job": row(db.get(Job, cand.job_id), "description"),
        "interviews": [row(i) for i in db.scalars(select(Interview).where(Interview.candidate_id == cand.id))],
        "conversation": [
            row(c) for c in db.scalars(select(Conversation).where(Conversation.party_id == cand.id).order_by(Conversation.at))
        ],
    }


@router.post("/candidates/{candidate_id}/confirm-slot")
def confirm(candidate_id: str, body: SlotIn, db: Session = Depends(get_db), who: Principal = Depends(machines)):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "no such candidate")
    return service.confirm_slot(db, cand, body.slot, by=who.id)


@router.post("/candidates/{candidate_id}/request-hire")
def request_hire(candidate_id: str, db: Session = Depends(get_db), who: Principal = Depends(allow("recruiter"))):
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        raise HTTPException(404, "no such candidate")
    return {"approval_id": service.request_hire(db, cand, who).id}


@router.get("/employees")
def onboarding(db: Session = Depends(get_db), _: Principal = Depends(recruiters)):
    out = []
    for emp in db.scalars(select(Employee).order_by(Employee.created_at.desc())):
        tasks = [row(t) for t in db.scalars(select(OnboardingTask).where(OnboardingTask.employee_id == emp.id))]
        out.append({**row(emp), "tasks": tasks})
    return out


@router.post("/onboarding-tasks/{task_id}/done")
def task_done(task_id: str, db: Session = Depends(get_db), _: Principal = Depends(recruiters)):
    task = db.get(OnboardingTask, task_id)
    if task is None:
        raise HTTPException(404, "no such task")
    task.status = "done"
    db.commit()
    return row(task)


@router.get("/metrics")
def metrics(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return service.metrics(db)
