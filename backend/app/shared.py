"""Helpers the three modules share: documents, outgoing email, free calendar slots, background work."""

import hashlib
import io
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import integrations
from app.config import get_settings
from app.core import current_run
from app.models import Conversation, Document

log = logging.getLogger("opspilot")


# ------------------------------------------------------------------ documents


def read_text(filename: str, data: bytes) -> str:
    """The text of a PDF, DOCX or plain-text file. Raises ValueError when it cannot be read."""
    name = filename.lower()
    try:
        if name.endswith(".pdf") or data[:5] == b"%PDF-":
            from pypdf import PdfReader

            return "\n\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(data)).pages).strip()
        if name.endswith(".docx"):
            import docx

            doc = docx.Document(io.BytesIO(data))
            rows = [" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows]
            return "\n".join([p.text for p in doc.paragraphs] + rows).strip()
        return data.decode("utf-8").strip()
    except Exception as e:  # noqa: BLE001 - any parser failure means "unreadable"
        raise ValueError(f"cannot read {filename}: {type(e).__name__}") from e


def store_document(db: Session, kind: str, filename: str, data: bytes, source: str = "upload") -> tuple[Document, Document | None]:
    """Keep the original file and its text. Returns the new document and an earlier one with the same bytes, if any."""
    digest = hashlib.sha256(data).hexdigest()
    earlier = db.scalar(select(Document).where(Document.sha256 == digest, Document.kind == kind))
    folder = Path(get_settings().storage_dir) / kind
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in filename)[-80:] or "file"
    path = folder / f"{digest[:16]}_{safe}"
    path.write_bytes(data)
    try:
        text, readable = read_text(filename, data), True
        readable = bool(text.strip())
    except ValueError:
        text, readable = "", False
    doc = Document(kind=kind, filename=filename, sha256=digest, path=str(path), text=text, readable=readable, source=source)
    db.add(doc)
    db.flush()
    return doc, earlier


# ------------------------------------------------------------------ email


def send_email(
    db: Session, module: str, party_type: str, party_id: str, to: str, subject: str, body: str, kind: str = ""
) -> Conversation:
    """Send one email, retrying a failed send with exponential backoff, and keep it in the conversation history."""
    run, last = current_run(), None
    for attempt in range(3):
        try:
            message_id = integrations.google().send_email(to, subject, body)
            break
        except Exception as e:  # noqa: BLE001 - every provider failure gets the same retries
            last = e
            if run:
                run.event("email_send", "retry", attempt=attempt + 1, error=str(e)[:200])
            time.sleep(0 if get_settings().tasks_eager else 0.5 * 2**attempt)
    else:
        raise RuntimeError(f"email to {to} failed after 3 tries: {last}")
    row = Conversation(
        module=module, party_type=party_type, party_id=party_id, channel="email", direction="out",
        subject=subject, body=body, meta={"to": to, "message_id": message_id, "kind": kind},
    )
    db.add(row)
    if run:
        run.event("email_sent", to=to, subject=subject, kind=kind)
    return row


# ------------------------------------------------------------------ calendar


def free_slots(
    tz: str, minutes: int = 45, count: int = 3, after: datetime | None = None, days: int = 10, avoid: set[str] | None = None
) -> list[datetime]:
    """The next free slots in working hours, at most one per half day so the choices are spread out."""
    s = get_settings()
    zone = ZoneInfo(s.timezone)  # working hours are the company's
    start = (after or datetime.now(UTC)) + timedelta(hours=18)
    start = start.astimezone(zone).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    end = start + timedelta(days=days)
    busy = integrations.google().busy(start, end)
    out: list[datetime] = []
    taken_halves: set[tuple[Any, bool]] = set()
    t = start
    while t < end and len(out) < count:
        t_end = t + timedelta(minutes=minutes)
        half = (t.date(), t.hour < 13)
        ok = (
            t.weekday() < 5
            and s.work_start_hour <= t.hour
            and (t_end.hour, t_end.minute) <= (s.work_end_hour, 0)
            and half not in taken_halves
            and not any(a < t_end and b > t for a, b in busy)
            and t.astimezone(UTC).isoformat() not in (avoid or set())
        )
        if ok:
            out.append(t.astimezone(UTC))
            taken_halves.add(half)
        t += timedelta(minutes=30)
    return out


def is_free(start: datetime, end: datetime) -> bool:
    return not any(a < end and b > start for a, b in integrations.google().busy(start, end))


def show_time(t: datetime, tz: str | None) -> str:
    try:
        zone = ZoneInfo(tz or get_settings().timezone)
    except Exception:  # noqa: BLE001 - an unknown timezone falls back to the company's
        zone = ZoneInfo(get_settings().timezone)
    local = t.astimezone(zone)
    return f"{local:%A %d %B %Y, %H:%M} ({zone.key})"


# ------------------------------------------------------------------ background work


def enqueue(task: str, *args: Any) -> None:
    """Run a task on the worker; or right here when tasks_eager is on (tests, or no worker). A failure in the task is
    already recorded on its own execution, so it never fails the request that queued it."""
    from app.workers import tasks

    if get_settings().tasks_eager:
        try:
            getattr(tasks, task)(*args)
        except Exception as e:  # noqa: BLE001
            log.warning("task %s failed (recorded on its execution): %s", task, e)
        return
    tasks.celery.send_task(f"app.workers.tasks.{task}", args=list(args))
