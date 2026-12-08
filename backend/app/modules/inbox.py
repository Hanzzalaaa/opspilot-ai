"""Replies read from the Gmail inbox and handed to the module that is waiting for them.

Only mail from a known candidate or lead is ever fetched: the search itself names their addresses.
With EMAIL_TEST_TO set, every outgoing email goes to that one inbox with "[to address]" in the subject,
so a reply from that inbox is taken as a reply from the address in the tag.
"""

import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import integrations
from app.config import get_settings
from app.integrations.google_api import GoogleError
from app.models import Candidate, Lead, WorkflowExecution
from app.modules.recruitment import service as recruitment
from app.modules.sales import service as sales

log = logging.getLogger(__name__)
TAG = re.compile(r"\[to ([^\]\s]+)\]\s*")


def poll(db: Session) -> dict[str, Any]:
    s = get_settings()
    if not s.gmail_read:
        return {"enabled": False}
    test_inbox = s.email_test_to.strip().lower()
    known = {a.lower() for a in db.scalars(select(Candidate.email).where(Candidate.email.is_not(None)))}
    known |= {a.lower() for a in db.scalars(select(Lead.email).where(Lead.email.is_not(None)))}
    if not known:
        return {"enabled": True, "handled": 0}
    senders = f"from:{test_inbox}" if test_inbox else "from:(" + " OR ".join(sorted(known)[:60]) + ")"

    def done(message_id: str) -> bool:
        return db.scalar(select(WorkflowExecution.id).where(WorkflowExecution.idempotency_key == f"gmail:{message_id}")) is not None

    try:
        messages = integrations.google().inbox(f"in:inbox newer_than:1d {senders}", skip=done)
    except GoogleError as e:
        log.warning("inbox not read: %s", e)
        return {"enabled": True, "error": str(e)[:200]}
    handled = 0
    for m in messages:
        sender, subject = m["from"], m["subject"]
        if test_inbox:
            tag = TAG.search(subject)
            # Our own outgoing copies land in the same inbox: only a reply to one of them counts.
            if sender != test_inbox or not m["is_reply"] or not tag:
                continue
            sender, subject = tag.group(1).lower(), TAG.sub("", subject)
        if sender not in known or not m["body"]:
            continue
        key = f"gmail:{m['id']}"
        out = recruitment.inbound_email(db, sender, subject, m["body"], key)
        if not out.get("handled"):
            out = sales.inbound(db, sender, subject, m["body"], key=key)
        handled += bool(out.get("handled")) and not out.get("replayed")
    return {"enabled": True, "handled": handled}
