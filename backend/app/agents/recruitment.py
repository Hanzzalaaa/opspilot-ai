"""Recruitment agents: résumé extraction, the evidence summary for the recruiter, and candidate email intent.

The review has no score, rank or recommendation field: the model cannot select or reject anyone, by construction.
"""

import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from app import integrations
from app.core import current_run
from app.integrations.llm_api import UNTRUSTED_RULE, fake_answer, untrusted

JOBS_COLLECTION = "kb_jobs"


class Education(BaseModel):
    institution: str
    degree: str | None
    year: str | None


class Employment(BaseModel):
    company: str
    title: str | None
    start: str | None
    end: str | None
    summary: str | None


class ResumeExtract(BaseModel):
    name: str | None
    email: str | None
    phone: str | None
    location: str | None
    experience_years: float | None
    skills: list[str]
    education: list[Education]
    employment_history: list[Employment]
    certifications: list[str]
    missing_information: list[str]


class Evidence(BaseModel):
    requirement: str
    status: Literal["documented", "unclear", "not_found"]
    evidence: str | None  # words from the résumé, or null


class CandidateReview(BaseModel):
    summary: str
    relevant_skills: list[str]
    relevant_experience: list[str]
    requirement_evidence: list[Evidence]
    missing_or_unclear: list[str]
    interview_questions: list[str]
    needs_recruiter_verification: list[str]


class EmailIntent(BaseModel):
    intent: Literal[
        "interview_confirmation", "reschedule_request", "job_question", "missing_document", "withdrawal", "complex"
    ]
    chosen_slot: str | None  # one of the offered slots, exactly as offered, when the candidate picked one
    question: str | None


class KnowledgeAnswer(BaseModel):
    answer: str
    answered_from_knowledge: bool


EXTRACT_SYSTEM = (
    "You extract structured facts from a résumé. " + UNTRUSTED_RULE + " List in missing_information every one of "
    "name, email, phone, experience_years, education, employment_history that the résumé does not state."
)
REVIEW_SYSTEM = (
    "You prepare an evidence summary for a human recruiter. " + UNTRUSTED_RULE + " For each job requirement say "
    "whether the résumé documents it, quoting the résumé's own words as evidence. Do not rate, rank, score, "
    "recommend, select or reject the candidate: the recruiter decides. Suggest interview questions about what is "
    "unclear, and list what the recruiter should verify."
)
INTENT_SYSTEM = (
    "You classify an email from a job candidate. " + UNTRUSTED_RULE + " interview_confirmation: they accept an "
    "offered slot (set chosen_slot to that slot exactly as offered). reschedule_request: they cannot make the "
    "offered or booked time. job_question: they ask about the job or process. missing_document: they send "
    "information or a document that was asked for. withdrawal: they withdraw. complex: anything else, including "
    "complaints, negotiation and legal matters."
)
ANSWER_SYSTEM = (
    "You answer a candidate's question using only the job information given. " + UNTRUSTED_RULE + " If the "
    "information does not answer it, set answered_from_knowledge to false and say a recruiter will reply."
)


class State(TypedDict, total=False):
    text: str
    job: dict[str, Any]
    extracted: dict[str, Any]
    requirements: list[str]
    review: dict[str, Any]


def _extract(state: State) -> State:
    out = integrations.llm().structured(
        ResumeExtract,
        EXTRACT_SYSTEM,
        "Résumé:\n" + untrusted(state["text"]),
        purpose="resume_extraction",
        module="recruitment",
        context={"text": state["text"], "job": state["job"]},
    )
    if run := current_run():
        run.event("resume_extracted", missing=out.missing_information, skills=len(out.skills))
    return {"extracted": out.model_dump()}


def _retrieve(state: State) -> State:
    job = state["job"]
    hits = integrations.vectors().search(
        JOBS_COLLECTION, f"requirements skills experience for {job['title']}", ref=job["id"], limit=4
    )
    found = [h["text"] for h in hits]
    if run := current_run():
        run.event("requirements_retrieved", chunks=len(found))
    return {"requirements": found}


def _review(state: State) -> State:
    job = state["job"]
    user = (
        f"Job: {job['title']}\nRequired skills: {', '.join(job['required_skills'])}\n"
        f"Minimum experience: {job['min_experience_years']} years\n\nJob description excerpts:\n"
        + "\n---\n".join(state.get("requirements") or [job["description"][:3000]])
        + "\n\nRésumé:\n"
        + untrusted(state["text"])
    )
    out = integrations.llm().structured(
        CandidateReview, REVIEW_SYSTEM, user, purpose="candidate_review", module="recruitment",
        context={"extracted": state["extracted"], "job": job, "text": state["text"]},
    )
    if run := current_run():
        run.event("review_prepared", requirements=len(out.requirement_evidence))
    return {"review": out.model_dump()}


def _graph():
    g = StateGraph(State)
    g.add_node("extract", _extract)
    g.add_node("retrieve", _retrieve)
    g.add_node("review", _review)
    g.add_edge(START, "extract")
    g.add_edge("extract", "retrieve")
    g.add_edge("retrieve", "review")
    g.add_edge("review", END)
    return g.compile()


review_graph = _graph()


def classify_email(body: str, offered: list[str]) -> EmailIntent:
    user = f"Slots offered to the candidate: {offered or 'none'}\n\nEmail:\n" + untrusted(body, 6000)
    return integrations.llm().structured(
        EmailIntent, INTENT_SYSTEM, user, purpose="candidate_email_intent", module="recruitment",
        context={"body": body, "offered": offered},
    )


def answer_question(job: dict[str, Any], question: str) -> KnowledgeAnswer:
    hits = integrations.vectors().search(JOBS_COLLECTION, question, ref=job["id"], limit=4)
    known = "\n---\n".join(h["text"] for h in hits) or job["description"][:3000]
    user = f"Job information:\n{known}\n\nCandidate's question:\n" + untrusted(question, 2000)
    return integrations.llm().structured(
        KnowledgeAnswer, ANSWER_SYSTEM, user, purpose="candidate_question", module="recruitment",
        context={"question": question, "known": known},
    )


# ------------------------------------------------------------------ fake answers (no network)

KNOWN_SKILLS = [
    "Python", "FastAPI", "n8n", "LangGraph", "PostgreSQL", "Docker", "Redis", "Celery", "TypeScript", "React",
    "Next.js", "SQL", "AWS", "Kubernetes", "Django", "Flask", "OpenAI", "RAG", "Qdrant", "Twilio", "HubSpot",
    "Salesforce", "Excel", "Java", "Go", "Node.js", "Machine Learning",
]


@fake_answer(ResumeExtract)
def _fake_extract(ctx: dict[str, Any]) -> dict[str, Any]:
    text = ctx.get("text", "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    phone = re.search(r"\+?\d[\d\s().-]{8,}\d", text)
    years = re.search(r"(\d+(?:\.\d+)?)\+?\s*years", text, re.I)
    first = lines[0] if lines else ""
    name = first if first and "@" not in first and len(first.split()) in (2, 3) and first.replace(" ", "").isalpha() else None
    wanted = list(dict.fromkeys(KNOWN_SKILLS + (ctx.get("job") or {}).get("required_skills", [])))
    skills = [s for s in wanted if re.search(rf"(?<![\w]){re.escape(s)}(?![\w])", text, re.I)]
    certs = [ln for ln in lines if re.search(r"certif", ln, re.I)][:5]
    edu = [{"institution": ln[:120], "degree": None, "year": None} for ln in lines if re.search(r"universit|college|B\.?Sc|M\.?Sc|Bachelor|Master", ln, re.I)][:3]
    jobs = [{"company": ln[:120], "title": None, "start": None, "end": None, "summary": None} for ln in lines if re.search(r"\b(20\d\d)\s*[-–]\s*(20\d\d|present)", ln, re.I)][:5]
    found = {"name": name, "email": email, "phone": phone, "experience_years": years, "education": edu, "employment_history": jobs}
    return {
        "name": name,
        "email": email.group(0) if email else None,
        "phone": phone.group(0).strip() if phone else None,
        "location": None,
        "experience_years": float(years.group(1)) if years else None,
        "skills": skills,
        "education": edu,
        "employment_history": jobs,
        "certifications": certs,
        "missing_information": [k for k, v in found.items() if not v],
    }


@fake_answer(CandidateReview)
def _fake_review(ctx: dict[str, Any]) -> dict[str, Any]:
    extracted, job, text = ctx.get("extracted", {}), ctx.get("job", {}), ctx.get("text", "")
    have = {s.lower() for s in extracted.get("skills", [])}
    evidence = []
    for skill in job.get("required_skills", []):
        line = next((ln.strip() for ln in text.splitlines() if skill.lower() in ln.lower()), None)
        evidence.append(
            {"requirement": skill, "status": "documented" if skill.lower() in have else "not_found", "evidence": line and line[:200]}
        )
    years, need = extracted.get("experience_years"), job.get("min_experience_years", 0)
    evidence.append(
        {
            "requirement": f"{need}+ years of experience",
            "status": "unclear" if years is None else "documented",
            "evidence": None if years is None else f"Résumé states {years:g} years",
        }
    )
    missing = [e["requirement"] for e in evidence if e["status"] != "documented"] + extracted.get("missing_information", [])
    return {
        "summary": f"Résumé documents {sum(e['status'] == 'documented' for e in evidence)} of {len(evidence)} requirements for {job.get('title', 'the role')}.",
        "relevant_skills": [s for s in extracted.get("skills", []) if s.lower() in {r.lower() for r in job.get("required_skills", [])}],
        "relevant_experience": [j["company"] for j in extracted.get("employment_history", [])][:3],
        "requirement_evidence": evidence,
        "missing_or_unclear": missing,
        "interview_questions": [f"Tell us about your hands-on work with {m}." for m in missing[:3]] or ["Walk us through your most recent project."],
        "needs_recruiter_verification": ["Employment dates", "Claimed years of experience"],
    }


@fake_answer(EmailIntent)
def _fake_intent(ctx: dict[str, Any]) -> dict[str, Any]:
    body, offered = ctx.get("body", "").lower(), ctx.get("offered", [])
    slot = next((s for s in offered if s.lower() in body), None)
    option = re.search(r"option\s*(\d)|slot\s*(\d)", body)
    if not slot and option and offered:
        n = int(option.group(1) or option.group(2)) - 1
        slot = offered[n] if 0 <= n < len(offered) else None
    if re.search(r"withdraw|no longer interested|accepted another", body):
        intent = "withdrawal"
    elif re.search(r"reschedul|another time|can't make|cannot make|not available", body):
        intent = "reschedule_request"
    elif slot or re.search(r"\bconfirm|works for me|see you then", body):
        intent = "interview_confirmation"
    elif re.search(r"lawyer|legal|complain|discriminat|negotiat", body):
        intent = "complex"
    elif re.search(r"attached|here is my|as requested|my phone|my email", body):
        intent = "missing_document"
    elif "?" in body:
        intent = "job_question"
    else:
        intent = "complex"
    return {"intent": intent, "chosen_slot": slot or (offered[0] if intent == "interview_confirmation" and offered else None), "question": ctx.get("body") if intent == "job_question" else None}


@fake_answer(KnowledgeAnswer)
def _fake_answer(ctx: dict[str, Any]) -> dict[str, Any]:
    known = ctx.get("known", "").strip()
    words = {w for w in re.findall(r"[a-z]{4,}", ctx.get("question", "").lower())}
    lines = [ln.strip() for ln in known.splitlines() if ln.strip()]
    line = max(lines, key=lambda ln: len(words & set(re.findall(r"[a-z]{4,}", ln.lower()))), default="")
    if not line or not words & set(re.findall(r"[a-z]{4,}", line.lower())):
        return {"answer": "Thank you for your question. A recruiter will get back to you shortly.", "answered_from_knowledge": False}
    return {"answer": line[:400], "answered_from_knowledge": True}
