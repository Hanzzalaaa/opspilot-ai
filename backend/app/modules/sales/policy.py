"""The policy engine. Plain code, no model: it authorises, blocks, or sends for approval every action the planner
proposes. The planner can ask for more approval than the policy needs, never less.

Autonomy levels:
  0 Disabled     no automated external action
  1 Co-pilot     every external action needs a person's approval
  2 Smart hybrid replies, follow-ups and requested meetings run; first-touch email and every voice call need approval
  3 Autopilot    everything inside the policies runs
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

EMAIL = {"SEND_EMAIL", "FOLLOW_UP", "ANSWER_QUESTION"}
EXTERNAL = EMAIL | {"VOICE_CALL", "BOOK_MEETING"}
INTERNAL = {"HUMAN_HANDOFF", "STOP_COMMUNICATION", "WAIT"}
LOW_RISK = {"FOLLOW_UP", "ANSWER_QUESTION", "BOOK_MEETING"}  # pre-authorised at level 2


@dataclass
class LeadFacts:
    status: str
    consent_email: bool
    consent_voice: bool
    blacklisted: bool
    timezone: str
    email: str | None
    phone: str | None


@dataclass
class Context:
    now: datetime  # timezone-aware
    autonomy_level: int
    outreach_last_7_days: int
    already_sent: bool  # this exact message has gone to this lead before
    replying: bool  # the lead wrote or spoke to us first, and this answers them
    planner_wants_approval: bool
    approved_by_human: bool = False
    quiet_start_hour: int = 20
    quiet_end_hour: int = 8
    max_per_week: int = 3
    voice_test_number: str = ""


@dataclass
class Decision:
    allowed: bool
    requires_approval: bool = False
    blocked_by: list[str] = field(default_factory=list)
    retry_at: datetime | None = None  # when a quiet-hours block lifts

    def as_dict(self) -> dict:
        return {
            "allowed": self.allowed, "requires_approval": self.requires_approval, "blocked_by": self.blocked_by,
            "retry_at": self.retry_at.isoformat() if self.retry_at else None,
        }


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - an unknown timezone is treated as UTC
        return ZoneInfo("UTC")


def quiet_until(now: datetime, tz: str, start_hour: int, end_hour: int) -> datetime | None:
    """None when contact is allowed now; otherwise the time the quiet hours end, in the lead's timezone."""
    local = now.astimezone(_zone(tz))
    if start_hour > end_hour:
        quiet = local.hour >= start_hour or local.hour < end_hour
    else:
        quiet = start_hour <= local.hour < end_hour
    if not quiet:
        return None
    ends = local.replace(hour=end_hour, minute=0, second=0, microsecond=0)
    return ends if ends > local else ends + timedelta(days=1)


def evaluate(action: str, lead: LeadFacts, ctx: Context) -> Decision:
    if action in INTERNAL:
        return Decision(True)
    if action not in EXTERNAL:
        return Decision(False, blocked_by=["unknown_action"])

    blocked: list[str] = []
    retry_at = None
    if lead.status == "UNSUBSCRIBED":
        blocked.append("unsubscribed")
    if lead.blacklisted:
        blocked.append("blacklist")
    if ctx.autonomy_level <= 0:
        blocked.append("autonomy_disabled")
    if action in EMAIL | {"BOOK_MEETING"}:
        if not lead.email:
            blocked.append("no_email_address")
        elif not (lead.consent_email or ctx.replying):
            blocked.append("consent")
    if action == "VOICE_CALL":
        if not lead.consent_voice:
            blocked.append("consent")
        if not lead.phone or lead.phone != ctx.voice_test_number:
            blocked.append("not_the_authorised_test_number")
    if action in EMAIL | {"VOICE_CALL"} and not ctx.replying:
        retry_at = quiet_until(ctx.now, lead.timezone, ctx.quiet_start_hour, ctx.quiet_end_hour)
        if retry_at is not None:
            blocked.append("quiet_hours")
        if ctx.outreach_last_7_days >= ctx.max_per_week:
            blocked.append("frequency_limit")
    if ctx.already_sent:
        blocked.append("duplicate")
    if blocked:
        return Decision(False, blocked_by=blocked, retry_at=retry_at if blocked == ["quiet_hours"] else None)

    if ctx.approved_by_human:
        return Decision(True)
    needs = (
        ctx.autonomy_level == 1
        or (ctx.autonomy_level == 2 and action not in LOW_RISK)
        or ctx.planner_wants_approval
    )
    return Decision(True, requires_approval=needs)
