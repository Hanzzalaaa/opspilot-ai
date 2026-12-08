"""What the dashboard needs from the shared core: sign-in, overview, approvals, executions, audit, integrations."""


from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import core, integrations
from app.core import row
from app.db import get_db
from app.models import (
    ApprovalRequest,
    AuditLog,
    Candidate,
    DeadLetter,
    Invoice,
    KnowledgeBase,
    Lead,
    LlmUsage,
    Notification,
    ScheduledAction,
    User,
    Workflow,
    WorkflowEvent,
    WorkflowExecution,
)
from app.security import Principal, allow, anyone, check_password, current, make_token

router = APIRouter(prefix="/api", tags=["platform"])


class Login(BaseModel):
    email: str
    password: str


class Decision(BaseModel):
    action: str
    note: str = ""


class Resume(BaseModel):
    resume_url: str


class Search(BaseModel):
    collection: str
    query: str



@router.post("/auth/login")
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if user is None or not check_password(body.password, user.password_hash):
        raise HTTPException(401, "wrong email or password")
    return {"token": make_token(user), "user": {"id": user.id, "name": user.name, "email": user.email, "role": user.role}}


@router.get("/me")
def me(who: Principal = Depends(current)):
    return {"id": who.id, "name": who.name, "role": who.role}


@router.get("/overview")
def overview(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    by_status = dict(db.execute(select(WorkflowExecution.status, func.count()).group_by(WorkflowExecution.status)).all())
    by_module = {m: float(c or 0) for m, c in db.execute(select(LlmUsage.module, func.sum(LlmUsage.cost_usd)).group_by(LlmUsage.module)).all()}
    return {
        "candidates": count(Candidate),
        "leads": count(Lead),
        "invoices": count(Invoice),
        "pending_approvals": count(ApprovalRequest, ApprovalRequest.status == "pending"),
        "executions": by_status,
        "open_dead_letters": count(DeadLetter, DeadLetter.status == "open"),
        "scheduled_actions": count(ScheduledAction, ScheduledAction.status == "pending"),
        "llm_cost_usd": by_module,
        "llm_tokens": int(db.scalar(select(func.coalesce(func.sum(LlmUsage.input_tokens + LlmUsage.output_tokens), 0))) or 0),
    }


# ---------------------------------------------------------------- approvals


@router.get("/approvals")
def approvals(status: str = "pending", module: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    q = select(ApprovalRequest).where(ApprovalRequest.status == status).order_by(ApprovalRequest.created_at.desc()).limit(200)
    if module:
        q = q.where(ApprovalRequest.module == module)
    return [row(a) for a in db.scalars(q)]


@router.get("/approvals/{approval_id}")
def approval(approval_id: str, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    found = db.get(ApprovalRequest, approval_id)
    if found is None:
        raise HTTPException(404, "no such approval")
    return row(found)


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, body: Decision, db: Session = Depends(get_db), who: Principal = Depends(current)):
    """Only the role the approval names (or an admin) may decide. Machines never can."""
    return core.decide(db, approval_id, who, body.action, body.note)


@router.post("/approvals/{approval_id}/resume-url")
def set_resume(approval_id: str, body: Resume, db: Session = Depends(get_db), _: Principal = Depends(allow("service"))):
    """n8n's Wait node gives its resume address here; it is called once a person decides."""
    found = db.get(ApprovalRequest, approval_id)
    if found is None:
        raise HTTPException(404, "no such approval")
    found.resume_url = body.resume_url
    db.commit()
    return {"ok": True}


@router.get("/entities/{entity_id}/pending-approval")
def pending_for(entity_id: str, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    found = db.scalar(select(ApprovalRequest).where(ApprovalRequest.entity_id == entity_id, ApprovalRequest.status == "pending"))
    return row(found) if found else {"id": None}


# ---------------------------------------------------------------- executions


@router.get("/executions")
def executions(module: str | None = None, status: str | None = None, entity_id: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    q = select(WorkflowExecution).order_by(WorkflowExecution.started_at.desc()).limit(200)
    if module:
        q = q.where(WorkflowExecution.module == module)
    if status:
        q = q.where(WorkflowExecution.status == status)
    if entity_id:
        q = q.where(WorkflowExecution.entity_id == entity_id)
    return [row(e, "input", "result") for e in db.scalars(q)]


@router.get("/executions/{execution_id}")
def execution(execution_id: str, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    found = db.get(WorkflowExecution, execution_id)
    if found is None:
        raise HTTPException(404, "no such execution")
    events = db.scalars(select(WorkflowEvent).where(WorkflowEvent.execution_id == execution_id).order_by(WorkflowEvent.id))
    usage = db.scalars(select(LlmUsage).where(LlmUsage.execution_id == execution_id))
    return {**row(found), "events": [row(e) for e in events], "llm_usage": [row(u) for u in usage]}


@router.post("/executions/{execution_id}/retry")
def retry(execution_id: str, db: Session = Depends(get_db), who: Principal = Depends(anyone)):
    return core.retry(db, execution_id, who)


@router.get("/dead-letters")
def dead_letters(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return [row(d) for d in db.scalars(select(DeadLetter).where(DeadLetter.status == "open").order_by(DeadLetter.created_at.desc()))]


# ---------------------------------------------------------------- audit, notifications, integrations, knowledge


@router.get("/audit")
def audit(entity_type: str | None = None, entity_id: str | None = None, action: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    q = select(AuditLog).order_by(AuditLog.id.desc()).limit(300)
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if action:
        q = q.where(AuditLog.action.like(f"{action}%"))
    return [row(a) for a in db.scalars(q)]


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), who: Principal = Depends(current)):
    q = select(Notification).order_by(Notification.id.desc()).limit(100)
    if who.role not in ("admin", "service"):
        q = q.where(Notification.role == who.role)
    return [row(n) for n in db.scalars(q)]


@router.post("/notifications/{notification_id}/read")
def read(notification_id: int, db: Session = Depends(get_db), _: Principal = Depends(current)):
    found = db.get(Notification, notification_id)
    if found:
        found.read = True
        db.commit()
    return {"ok": True}


@router.get("/integrations")
def integration_status(_: Principal = Depends(anyone)):
    return integrations.status()


@router.get("/workflows")
def workflows(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return [row(w) for w in db.scalars(select(Workflow).order_by(Workflow.module, Workflow.key))]


@router.get("/knowledge")
def knowledge(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return [row(k) for k in db.scalars(select(KnowledgeBase))]


@router.post("/knowledge/search")
def search(body: Search, _: Principal = Depends(anyone)):
    return integrations.vectors().search(body.collection, body.query, limit=5)


@router.get("/scheduled-actions")
def scheduled(db: Session = Depends(get_db), _: Principal = Depends(anyone)):
    return [row(a) for a in db.scalars(select(ScheduledAction).order_by(ScheduledAction.due_at).limit(200))]
