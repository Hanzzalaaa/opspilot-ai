"""Sales agents: research, the next-action planner, reply intent, and the after-call summary.

The planner only proposes. Whether an action runs is decided by modules.sales.policy, which is plain code.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel

from app import integrations
from app.config import get_settings
from app.integrations.llm_api import UNTRUSTED_RULE, fake_answer, untrusted

PRODUCT_COLLECTION = "kb_product"

Action = Literal[
    "SEND_EMAIL", "FOLLOW_UP", "VOICE_CALL", "BOOK_MEETING", "ANSWER_QUESTION", "HUMAN_HANDOFF",
    "STOP_COMMUNICATION", "WAIT",
]


class LeadResearch(BaseModel):
    company: str
    industry: str | None
    website: str | None
    company_summary: str
    potential_use_cases: list[str]
    verified_facts: list[str]  # stated on the company's own pages, each traceable to a source URL
    assumptions: list[str]  # the model's inferences, kept apart from the facts
    source_urls: list[str]
    research_status: Literal["completed", "partial"]


class NextAction(BaseModel):
    next_action: Action
    reason: str
    required_tools: list[str]
    requires_approval: bool
    email_subject: str | None
    email_body: str | None
    follow_up_in_days: int | None
    proposed_slot: str | None  # ISO time the lead asked for, when they named one


class ReplyIntent(BaseModel):
    intent: Literal["interested", "meeting_request", "product_question", "follow_up_later", "unsubscribe", "complex"]
    requested_time: str | None
    follow_up_in_days: int | None
    question: str | None


class CallSummary(BaseModel):
    summary: str
    outcome: Literal["meeting_booked", "interested", "not_interested", "call_back_later", "handed_over", "no_conversation"]
    next_step: str


RESEARCH_SYSTEM = (
    "You research a company for a B2B sales team, from the text of its own public website. " + UNTRUSTED_RULE
    + " verified_facts holds only what the page states. Anything you infer goes in assumptions. source_urls lists "
    "the URLs the facts came from. With no website text, research_status is partial and verified_facts is empty."
)
PLAN_SYSTEM = (
    "You decide the single next action for one sales lead and, when it is an email, write it. " + UNTRUSTED_RULE
    + " Actions: SEND_EMAIL (first outreach), FOLLOW_UP (an email after no reply), VOICE_CALL, BOOK_MEETING (the "
    "lead asked for a meeting or demo), ANSWER_QUESTION (reply to a product question using only the product "
    "knowledge given), HUMAN_HANDOFF (complex, sensitive or pricing negotiation), STOP_COMMUNICATION (the lead opted "
    "out), WAIT (nothing to do now; set follow_up_in_days). Emails are short, specific to the company research, "
    "honest, and end with an unsubscribe line. Never state a fact about the lead's company that is not in "
    "verified_facts. A separate policy engine authorises or blocks whatever you propose."
)
INTENT_SYSTEM = (
    "You classify a reply from a sales lead. " + UNTRUSTED_RULE + " unsubscribe covers any wish to stop being "
    "contacted. meeting_request: they want a call, meeting or demo. follow_up_later: they ask to be contacted later."
)
SUMMARY_SYSTEM = "You summarise a sales phone call from its transcript for the CRM. " + UNTRUSTED_RULE


def research(lead: dict[str, Any], site_text: str, site_url: str | None) -> LeadResearch:
    user = (
        f"Lead: {lead['name']} ({lead['title']}) at {lead['company']}\nWebsite: {site_url or 'unknown'}\n\n"
        + ("Website text:\n" + untrusted(site_text, 12000) if site_text else "No website text could be read.")
    )
    out = integrations.llm().structured(
        LeadResearch, RESEARCH_SYSTEM, user, purpose="lead_research", module="sales",
        context={"lead": lead, "site_text": site_text, "site_url": site_url},
    )
    if not site_text:  # whatever the model says, without a source it is partial and nothing is verified
        out.research_status, out.verified_facts, out.source_urls = "partial", [], []
    return out


def plan(context: dict[str, Any]) -> NextAction:
    """context: lead, research, crm_stage, history (latest last), intent, scheduled, autonomy_level, knowledge, tools."""
    lead = context["lead"]
    history = "\n".join(f"[{h['direction']} {h['channel']}] {h['subject']}: {h['body'][:400]}" for h in context["history"][-8:])
    user = (
        f"Company we sell for: {get_settings().company_name}\n"
        f"Lead: {lead['name']} ({lead['title']}) at {lead['company']}, stage {context['crm_stage']}\n"
        f"Consent: email={lead['consent_email']} voice={lead['consent_voice']}\n"
        f"Research: {context['research']}\n"
        f"Current intent: {context.get('intent') or 'none (no reply yet)'}\n"
        f"Already scheduled: {context.get('scheduled') or 'nothing'}\n"
        f"Available tools: {', '.join(context['tools'])}\n"
        f"Product knowledge:\n{context.get('knowledge') or '(none retrieved)'}\n\n"
        "Conversation so far:\n" + untrusted(history or "(no messages yet)", 8000)
    )
    return integrations.llm().structured(NextAction, PLAN_SYSTEM, user, purpose="next_action", module="sales", context=context)


def classify_reply(body: str) -> ReplyIntent:
    return integrations.llm().structured(
        ReplyIntent, INTENT_SYSTEM, "Reply:\n" + untrusted(body, 6000), purpose="reply_intent", module="sales",
        context={"body": body},
    )


def summarise_call(transcript: list[dict[str, Any]], booked: bool) -> CallSummary:
    text = "\n".join(f"{t['speaker']}: {t['text']}" for t in transcript)
    return integrations.llm().structured(
        CallSummary, SUMMARY_SYSTEM, f"Meeting booked on the call: {booked}\n\nTranscript:\n" + untrusted(text, 16000),
        purpose="call_summary", module="sales", context={"transcript": transcript, "booked": booked},
    )


OPT_OUT = re.compile(r"\b(unsubscribe|stop (emailing|contacting|calling)|remove me|do not contact|don't contact|opt.?out)\b", re.I)


def says_opt_out(text: str) -> bool:
    """Checked by plain code before any model is asked, so an opt-out is honoured even if the model fails."""
    return bool(OPT_OUT.search(text))


# ------------------------------------------------------------------ fake answers (no network)


@fake_answer(LeadResearch)
def _fake_research(ctx: dict[str, Any]) -> dict[str, Any]:
    lead, text, url = ctx["lead"], ctx.get("site_text") or "", ctx.get("site_url")
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if 30 < len(s.strip()) < 220][:3]
    industry = next((k for k in ("SaaS", "logistics", "healthcare", "fintech", "e-commerce", "manufacturing") if k.lower() in text.lower()), None)
    return {
        "company": lead["company"],
        "industry": f"B2B {industry}" if industry == "SaaS" else industry,
        "website": url,
        "company_summary": sentences[0] if sentences else "",
        "potential_use_cases": ["Automating lead follow-up", "Recruitment intake automation", "Invoice reconciliation"] if text else [],
        "verified_facts": sentences,
        "assumptions": [f"{lead['company']} likely handles repetitive back-office work manually."],
        "source_urls": [url] if text and url else [],
        "research_status": "completed" if text else "partial",
    }


@fake_answer(NextAction)
def _fake_plan(ctx: dict[str, Any]) -> dict[str, Any]:
    lead, intent, history = ctx["lead"], ctx.get("intent"), ctx.get("history", [])
    company = get_settings().company_name
    first = lead["name"].split()[0] if lead["name"] else "there"
    out: dict[str, Any] = {
        "next_action": "WAIT", "reason": "", "required_tools": [], "requires_approval": False,
        "email_subject": None, "email_body": None, "follow_up_in_days": None, "proposed_slot": None,
    }
    sign = f"\n\nBest,\n{company} team\n\nReply STOP to unsubscribe."
    if intent == "unsubscribe":
        out.update(next_action="STOP_COMMUNICATION", reason="Lead opted out", required_tools=["crm_update"])
    elif intent == "meeting_request":
        out.update(next_action="BOOK_MEETING", reason="Lead requested a product demo", required_tools=["calendar_availability", "calendar_booking", "crm_update"], proposed_slot=ctx.get("requested_time"))
    elif intent == "product_question":
        known = (ctx.get("knowledge") or "").strip()
        if known:
            out.update(next_action="ANSWER_QUESTION", reason="Product question answered from the knowledge base", required_tools=["knowledge_search", "email_send", "crm_update"], email_subject="Re: your question", email_body=f"Hi {first},\n\n{known.splitlines()[0][:500]}\n\nWould a short demo help?{sign}")
        else:
            out.update(next_action="HUMAN_HANDOFF", reason="The knowledge base does not answer this question", required_tools=["notify"])
    elif intent == "follow_up_later":
        out.update(next_action="WAIT", reason="Lead asked to be contacted later", follow_up_in_days=ctx.get("follow_up_in_days") or 14, required_tools=["schedule"])
    elif intent == "interested":
        out.update(next_action="FOLLOW_UP", reason="Lead is interested: offer a demo", required_tools=["email_send", "crm_update"], email_subject=f"Next step with {company}", email_body=f"Hi {first},\n\nGreat to hear. Would you like a 30-minute demo this week? Reply with a time that suits you.{sign}")
    elif intent == "complex":
        out.update(next_action="HUMAN_HANDOFF", reason="Complex request needs a person", required_tools=["notify"])
    elif not any(h["direction"] == "out" for h in history):
        fact = (ctx["research"].get("verified_facts") or [""])[0]
        hook = f"I read that {fact[0].lower() + fact[1:]}" if fact else f"I wanted to reach out to {lead['company']}."
        out.update(next_action="SEND_EMAIL", reason="First outreach after research", required_tools=["email_send", "crm_update"], follow_up_in_days=3, email_subject=f"{lead['company']} + {company}: cutting manual ops work", email_body=f"Hi {first},\n\n{hook} {company} automates recruitment, sales follow-up and finance operations with AI agents that keep a human in control.\n\nWould a 20-minute call be useful?{sign}")
    else:
        n = sum(h["direction"] == "out" for h in history)
        out.update(next_action="FOLLOW_UP", reason="No reply to earlier outreach", required_tools=["email_send", "crm_update"], follow_up_in_days=5, email_subject=f"Following up ({n})", email_body=f"Hi {first},\n\nFollowing up on my earlier note (follow-up {n}). Is automating manual operations a priority this quarter?{sign}")
    return out


@fake_answer(ReplyIntent)
def _fake_reply(ctx: dict[str, Any]) -> dict[str, Any]:
    body = ctx.get("body", "")
    low = body.lower()
    days = re.search(r"in (\d+) (day|week|month)", low)
    n = int(days.group(1)) * {"day": 1, "week": 7, "month": 30}[days.group(2)] if days else None
    when = re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2}|Z)?", body)
    if says_opt_out(body):
        intent = "unsubscribe"
    elif when or re.search(r"\b(demo|meeting|call me|book|schedule a)\b", low):
        intent = "meeting_request"
    elif re.search(r"later|next (quarter|month)|not now|circle back", low) or n:
        intent = "follow_up_later"
    elif re.search(r"lawyer|legal|contract terms|discount|complain", low):
        intent = "complex"
    elif "?" in body:
        intent = "product_question"
    elif re.search(r"interested|sounds good|tell me more", low):
        intent = "interested"
    else:
        intent = "complex"
    return {"intent": intent, "requested_time": when.group(0) if when else None, "follow_up_in_days": n, "question": body if intent == "product_question" else None}


@fake_answer(CallSummary)
def _fake_summary(ctx: dict[str, Any]) -> dict[str, Any]:
    turns = ctx.get("transcript", [])
    said = " ".join(t["text"] for t in turns if t["speaker"] == "lead").lower()
    outcome = "meeting_booked" if ctx.get("booked") else "no_conversation" if not said else "not_interested" if "not interested" in said else "interested"
    return {"summary": f"Call with {len(turns)} turns. Outcome: {outcome.replace('_', ' ')}.", "outcome": outcome, "next_step": "Send calendar confirmation" if ctx.get("booked") else "Follow up by email"}
