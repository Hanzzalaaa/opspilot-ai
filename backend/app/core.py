"""What every module shares: execution logs, idempotency, failures kept for retry, approvals, audit, notifications."""

import logging
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ApprovalRequest,
    AuditLog,
    DeadLetter,
    LlmUsage,
    Notification,
    WorkflowEvent,
    WorkflowExecution,
    now,
)
from app.security import Principal

log = logging.getLogger("opspilot")


class Duplicate(Exception):
    """This idempotency key has run before. `execution` is that run."""

    def __init__(self, execution: WorkflowExecution) -> None:
        self.execution = execution


class Run:
    def __init__(self, db: Session, row: WorkflowExecution) -> None:
        self.db, self.row = db, row

    @property
    def id(self) -> str:
        return self.row.id

    def event(self, step: str, status: str = "ok", **detail: Any) -> None:
        self.db.add(WorkflowEvent(execution_id=self.row.id, step=step, status=status, detail=_plain(detail)))
        self.db.commit()
        log.info("workflow=%s execution=%s step=%s status=%s", self.row.workflow_key, self.row.id, step, status)

    def entity(self, entity_type: str, entity_id: str) -> None:
        self.row.entity_type, self.row.entity_id = entity_type, entity_id

    def waiting(self) -> None:
        """The run stops here until a person decides."""
        self.row.status = "waiting"


_current: ContextVar[Run | None] = ContextVar("run", default=None)


def current_run() -> Run | None:
    return _current.get()


def jsonable(value: Any) -> Any:
    """Decimals as strings ("2550.00") all the way down, so no amount is ever turned into a float on its way out."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def row(obj: Any, *skip: str) -> dict[str, Any]:
    """A table row as a dict for the API."""
    return {c.name: jsonable(getattr(obj, c.name)) for c in obj.__table__.columns if c.name not in skip}


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


@contextmanager
def execution(
    db: Session,
    workflow_key: str,
    module: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    key: str | None = None,
    input: dict[str, Any] | None = None,
    attempts: int = 1,
) -> Iterator[Run]:
    """One logged run of a workflow. With a key, the same key never runs twice: Duplicate carries the first run.
    A failure is recorded with its error, kept as a dead letter for a manual retry, and raised again."""
    if key:
        before = db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == key))
        if before is not None:
            raise Duplicate(before)
    row = WorkflowExecution(
        workflow_key=workflow_key,
        module=module,
        entity_type=entity_type,
        entity_id=entity_id,
        idempotency_key=key,
        input=_plain(input or {}),
        attempts=attempts,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise Duplicate(db.scalar(select(WorkflowExecution).where(WorkflowExecution.idempotency_key == key))) from None
    run = Run(db, row)
    outer = _current.set(run)
    try:
        yield run
        if row.status == "running":
            row.status = "succeeded"
    except Exception as e:
        db.rollback()
        row = db.get(WorkflowExecution, row.id)
        row.status = "failed"
        row.error = f"{type(e).__name__}: {e}"[:2000]
        db.add(WorkflowEvent(execution_id=row.id, step="failed", status="error", detail={"error": row.error}))
        db.add(DeadLetter(execution_id=row.id, workflow_key=workflow_key, payload=row.input, error=row.error))
        log.error("workflow=%s execution=%s failed: %s\n%s", workflow_key, row.id, row.error, traceback.format_exc())
        raise
    finally:
        _current.reset(outer)
        row.finished_at = now()
        spent = db.scalar(select(func.coalesce(func.sum(LlmUsage.cost_usd), 0)).where(LlmUsage.execution_id == row.id))
        row.cost_usd = Decimal(str(spent or 0))
        db.commit()


def record_usage(module: str, purpose: str, model: str, tokens_in: int, tokens_out: int, cost: float) -> None:
    from app.db import session

    run = current_run()
    row = LlmUsage(
        execution_id=run.id if run else None,
        module=run.row.module if run else module,
        purpose=purpose,
        model=model,
        input_tokens=tokens_in,
        output_tokens=tokens_out,
        cost_usd=Decimal(str(round(cost, 6))),
    )
    if run:
        run.db.add(row)
        run.db.flush()
    else:
        with session() as db:
            db.add(row)
            db.commit()


# ------------------------------------------------------------------ retry of a failed run

RETRIES: dict[str, Callable[[Session, dict[str, Any], int], Any]] = {}


def retryable(workflow_key: str):
    """Register how a failed run of this workflow is run again: fn(db, input, attempts)."""

    def register(fn: Callable[[Session, dict[str, Any], int], Any]):
        RETRIES[workflow_key] = fn
        return fn

    return register


def retry(db: Session, execution_id: str, who: Principal) -> dict[str, Any]:
    row = db.get(WorkflowExecution, execution_id)
    if row is None:
        raise HTTPException(404, "no such execution")
    if row.status != "failed":
        raise HTTPException(409, "only a failed execution can be retried")
    fn = RETRIES.get(row.workflow_key)
    if fn is None:
        raise HTTPException(409, "this workflow has no retry")
    for letter in db.scalars(select(DeadLetter).where(DeadLetter.execution_id == row.id, DeadLetter.status == "open")):
        letter.status = "retried"
    audit(db, who.id, "execution.retry", "workflow_execution", row.id, workflow=row.workflow_key)
    db.commit()
    fn(db, row.input, row.attempts + 1)
    return {"retried": row.id}


# ------------------------------------------------------------------ audit and notifications


def audit(db: Session, actor: str, action: str, entity_type: str, entity_id: str, /, **detail: Any) -> None:
    db.add(AuditLog(actor=actor, action=action, entity_type=entity_type, entity_id=entity_id, detail=_plain(detail)))


def notify(db: Session, role: str, module: str, title: str, body: str = "", link: str | None = None) -> None:
    db.add(Notification(role=role, module=module, title=title, body=body, link=link))


# ------------------------------------------------------------------ approvals

DECISIONS: dict[str, Callable[[Session, ApprovalRequest, Principal], dict[str, Any] | None]] = {}


def on_decision(kind: str):
    """Register what happens once an approval of this kind is decided: fn(db, approval, who)."""

    def register(fn):
        DECISIONS[kind] = fn
        return fn

    return register


def request_approval(
    db: Session,
    module: str,
    kind: str,
    entity_type: str,
    entity_id: str,
    title: str,
    required_role: str,
    actions: list[str],
    payload: dict[str, Any] | None = None,
) -> ApprovalRequest:
    """One pending request per (kind, entity): asking twice returns the first."""
    before = db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.kind == kind, ApprovalRequest.entity_id == entity_id, ApprovalRequest.status == "pending"
        )
    )
    if before is not None:
        return before
    row = ApprovalRequest(
        module=module,
        kind=kind,
        entity_type=entity_type,
        entity_id=entity_id,
        title=title,
        required_role=required_role,
        actions=actions,
        payload=_plain(payload or {}),
    )
    db.add(row)
    db.flush()  # the id is assigned here; the notification links to it
    notify(db, required_role, module, f"Approval needed: {title}", link=f"/approvals?id={row.id}")
    audit(db, "system", "approval.requested", entity_type, entity_id, kind=kind, role=required_role)
    db.flush()
    return row


def decide(db: Session, approval_id: str, who: Principal, action: str, note: str = "") -> dict[str, Any]:
    row = db.get(ApprovalRequest, approval_id)
    if row is None:
        raise HTTPException(404, "no such approval")
    if who.role not in (row.required_role, "admin"):
        audit(db, who.id, "approval.denied", row.entity_type, row.entity_id, kind=row.kind, role=who.role)
        db.commit()
        raise HTTPException(403, f"access denied: only a {row.required_role} may decide this")
    if row.status != "pending":
        raise HTTPException(409, f"already decided: {row.decision}")
    if action not in row.actions:
        raise HTTPException(422, f"action must be one of {row.actions}")
    row.status, row.decision, row.note = "decided", action, note
    row.decided_by, row.decided_at = who.id, now()
    audit(db, who.id, f"approval.{action}", row.entity_type, row.entity_id, kind=row.kind, note=note, approval=row.id)
    db.commit()
    handler = DECISIONS.get(row.kind)
    result = (handler(db, row, who) if handler else None) or {}
    db.commit()
    if row.resume_url:
        try:
            httpx.post(row.resume_url, json={"approval_id": row.id, "decision": action, "note": note}, timeout=5)
        except httpx.HTTPError as e:
            log.warning("approval %s: n8n resume failed: %s", row.id, type(e).__name__)
    return {"id": row.id, "decision": action, **result}
