"""Recruitment: application to onboarding. The AI prepares and communicates; a recruiter approves every interview
and every rejection, and a hiring manager approves every hire."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import integrations
from app.agents import recruitment as agents
from app.config import get_settings
from app.core import Duplicate, audit, execution, notify, on_decision, request_approval, retryable
from app.models import (
    ApprovalRequest,
    Candidate,
    Conversation,
    Document,
    Employee,
    Interview,
    Job,
    KnowledgeBase,
    OnboardingTask,
    ScheduledAction,
    WorkflowExecution,
    now,
)
from app.security import Principal
from app.shared import enqueue, free_slots, is_free, send_email, show_time, store_document

M = "recruitment"
INTERVIEW_MINUTES = 45
CHECKLIST = ["Sign employment contract", "Set up company accounts", "Meet your team lead", "Complete security training"]


def job_dict(job: Job) -> dict[str, Any]:
    return {
        "id": job.id, "title": job.title, "description": job.description, "required_skills": job.required_skills,
        "min_experience_years": job.min_experience_years, "location": job.location, "timezone": job.timezone,
    }


def create_job(db: Session, data: dict[str, Any], who: Principal) -> Job:
    job = Job(**data)
    db.add(job)
    db.flush()
    text = (
        f"{job.title}\n\n{job.description}\n\nRequired skills: {', '.join(job.required_skills)}\n\n"
        f"Minimum experience: {job.min_experience_years} years\n\nEmployment type: {job.employment_type}\n\n"
        f"Location: {job.location} ({job.timezone})\n\nInterview stages: {', '.join(job.interview_stages)}\n\n"
        f"Required documents: {', '.join(job.required_documents)}"
    )
    n = integrations.vectors().index(agents.JOBS_COLLECTION, job.id, text, job.title)
    kb = db.scalar(select(KnowledgeBase).where(KnowledgeBase.collection == agents.JOBS_COLLECTION))
    if kb is None:
        kb = KnowledgeBase(name="Job descriptions", module=M, collection=agents.JOBS_COLLECTION)
        db.add(kb)
    kb.chunks = (kb.chunks or 0) + n
    audit(db, who.id, "job.created", "job", job.id, title=job.title)
    db.commit()
    return job


# ------------------------------------------------------------------ intake


def intake(
    db: Session, job_id: str, filename: str, data: bytes, name: str | None, email: str | None, source: str,
    key: str | None = None,
) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "no such job")
    email = (email or "").strip().lower() or None
    try:
        with execution(db, "recruitment.intake", M, key=key, input={"job_id": job_id, "filename": filename, "email": email, "source": source}) as run:
            doc, same_file = store_document(db, "resume", filename, data, source)
            before = _existing(db, job_id, email, same_file)
            if before is not None:
                run.entity("candidate", before.id)
                run.event("duplicate_application", candidate=before.id, matched="email" if before.email == email else "document")
                audit(db, "system", "candidate.duplicate", "candidate", before.id, source=source)
                row = {"candidate_id": before.id, "duplicate": True, "status": before.status}
                run.row.result = row
                return row
            cand = Candidate(job_id=job_id, name=name, email=email, source=source, document_id=doc.id, timezone=job.timezone)
            db.add(cand)
            db.flush()
            run.entity("candidate", cand.id)
            run.event("candidate_created", candidate=cand.id, readable=doc.readable)
            audit(db, "system", "candidate.created", "candidate", cand.id, source=source, job=job_id)
            if email:
                _ack(db, cand, job)
            row = {"candidate_id": cand.id, "duplicate": False, "status": cand.status}
            run.row.result = row
    except Duplicate as d:
        return {**d.execution.result, "replayed": True}
    enqueue("process_candidate", cand.id)
    return row


def _existing(db: Session, job_id: str, email: str | None, same_file: Document | None) -> Candidate | None:
    if email:
        found = db.scalar(select(Candidate).where(Candidate.job_id == job_id, Candidate.email == email))
        if found:
            return found
    if same_file is not None:
        return db.scalar(select(Candidate).where(Candidate.job_id == job_id, Candidate.document_id == same_file.id))
    return None


def _ack(db: Session, cand: Candidate, job: Job) -> None:
    send_email(
        db, M, "candidate", cand.id, cand.email, f"We received your application: {job.title}",
        f"Hello {cand.name or 'there'},\n\nThank you for applying for {job.title} at {get_settings().company_name}. "
        "We have your application and a recruiter will review it.\n\nRecruitment team", kind="acknowledgement",
    )


# ------------------------------------------------------------------ processing


@retryable("recruitment.process")
def _retry_process(db: Session, input: dict[str, Any], attempts: int) -> None:
    process_candidate(db, input["candidate_id"], attempts)


def process_candidate(db: Session, candidate_id: str, attempts: int = 1) -> None:
    cand = db.get(Candidate, candidate_id)
    if cand is None:
        return
    job = db.get(Job, cand.job_id)
    doc = db.get(Document, cand.document_id) if cand.document_id else None
    with execution(db, "recruitment.process", M, "candidate", cand.id, input={"candidate_id": cand.id}, attempts=attempts) as run:
        cand.status = "processing"
        db.commit()
        if doc is None or not doc.readable:
            cand.status = "manual_review"
            cand.review = {"note": "The résumé file could not be read. Open the original and review it by hand."}
            run.event("resume_unreadable", "blocked", document=doc.id if doc else None)
            _ask_recruiter(db, cand, job, "Unreadable résumé: manual review")
            run.waiting()
            return
        state = agents.review_graph.invoke({"text": doc.text, "job": job_dict(job)})
        extracted = state["extracted"]
        cand.extracted, cand.review, cand.processed_at = extracted, state["review"], now()
        cand.name = cand.name or extracted.get("name")
        cand.phone = cand.phone or extracted.get("phone")
        found_email = (extracted.get("email") or "").strip().lower() or None
        if not cand.email and found_email:
            twin = db.scalar(select(Candidate).where(Candidate.job_id == cand.job_id, Candidate.email == found_email, Candidate.id != cand.id))
            if twin is not None:
                cand.status = "duplicate"
                cand.review = {**cand.review, "duplicate_of": twin.id}
                run.event("duplicate_application", candidate=twin.id, matched="email in résumé")
                audit(db, "system", "candidate.duplicate", "candidate", cand.id, duplicate_of=twin.id)
                return
            cand.email = found_email
            _ack(db, cand, job)
        title = f"{cand.name or 'Unnamed candidate'} for {job.title}"
        if not cand.email:
            cand.status = "manual_review"
            run.event("missing_email", "blocked")
            _ask_recruiter(db, cand, job, f"{title}: no email address found")
        else:
            cand.status = "pending_review"
            _ask_recruiter(db, cand, job, title)
        run.waiting()


def _ask_recruiter(db: Session, cand: Candidate, job: Job, title: str) -> ApprovalRequest:
    return request_approval(
        db, M, "candidate_review", "candidate", cand.id, title, "recruiter",
        ["approve_interview", "request_information", "manual_review", "reject"],
        {"job": job.title, "review": cand.review, "extracted": cand.extracted, "email": cand.email},
    )


# ------------------------------------------------------------------ the recruiter's decision


@on_decision("candidate_review")
def _decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    cand = db.get(Candidate, approval.entity_id)
    job = db.get(Job, cand.job_id)
    with execution(db, f"recruitment.decision.{approval.decision}", M, "candidate", cand.id, input={"approval": approval.id}) as run:
        if approval.decision == "approve_interview":
            if not cand.email:
                raise HTTPException(409, "the candidate has no email address: request information or add one first")
            return {"offered_slots": offer_slots(db, cand, job)}
        if approval.decision == "request_information":
            cand.status = "info_requested"
            if cand.email:
                wanted = approval.note or ", ".join(cand.extracted.get("missing_information", [])) or "a few more details"
                send_email(
                    db, M, "candidate", cand.id, cand.email, f"A question about your application: {job.title}",
                    f"Hello {cand.name or 'there'},\n\nTo continue with your application we need: {wanted}.\n"
                    "Please reply to this email.\n\nRecruitment team", kind="clarification",
                )
            else:
                run.event("no_email_to_ask", "blocked")
            _ask_recruiter(db, cand, job, f"{cand.name or 'Candidate'} for {job.title}: information requested")
        elif approval.decision == "manual_review":
            cand.status = "manual_review"
            _ask_recruiter(db, cand, job, f"{cand.name or 'Candidate'} for {job.title}: in manual review")
        elif approval.decision == "reject":
            cand.status = "rejected"
            if cand.email:
                send_email(
                    db, M, "candidate", cand.id, cand.email, f"Your application: {job.title}",
                    f"Hello {cand.name or 'there'},\n\nThank you for your interest in {job.title}. After review, we "
                    "will not be moving forward with your application. We wish you the best.\n\nRecruitment team",
                    kind="rejection",
                )
        run.event("decision_applied", decision=approval.decision, by=who.id)
    return {"status": cand.status}


def offer_slots(db: Session, cand: Candidate, job: Job, avoid: set[str] | None = None, why: str = "") -> list[str]:
    slots = free_slots(cand.timezone or job.timezone, INTERVIEW_MINUTES, 3, avoid=avoid)
    if not slots:
        notify(db, "recruiter", M, f"No free interview slots for {cand.name}", "The calendar is full for the next 10 days.")
        raise HTTPException(409, "no free interview slots in the next 10 days")
    cand.offered_slots = [s.isoformat() for s in slots]
    cand.status = "slots_offered"
    lines = "\n".join(f"  Option {i + 1}: {show_time(s, cand.timezone)}  [{s.isoformat()}]" for i, s in enumerate(slots))
    send_email(
        db, M, "candidate", cand.id, cand.email, f"Interview for {job.title}: choose a time",
        f"Hello {cand.name or 'there'},\n\n{why}We would like to invite you to a {INTERVIEW_MINUTES}-minute interview "
        f"for {job.title}. These times are open:\n\n{lines}\n\nReply with the option that suits you, or tell us if "
        "none of them work.\n\nRecruitment team", kind="slots",
    )
    return cand.offered_slots


def confirm_slot(db: Session, cand: Candidate, slot: str, by: str = "candidate") -> dict[str, Any]:
    """Book the interview. Only possible after a recruiter approved one: that is the only way slots get offered."""
    if cand.status not in ("slots_offered", "interview_scheduled") or slot not in cand.offered_slots:
        raise HTTPException(409, "no interview can be booked: a recruiter has not approved one, or this slot was not offered")
    job = db.get(Job, cand.job_id)
    start = datetime.fromisoformat(slot)
    end = start + timedelta(minutes=INTERVIEW_MINUTES)
    with execution(db, "recruitment.schedule", M, "candidate", cand.id, input={"slot": slot, "by": by}) as run:
        previous = db.scalar(select(Interview).where(Interview.candidate_id == cand.id, Interview.status == "scheduled"))
        if not is_free(start, end):
            run.event("calendar_conflict", "blocked", slot=slot)
            offer_slots(db, cand, job, avoid={slot}, why="The time you chose has just been taken, sorry. ")
            return {"scheduled": False, "reason": "calendar conflict", "offered_slots": cand.offered_slots}
        if previous is not None:
            previous.status = "cancelled"
            if previous.calendar_event_id:
                integrations.google().cancel_event(previous.calendar_event_id)
            run.event("previous_interview_cancelled", interview=previous.id)
        event = integrations.google().create_event(
            f"Interview: {cand.name or cand.email} for {job.title}",
            f"Candidate {cand.id}. Suggested questions:\n- " + "\n- ".join(cand.review.get("interview_questions", [])),
            start, end, [cand.email],
        )
        interview = Interview(
            candidate_id=cand.id, job_id=job.id, stage=(job.interview_stages or ["Interview"])[0], starts_at=start,
            ends_at=end, calendar_event_id=event["id"], meeting_link=event["link"],
        )
        db.add(interview)
        cand.status = "interview_scheduled"
        run.event("calendar_event_created", event=event["id"], start=slot)
        send_email(
            db, M, "candidate", cand.id, cand.email, f"Interview confirmed: {job.title}",
            f"Hello {cand.name or 'there'},\n\nYour interview for {job.title} is confirmed for "
            f"{show_time(start, cand.timezone)}.\nJoin here: {event['link']}\n\nRecruitment team", kind="confirmation",
        )
        audit(db, by, "interview.scheduled", "candidate", cand.id, start=slot, event=event["id"])
        db.flush()
        return {"scheduled": True, "interview_id": interview.id, "starts_at": slot, "meeting_link": event["link"]}


# ------------------------------------------------------------------ the candidate's emails


def inbound_email(db: Session, sender: str, subject: str, body: str, key: str | None = None) -> dict[str, Any]:
    sender = sender.strip().lower()
    cand = db.scalar(select(Candidate).where(Candidate.email == sender).order_by(Candidate.created_at.desc()))
    if cand is None:
        return {"handled": False, "reason": "no candidate with this address"}
    job = db.get(Job, cand.job_id)
    try:
        with execution(db, "recruitment.inbound_email", M, "candidate", cand.id, key=key, input={"from": sender, "subject": subject}) as run:
            found = agents.classify_email(body, cand.offered_slots)
            db.add(Conversation(module=M, party_type="candidate", party_id=cand.id, channel="email", direction="in", subject=subject, body=body, intent=found.intent))
            run.event("intent_identified", intent=found.intent)
            out: dict[str, Any] = {"handled": True, "intent": found.intent}
            if found.intent == "interview_confirmation" and found.chosen_slot in cand.offered_slots and cand.status == "slots_offered":
                out["result"] = confirm_slot(db, cand, found.chosen_slot)
            elif found.intent == "reschedule_request" and cand.status in ("slots_offered", "interview_scheduled"):
                out["offered_slots"] = offer_slots(db, cand, job, avoid=set(cand.offered_slots), why="No problem. ")
            elif found.intent == "job_question":
                answer = agents.answer_question(job_dict(job), found.question or body)
                if answer.answered_from_knowledge:
                    send_email(db, M, "candidate", cand.id, cand.email, f"Re: {subject}", f"Hello {cand.name or 'there'},\n\n{answer.answer}\n\nRecruitment team", kind="answer")
                else:
                    _hand_off(db, cand, job, subject, "A question the job information does not answer")
                    out["handoff"] = True
            elif found.intent == "missing_document":
                cand.extracted = {**cand.extracted, "candidate_replies": [*cand.extracted.get("candidate_replies", []), body[:2000]]}
                if cand.status == "info_requested":
                    cand.status = "pending_review"
                notify(db, "recruiter", M, f"{cand.name or sender} sent the requested information", link=f"/recruitment?candidate={cand.id}")
            elif found.intent == "withdrawal":
                cand.status = "withdrawn"
                for interview in db.scalars(select(Interview).where(Interview.candidate_id == cand.id, Interview.status == "scheduled")):
                    interview.status = "cancelled"
                    if interview.calendar_event_id:
                        integrations.google().cancel_event(interview.calendar_event_id)
                notify(db, "recruiter", M, f"{cand.name or sender} withdrew their application for {job.title}")
            else:
                _hand_off(db, cand, job, subject, "Needs a person")
                out["handoff"] = True
            run.row.result = out
            return out
    except Duplicate as d:
        return {**d.execution.result, "replayed": True}


def _hand_off(db: Session, cand: Candidate, job: Job, subject: str, why: str) -> None:
    notify(db, "recruiter", M, f"Reply needed: {cand.name or cand.email} ({job.title})", f"{why}. Subject: {subject}", f"/recruitment?candidate={cand.id}")
    audit(db, "ai:communication", "candidate.handoff", "candidate", cand.id, reason=why)


# ------------------------------------------------------------------ hiring and onboarding


def request_hire(db: Session, cand: Candidate, who: Principal) -> ApprovalRequest:
    if cand.status != "interview_scheduled":
        raise HTTPException(409, "only a candidate who has been interviewed can be put forward")
    job = db.get(Job, cand.job_id)
    cand.status = "hire_pending"
    audit(db, who.id, "candidate.hire_requested", "candidate", cand.id)
    approval = request_approval(
        db, M, "hire", "candidate", cand.id, f"Hire {cand.name or cand.email} as {job.title}", "hiring_manager",
        ["approve_hire", "decline"], {"job": job.title, "review": cand.review},
    )
    db.commit()
    return approval


@on_decision("hire")
def _hire_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    cand = db.get(Candidate, approval.entity_id)
    if approval.decision != "approve_hire":
        cand.status = "interview_scheduled"
        return {"status": cand.status}
    return onboard(db, cand, who)


def onboard(db: Session, cand: Candidate, who: Principal) -> dict[str, Any]:
    job = db.get(Job, cand.job_id)
    with execution(db, "recruitment.onboarding", M, "candidate", cand.id, key=f"onboarding:{cand.id}", input={"candidate_id": cand.id}) as run:
        cand.status = "hired"
        emp = Employee(name=cand.name or cand.email, email=cand.email, title=job.title, employment_type=job.employment_type, candidate_id=cand.id, status="onboarding")
        db.add(emp)
        db.flush()
        documents = job.required_documents or ["Government ID", "Bank details"]
        for title in documents:
            db.add(OnboardingTask(employee_id=emp.id, title=title, kind="document"))
        for title in CHECKLIST:
            db.add(OnboardingTask(employee_id=emp.id, title=title))
        run.event("employee_created", employee=emp.id, tasks=len(documents) + len(CHECKLIST))
        slot = (free_slots(job.timezone, 60, 1, after=datetime.now(UTC) + timedelta(days=2)) or [None])[0]
        when = ""
        if slot:
            event = integrations.google().create_event(f"Orientation: {emp.name}", "Welcome and orientation", slot, slot + timedelta(minutes=60), [emp.email])
            when = f"\nYour orientation is on {show_time(slot, cand.timezone)}: {event['link']}\n"
            run.event("orientation_scheduled", event=event["id"])
        send_email(
            db, M, "candidate", cand.id, emp.email, f"Welcome to {get_settings().company_name}!",
            f"Hello {emp.name},\n\nWe are delighted to welcome you as {job.title}.{when}\nPlease send us:\n- "
            + "\n- ".join(documents) + "\n\nYour onboarding checklist:\n- " + "\n- ".join(CHECKLIST) + "\n\nPeople team",
            kind="welcome",
        )
        db.add(ScheduledAction(module=M, kind="onboarding_reminder", entity_type="employee", entity_id=emp.id, due_at=now() + timedelta(days=2)))
        notify(db, "hr_manager", M, f"New hire: {emp.name} ({job.title})", "Onboarding has started.", f"/recruitment?employee={emp.id}")
        audit(db, who.id, "candidate.hired", "candidate", cand.id, employee=emp.id)
        return {"status": "hired", "employee_id": emp.id}


def onboarding_reminder(db: Session, action: ScheduledAction) -> None:
    emp = db.get(Employee, action.entity_id)
    pending = list(db.scalars(select(OnboardingTask).where(OnboardingTask.employee_id == emp.id, OnboardingTask.kind == "document", OnboardingTask.status == "pending")))
    if not pending:
        return
    with execution(db, "recruitment.onboarding_reminder", M, "employee", emp.id, input={"action": action.id}):
        send_email(db, M, "employee", emp.id, emp.email, "Reminder: onboarding documents", f"Hello {emp.name},\n\nWe are still waiting for:\n- " + "\n- ".join(t.title for t in pending) + "\n\nPeople team", kind="reminder")
        db.add(ScheduledAction(module=M, kind="onboarding_reminder", entity_type="employee", entity_id=emp.id, due_at=now() + timedelta(days=2)))


# ------------------------------------------------------------------ analytics


def metrics(db: Session) -> dict[str, Any]:
    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    done = db.execute(select(Candidate.created_at, Candidate.processed_at).where(Candidate.processed_at.is_not(None))).all()
    seconds = [(b - a).total_seconds() for a, b in done]
    cost = db.scalar(select(func.coalesce(func.sum(WorkflowExecution.cost_usd), 0)).where(WorkflowExecution.module == M))
    handled = count(Candidate, Candidate.processed_at.is_not(None))
    return {
        "total_applications": count(Candidate),
        "pending_recruiter_reviews": count(ApprovalRequest, ApprovalRequest.kind == "candidate_review", ApprovalRequest.status == "pending"),
        "interviews_scheduled": count(Interview, Interview.status == "scheduled"),
        "interview_cancellations": count(Interview, Interview.status == "cancelled"),
        "average_processing_seconds": round(sum(seconds) / len(seconds), 1) if seconds else None,
        "pending_onboarding_tasks": count(OnboardingTask, OnboardingTask.status == "pending"),
        "workflow_cost_usd": float(cost or 0),
        # An assumption, shown as one: about 20 minutes of reading, summarising and emailing per application.
        "estimated_admin_hours_saved": round(handled * 20 / 60, 1),
    }
