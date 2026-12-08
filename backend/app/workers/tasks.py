"""Background work. The worker runs these; with TASKS_EAGER they run inside the request that queued them."""

from celery import Celery
from sqlalchemy import select

from app.config import get_settings
from app.db import session
from app.models import ScheduledAction, now

s = get_settings()
celery = Celery("opspilot", broker=s.redis_url, backend=s.redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    timezone="UTC",
    beat_schedule={
        "due-actions": {"task": "app.workers.tasks.due_actions", "schedule": 60.0},
        "inbox": {"task": "app.workers.tasks.read_inbox", "schedule": 60.0},
        "crm-flush": {"task": "app.workers.tasks.crm_flush", "schedule": 120.0},
        "finance-reminders": {"task": "app.workers.tasks.finance_reminders", "schedule": 3600.0},
    },
)


@celery.task(name="app.workers.tasks.process_candidate")
def process_candidate(candidate_id: str) -> None:
    from app.modules.recruitment import service

    with session() as db:
        service.process_candidate(db, candidate_id)


@celery.task(name="app.workers.tasks.process_lead")
def process_lead(lead_id: str) -> None:
    from app.modules.sales import service

    with session() as db:
        service.process_lead(db, lead_id)


@celery.task(name="app.workers.tasks.process_invoice")
def process_invoice(invoice_id: str) -> None:
    from app.modules.finance import service

    with session() as db:
        service.process_invoice(db, invoice_id)


@celery.task(name="app.workers.tasks.due_actions")
def due_actions() -> int:
    """Run every scheduled action that has come due: sales follow-ups, onboarding reminders."""
    from app.modules.recruitment import service as recruitment
    from app.modules.sales import service as sales

    done = 0
    with session() as db:
        due = list(db.scalars(select(ScheduledAction).where(ScheduledAction.status == "pending", ScheduledAction.due_at <= now())))
        for action in due:
            action.status = "done"  # claimed first, so a slow run is not picked up twice
            db.commit()
            try:
                if action.module == "sales":
                    sales.due_action(db, action)
                elif action.kind == "onboarding_reminder":
                    recruitment.onboarding_reminder(db, action)
                done += 1
            except Exception:  # noqa: BLE001 - recorded on the action's own execution; the rest still run
                db.rollback()
                action = db.get(ScheduledAction, action.id)
                action.status = "failed"
            db.commit()
    return done


@celery.task(name="app.workers.tasks.crm_flush")
def crm_flush() -> dict:
    from app.modules.sales import service

    with session() as db:
        return service.flush_crm(db)


@celery.task(name="app.workers.tasks.finance_reminders")
def finance_reminders() -> int:
    from app.modules.finance import service

    with session() as db:
        return service.reminders(db)


@celery.task(name="app.workers.tasks.read_inbox")
def read_inbox() -> dict:
    """Replies from candidates and leads, read from Gmail when GMAIL_READ is on."""
    from app.modules import inbox

    with session() as db:
        return inbox.poll(db)
