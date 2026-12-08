"""Every table. Shared core first, then one block per module. Money is Numeric(14, 2), never float."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def now() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def pk(prefix: str) -> Mapped[str]:
    return mapped_column(String(40), primary_key=True, default=lambda: new_id(prefix))


def created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now)


Money = Numeric(14, 2)
J = dict[str, Any]


# ------------------------------------------------------------------ shared core


class Role(Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    description: Mapped[str] = mapped_column(String(200), default="")


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk("usr")
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(ForeignKey("roles.name"))
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = created()


class Integration(Base):
    __tablename__ = "integrations"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10))  # real | fake
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    detail: Mapped[str] = mapped_column(String(300), default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workflow(Base):
    __tablename__ = "workflows"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    module: Mapped[str] = mapped_column(String(20))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    config: Mapped[J] = mapped_column(JSON, default=dict)


class WorkflowExecution(Base):
    __tablename__ = "workflow_executions"
    id: Mapped[str] = pk("exe")
    workflow_key: Mapped[str] = mapped_column(String(60), index=True)
    module: Mapped[str] = mapped_column(String(20), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | succeeded | failed | waiting
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    input: Mapped[J] = mapped_column(JSON, default=dict)
    result: Mapped[J] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    started_at: Mapped[datetime] = created()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkflowEvent(Base):
    __tablename__ = "workflow_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(ForeignKey("workflow_executions.id"), index=True)
    step: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | error | blocked | retry
    detail: Mapped[J] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = created()


class DeadLetter(Base):
    """A failed execution kept for a manual retry."""

    __tablename__ = "dead_letters"
    id: Mapped[str] = pk("dlq")
    execution_id: Mapped[str] = mapped_column(ForeignKey("workflow_executions.id"))
    workflow_key: Mapped[str] = mapped_column(String(60))
    payload: Mapped[J] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | retried | discarded
    created_at: Mapped[datetime] = created()


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    id: Mapped[str] = pk("apr")
    module: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    payload: Mapped[J] = mapped_column(JSON, default=dict)
    actions: Mapped[list[str]] = mapped_column(JSON, default=list)
    required_role: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | decided
    decision: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(40))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resume_url: Mapped[str | None] = mapped_column(String(500))  # an n8n Wait node's address, called once decided
    created_at: Mapped[datetime] = created()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(80))  # a user id, "ai:<agent>", "system" or "service"
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(40), index=True)
    entity_id: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[J] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = created()


class LlmUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str | None] = mapped_column(String(40), index=True)
    module: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    at: Mapped[datetime] = created()


class ScheduledAction(Base):
    __tablename__ = "scheduled_actions"
    id: Mapped[str] = pk("sch")
    module: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[str] = mapped_column(String(40), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | cancelled | failed
    payload: Mapped[J] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = created()


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String(40), index=True)
    module: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str | None] = mapped_column(String(300))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    at: Mapped[datetime] = created()


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = pk("doc")
    kind: Mapped[str] = mapped_column(String(40))  # resume | invoice | timesheet | receipt | contract | knowledge
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(String(500))
    text: Mapped[str] = mapped_column(Text, default="")
    readable: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(40), default="upload")
    created_at: Mapped[datetime] = created()


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    id: Mapped[str] = pk("kb")
    name: Mapped[str] = mapped_column(String(200))
    module: Mapped[str] = mapped_column(String(20))
    collection: Mapped[str] = mapped_column(String(80), unique=True)
    chunks: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = created()


class Conversation(Base):
    """One message or call with a candidate or a lead, either way."""

    __tablename__ = "conversations"
    id: Mapped[str] = pk("cnv")
    module: Mapped[str] = mapped_column(String(20))
    party_type: Mapped[str] = mapped_column(String(20))  # candidate | lead | employee | vendor
    party_id: Mapped[str] = mapped_column(String(40), index=True)
    channel: Mapped[str] = mapped_column(String(20))  # email | voice
    direction: Mapped[str] = mapped_column(String(10))  # in | out
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    intent: Mapped[str | None] = mapped_column(String(40))
    meta: Mapped[J] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = created()


# ------------------------------------------------------------------ recruitment


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = pk("job")
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    required_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    min_experience_years: Mapped[int] = mapped_column(Integer, default=0)
    employment_type: Mapped[str] = mapped_column(String(40), default="full_time")
    salary_min: Mapped[Decimal | None] = mapped_column(Money)
    salary_max: Mapped[Decimal | None] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    interview_stages: Mapped[list[str]] = mapped_column(JSON, default=list)
    hiring_manager_id: Mapped[str | None] = mapped_column(String(40))
    required_documents: Mapped[list[str]] = mapped_column(JSON, default=list)
    location: Mapped[str] = mapped_column(String(200), default="Remote")
    timezone: Mapped[str] = mapped_column(String(60), default="Asia/Karachi")
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = created()


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[str] = pk("can")
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200), index=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(40), default="form")
    document_id: Mapped[str | None] = mapped_column(String(40))
    timezone: Mapped[str | None] = mapped_column(String(60))
    # received | processing | pending_review | info_requested | manual_review | slots_offered |
    # interview_scheduled | hire_pending | hired | rejected | withdrawn
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    extracted: Mapped[J] = mapped_column(JSON, default=dict)
    review: Mapped[J] = mapped_column(JSON, default=dict)
    offered_slots: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = created()
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Interview(Base):
    __tablename__ = "interviews"
    id: Mapped[str] = pk("int")
    candidate_id: Mapped[str] = mapped_column(ForeignKey("candidates.id"), index=True)
    job_id: Mapped[str] = mapped_column(String(40))
    stage: Mapped[str] = mapped_column(String(80), default="Interview")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str | None] = mapped_column(String(200))
    meeting_link: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")  # scheduled | cancelled | done
    created_at: Mapped[datetime] = created()


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[str] = pk("emp")
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    employment_type: Mapped[str] = mapped_column(String(40), default="full_time")
    candidate_id: Mapped[str | None] = mapped_column(String(40))
    crm_owner_id: Mapped[str | None] = mapped_column(String(80))  # the sales rep's id on CRM deals
    status: Mapped[str] = mapped_column(String(20), default="active")  # onboarding | active | left
    start_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = created()


class OnboardingTask(Base):
    __tablename__ = "onboarding_tasks"
    id: Mapped[str] = pk("onb")
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="task")  # task | document
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done
    created_at: Mapped[datetime] = created()


# ------------------------------------------------------------------ sales


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[str] = pk("lead")
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str | None] = mapped_column(String(200), unique=True)
    phone: Mapped[str | None] = mapped_column(String(40))
    company: Mapped[str] = mapped_column(String(200), default="")
    website: Mapped[str | None] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(40), default="webhook")
    timezone: Mapped[str] = mapped_column(String(60), default="UTC")
    consent_email: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_voice: Mapped[bool] = mapped_column(Boolean, default=False)
    blacklisted: Mapped[bool] = mapped_column(Boolean, default=False)
    # NEW | RESEARCHED | OUTREACH_PREPARED | CONTACTED | RESPONDED | QUALIFIED | MEETING_BOOKED | HANDED_OFF |
    # FOLLOW_UP_PENDING | UNSUBSCRIBED | MANUAL_REVIEW | FAILED | CLOSED
    status: Mapped[str] = mapped_column(String(30), default="NEW", index=True)
    research: Mapped[J] = mapped_column(JSON, default=dict)
    qualification: Mapped[J] = mapped_column(JSON, default=dict)
    next_action: Mapped[J] = mapped_column(JSON, default=dict)
    crm_id: Mapped[str | None] = mapped_column(String(80))
    owner_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created()


class Meeting(Base):
    __tablename__ = "meetings"
    id: Mapped[str] = pk("mtg")
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    calendar_event_id: Mapped[str | None] = mapped_column(String(200))
    meeting_link: Mapped[str | None] = mapped_column(String(500))
    booked_via: Mapped[str] = mapped_column(String(20), default="email")
    created_at: Mapped[datetime] = created()


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[str] = pk("call")
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id"), index=True)
    twilio_sid: Mapped[str | None] = mapped_column(String(64), index=True)
    direction: Mapped[str] = mapped_column(String(10), default="out")
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | in_progress | completed | failed
    transcript: Mapped[list[J]] = mapped_column(JSON, default=list)
    tool_calls: Mapped[list[J]] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str | None] = mapped_column(String(40))
    usage: Mapped[J] = mapped_column(JSON, default=dict)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    duration_s: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = created()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CrmSync(Base):
    """An update waiting to reach the CRM. Kept when the CRM is down, sent later."""

    __tablename__ = "crm_sync_queue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lead_id: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # contact | note
    payload: Mapped[J] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | synced | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created()


class Deal(Base):
    """A closed deal read from the CRM: what commissions are worked out from."""

    __tablename__ = "deals"
    id: Mapped[str] = pk("deal")
    crm_id: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[str] = mapped_column(String(80), index=True)  # Employee.crm_owner_id
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    status: Mapped[str] = mapped_column(String(20), default="closed_won")  # closed_won | cancelled | refunded
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    closed_on: Mapped[date] = mapped_column(Date)


# ------------------------------------------------------------------ finance


class Contract(Base):
    """One version of an employee's terms. The version in force on a date is the latest one starting on or before it."""

    __tablename__ = "contracts"
    __table_args__ = (UniqueConstraint("employee_id", "version"),)
    id: Mapped[str] = pk("ctr")
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    effective_from: Mapped[date] = mapped_column(Date)
    base_salary: Mapped[Decimal] = mapped_column(Money)  # per payment cycle
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    payment_cycle: Mapped[str] = mapped_column(String(20), default="monthly")
    overtime_rate: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))  # per approved overtime hour
    commission_rule_version: Mapped[str | None] = mapped_column(String(20))
    deductions: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))  # fixed contractual deductions per cycle
    created_at: Mapped[datetime] = created()


class CommissionRule(Base):
    __tablename__ = "commission_rules"
    version: Mapped[str] = mapped_column(String(20), primary_key=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    # [{"up_to": "10000", "rate": "0.05"}, {"up_to": null, "rate": "0.08"}]: marginal tiers on the month's total
    tiers: Mapped[list[J]] = mapped_column(JSON, default=list)
    effective_from: Mapped[date] = mapped_column(Date)


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[str] = pk("ven")
    name: Mapped[str] = mapped_column(String(200), unique=True)
    approved: Mapped[bool] = mapped_column(Boolean, default=True)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    # Agreed monthly price, when the contract fixes one: an invoice far from it is an anomaly.
    contract_amount: Mapped[Decimal | None] = mapped_column(Money)
    email: Mapped[str | None] = mapped_column(String(200))


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[str] = pk("inv")
    document_id: Mapped[str] = mapped_column(String(40))
    document_hash: Mapped[str] = mapped_column(String(64), index=True)
    invoice_number: Mapped[str | None] = mapped_column(String(80), index=True)
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    vendor_id: Mapped[str | None] = mapped_column(String(40))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str | None] = mapped_column(String(3))
    subtotal: Mapped[Decimal | None] = mapped_column(Money)
    tax: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    line_items: Mapped[list[J]] = mapped_column(JSON, default=list)
    extracted: Mapped[J] = mapped_column(JSON, default=dict)  # exactly what the model returned, never edited
    # pending | passed | exception | blocked
    validation_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    issues: Mapped[list[J]] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text, default="")
    # pending | approved | rejected
    approval_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    approver_id: Mapped[str | None] = mapped_column(String(40))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duplicate_of: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created()


class Timesheet(Base):
    __tablename__ = "timesheets"
    __table_args__ = (UniqueConstraint("employee_id", "period"),)
    id: Mapped[str] = pk("tsh")
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    entries: Mapped[list[J]] = mapped_column(JSON, default=list)  # [{"date", "hours", "overtime_hours"}]
    regular_hours: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    overtime_hours: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    issues: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted | approved | rejected
    overtime_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approver_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created()


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[str] = pk("exp")
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    period: Mapped[str] = mapped_column(String(7))
    description: Mapped[str] = mapped_column(String(300))
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    receipt_document_id: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted | approved | rejected
    created_at: Mapped[datetime] = created()


class Commission(Base):
    __tablename__ = "commissions"
    __table_args__ = (UniqueConstraint("employee_id", "period", "kind", "deal_id"),)
    id: Mapped[str] = pk("com")
    employee_id: Mapped[str] = mapped_column(ForeignKey("employees.id"), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="earned")  # earned | adjustment
    deal_id: Mapped[str] = mapped_column(String(40), default="")  # the refunded deal, for an adjustment
    rule_version: Mapped[str] = mapped_column(String(20))
    deals_total: Mapped[Decimal] = mapped_column(Money)
    amount: Mapped[Decimal] = mapped_column(Money)
    inputs: Mapped[J] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | approved | rejected
    approver_id: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = created()


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    id: Mapped[str] = pk("pay")
    period: Mapped[str] = mapped_column(String(7), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | pending_approval | approved | rejected
    total: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    approver_id: Mapped[str | None] = mapped_column(String(40))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created()


class PayrollItem(Base):
    __tablename__ = "payroll_items"
    __table_args__ = (UniqueConstraint("run_id", "employee_id"),)
    id: Mapped[str] = pk("pit")
    run_id: Mapped[str] = mapped_column(ForeignKey("payroll_runs.id"), index=True)
    employee_id: Mapped[str] = mapped_column(String(40))
    contract_version: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    base_salary: Mapped[Decimal] = mapped_column(Money)
    commission: Mapped[Decimal] = mapped_column(Money)
    overtime: Mapped[Decimal] = mapped_column(Money)
    reimbursements: Mapped[Decimal] = mapped_column(Money)
    deductions: Mapped[Decimal] = mapped_column(Money)
    net_payable: Mapped[Decimal] = mapped_column(Money)
    inputs: Mapped[J] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="calculated")  # calculated | pending | manual_review
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)
