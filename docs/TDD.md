# OpsPilot AI — Technical Design

This document describes how the MVP is built. The PRD says what the product does; this says where each part lives
and why. Code references are relative to `backend/app/`.

## 1. Principles

1. **The model proposes, code decides, a person approves.** Models extract, summarise, classify and draft. Whether
   an action runs is decided by plain Python (the sales policy engine, the invoice validation engine). Hiring,
   rejection, restricted outreach and every financial record need a named role's approval.
2. **Every model answer is a schema-checked JSON object.** A failing answer is asked for once more, then the run
   fails and is kept for a manual retry (`integrations/llm_api.py`).
3. **Documents from outside are data.** Résumés, invoices, emails, websites and call transcripts go into prompts
   inside a `<document>` block with a fixed rule that nothing in it is an instruction. Extraction calls have no
   tools, and the review schema has no score, rank or decision field.
4. **Money is `Decimal`, calculated by code.** No model output and no float is ever used in arithmetic
   (`modules/finance/engines.py`).
5. **Every integration has a fake.** With no credentials the product still runs end to end, and the test suite
   uses the same fakes (`integrations/__init__.py`).

## 2. Architecture

```
 Gmail / forms / webhooks / schedules
              │
            n8n ── orchestration: triggers, branching, wait-for-approval, retries
              │  HTTP (X-Service-Key, Idempotency-Key)
              ▼
         FastAPI  ── state and logic: one idempotent endpoint per workflow step
        ┌─────────────────────┼──────────────┬───────────────────────────┐
        ▼                     ▼              ▼                           ▼ 
   LangGraph agents   deterministic      Celery + Redis        Twilio media stream
   (gpt-6-luna)       engines            (document processing,  ⇄ GPT-Live (gpt-live-1)
        │             (policy,            follow-ups, CRM        with gpt-6-luna as its
        ▼              validation,        queue, reminders)      tool-calling backend
     Qdrant            payroll,
   (job + product      commission)
    knowledge)
              │
         PostgreSQL ── records, executions, events, approvals, audit log, LLM usage
              │
        Next.js dashboard
```

Why n8n and FastAPI both: n8n is good at triggers, waiting and retries, and poor at holding business rules and
tests. So each n8n node is one call to an endpoint that is safe to repeat, and all rules live in tested Python.

## 3. Shared core

| Concern | Where | How |
| --- | --- | --- |
| Execution log | `core.execution()` | One `workflow_executions` row per run, `workflow_events` per step, LLM cost summed onto the run |
| Idempotency | `core.execution(key=...)` | `idempotency_key` is unique; a repeat returns the first run's stored result (`replayed: true`) |
| Failure recovery | `core.execution`, `core.retry` | A failed run stores its error and a `dead_letters` row; `POST /api/executions/{id}/retry` runs it again with `attempts + 1` |
| Retries | `integrations/llm_api.with_backoff`, `shared.send_email` | Exponential backoff on network errors, 429 and 5xx; three tries |
| Approvals | `core.request_approval`, `core.decide` | One pending request per record; only `required_role` or admin may decide; machines (service key) never can |
| Audit | `core.audit` | Actor (`usr_…`, `ai:<agent>`, `engine:<name>`, `policy`, `system`), action, record, details |
| Access | `security.py` | JWT for people, `X-Service-Key` for n8n; `allow(*roles)` per route |
| Background work | `workers/tasks.py` | Celery tasks; `TASKS_EAGER=true` runs them inline (tests, no worker) |
| LLM usage | `core.record_usage` | Tokens and cost per call, tied to the execution |

### Tables (`models.py`)

Core: `roles`, `users`, `integrations`, `workflows`, `workflow_executions`, `workflow_events`, `dead_letters`,
`approval_requests`, `audit_logs`, `llm_usage`, `scheduled_actions`, `notifications`, `documents`,
`knowledge_bases`, `conversations`.

Recruitment: `jobs`, `candidates`, `interviews`, `employees`, `onboarding_tasks`.

Sales: `leads`, `meetings`, `calls`, `crm_sync_queue`, `deals`.

Finance: `contracts` (versioned per employee), `commission_rules` (versioned), `vendors`, `invoices`, `timesheets`,
`expenses`, `commissions`, `payroll_runs`, `payroll_items`.

Uniqueness that prevents duplicates: `workflow_executions.idempotency_key`, `leads.email`,
`timesheets(employee_id, period)`, `payroll_runs.period`, `payroll_items(run_id, employee_id)`,
`commissions(employee_id, period, kind, deal_id)`, `contracts(employee_id, version)`.

## 4. Recruitment (`modules/recruitment`, `agents/recruitment.py`)

Candidate states: `received → processing → pending_review → slots_offered → interview_scheduled → hire_pending →
hired`, with `info_requested`, `manual_review`, `duplicate`, `rejected`, `withdrawn`.

LangGraph `review_graph`, state `{text, job, extracted, requirements, review}`:

| Node | Does | Output schema |
| --- | --- | --- |
| `extract` | Résumé text → fields; missing values are null and listed | `ResumeExtract` |
| `retrieve` | Job requirements from Qdrant collection `kb_jobs`, filtered to this job | text chunks |
| `review` | Evidence per requirement, quoting the résumé; questions; what to verify | `CandidateReview` |

Other calls: `EmailIntent` (candidate email → one of six intents), `KnowledgeAnswer` (job question answered only
from job knowledge, else handed to a recruiter).

Rules enforced in code:
- An interview can only be booked from status `slots_offered`, which only a recruiter's `approve_interview` sets.
- A rejection email is only sent by the `reject` decision handler.
- Duplicate: same job and same email, or same file hash; also caught after extraction when the email is only in
  the résumé.
- Onboarding has idempotency key `onboarding:<candidate>`: one hire, one employee.

Endpoints (`/api/recruitment`): `POST /jobs`, `GET /jobs`, `POST /applications` (multipart form),
`POST /applications/webhook`, `POST /inbound-email`, `GET /candidates`, `GET /candidates/{id}`,
`POST /candidates/{id}/confirm-slot`, `POST /candidates/{id}/request-hire`, `GET /employees`,
`POST /onboarding-tasks/{id}/done`, `GET /metrics`.

Approvals: `candidate_review` (recruiter: `approve_interview`, `request_information`, `manual_review`, `reject`),
`hire` (hiring manager: `approve_hire`, `decline`).

## 5. Sales (`modules/sales`, `agents/sales.py`)

Lead states: `NEW → RESEARCHED → OUTREACH_PREPARED → CONTACTED → RESPONDED → QUALIFIED → MEETING_BOOKED →
HANDED_OFF`, with `FOLLOW_UP_PENDING`, `UNSUBSCRIBED`, `MANUAL_REVIEW`, `FAILED`, `CLOSED`.

LangGraph `agent`, state `{lead_id, intent, intent_detail, replying, action, decision, outcome}`:

| Node | Does |
| --- | --- |
| `research` | Fetches the company's public home page (public addresses only), `LeadResearch`: verified facts with source URLs, assumptions kept apart. No page text → `partial`, no facts. Runs once per lead. |
| `plan` | `NextAction` from lead, research, stage, history, intent, scheduled actions, product knowledge (Qdrant `kb_product`), available tools. Drafts the email when the action is one. |
| `policy` | `policy.evaluate()` — plain code, see below. |
| `act` | Blocked → audit, nothing sent. Needs approval → `outreach` approval for the sales manager. Allowed → `perform()`. |

The same graph runs for a new lead, a reply (`replying=True`, with the classified `ReplyIntent`) and a due
follow-up.

### Policy engine (`modules/sales/policy.py`)

| Policy | Rule |
| --- | --- |
| Unknown action | Anything outside the known action list is blocked |
| Unsubscribe | Status `UNSUBSCRIBED` blocks every external action. An opt-out is also detected by a regular expression before any model is asked |
| Blacklist | `blacklisted` blocks every external action |
| Consent | Email actions need `consent_email` unless replying to the lead; a call needs `consent_voice` |
| Voice target | A call is blocked unless the lead's number is `VOICE_TEST_NUMBER`. `voice.service.start_call` refuses again, independently |
| Quiet hours | No unsolicited email or call from 20:00 to 08:00 in the lead's timezone; the plan is re-run when they end |
| Frequency | At most 3 outgoing messages in 7 days, unless replying |
| Duplicate | The same subject and body is never sent twice to a lead |
| Approval | Level 0: nothing external. Level 1: everything needs approval. Level 2: follow-ups, answers and requested meetings run; first-touch email and every call need approval. Level 3: everything inside the policies runs. The planner may ask for more approval, never less |

An approved action is checked against the policy again at the moment it is sent.

### Voice (`modules/voice`)

`POST /api/voice/outbound/{lead}` → policy check → `start_call` → Twilio call with inline TwiML
`<Connect><Stream url="wss://…/api/voice/stream">` and a signed, five-minute token → `handle_stream` →
`LiveBridge` (`bridge.py`).

GPT-Live session, as used on real calls by the NeverLoseLead bridge this is adapted from:

- We send `session.start` with `model: gpt-live-1`, the voice model's instructions, and
  `delegation: {type: "responses", responses: {model: "gpt-6-luna", instructions, tools, …}}`.
- Caller audio: Twilio μ-law 8 kHz → PCM16 24 kHz → `session.input_audio.append`.
- Agent audio: `session.output_audio.delta` → low-pass + downsample → μ-law → Twilio `media`.
- Transcripts arrive as `session.input_transcript.delta` / `session.output_transcript.delta`; a turn is one
  side's words until the other side starts.
- Barge-in: the model stops itself; we send Twilio `clear` so audio already buffered does not keep playing.
- Tools: the live model cannot call functions. Its backend's calls arrive as `response.event` wrapping
  `response.output_item.done` with a `function_call`; we run the tool, answer with `response.item.create`
  (`function_call_output`) and then `response.create`, and the live model speaks the result.
- Cost: `session.usage.updated` (seconds) and each backend `response.completed` (tokens) → `calls.usage`,
  `calls.cost_usd` (GPT-Live per minute + backend tokens + Twilio minutes and stream).

Tools: `search_knowledge`, `qualify_lead`, `offer_slots`, `book_meeting`, `hand_over`, `opt_out`, `hang_up`.
After the call: transcript, tool calls, usage, cost, `CallSummary`, a voice row in the conversation history, a CRM
note, and the lead's status.

### CRM

Every change queues a row in `crm_sync_queue`; `flush_crm` sends them oldest first and stops at the first failure,
so a HubSpot outage delays updates and loses none.

Endpoints (`/api/sales`): `POST /leads/webhook`, `POST /leads`, `POST /leads/import`, `GET /leads`,
`GET /leads/{id}`, `POST /leads/{id}/plan`, `POST /leads/{id}/blacklist`, `POST /inbound`, `GET /settings`,
`PUT /settings/autonomy`, `POST /knowledge`, `POST /crm/flush`, `GET /reports/{daily|weekly}`.
(`/api/voice`): `POST /outbound/{lead}`, `POST /status`, `WS /stream`, `GET /calls`, `POST /calls/{id}/end`.

## 6. Finance (`modules/finance`, `agents/finance.py`)

Not agents: `engines.py` (validation, timesheet check, commission, payroll). Agents: `InvoiceExtract` (amounts as
strings exactly as printed) and `Explanation` (plain-words account of the issues the engine found; it cannot
change a value).

Invoice path: upload → `documents` (original kept, SHA-256) → extract → validate → one of:

| Result | Then |
| --- | --- |
| No issues | `invoice` approval for the finance manager |
| Exception issues (`amount_mismatch`, `line_items_mismatch`, `missing_fields`, `unknown_vendor`, `vendor_not_approved`, `currency_mismatch`, `contract_mismatch`) | Explanation written; `invoice_exception` approval |
| Blocking issues (`duplicate_invoice`, `unsupported_currency`) | Blocked and rejected; finance manager notified; no approval raised |

Payroll for a period: for each active employee, the contract version in force on the period's last day; approved
commission; overtime only from an approved timesheet with approved overtime; approved expenses; fixed contractual
deductions. `net = base + commission + overtime + reimbursements − deductions`, rounded half-up to cents. No
timesheet → item `pending`. Negative net → `manual_review`. One run per period; running again recalculates an open
run and returns a pending or approved one unchanged.

Commission: marginal tiers of the rule version named by the contract, on the period's approved closed-won deals.
An approved commission is never recalculated: a deal later cancelled or refunded produces a negative
`adjustment` row that needs its own approval.

Exports hold approved records only; an unapproved payroll run returns 409. Nothing here moves money.

Endpoints (`/api/finance`): `POST /invoices`, `GET /invoices`, `GET /invoices/{id}`, `POST|GET /vendors`,
`POST|GET /employees`, `POST /employees/{id}/contracts`, `POST|GET /timesheets`, `POST|GET /expenses`,
`POST /deals/sync`, `GET /deals`, `POST /deals/{id}/approve`, `GET /commission-rules`,
`POST /commissions/calculate`, `GET /commissions`, `POST|GET /payroll/runs`, `GET /payroll/items/{id}/audit`,
`GET /reports/{kind}`, `GET /exports/{kind}.csv`, `POST /exports/{kind}/sheets`, `POST /reminders/run`.

## 7. Platform API (`platform.py`)

`POST /api/auth/login`, `GET /api/me`, `GET /api/overview`, `GET /api/approvals`,
`POST /api/approvals/{id}/decide`, `POST /api/approvals/{id}/resume-url`,
`GET /api/entities/{id}/pending-approval`, `GET /api/executions`, `GET /api/executions/{id}`,
`POST /api/executions/{id}/retry`, `GET /api/dead-letters`, `GET /api/audit`, `GET /api/notifications`,
`GET /api/integrations`, `GET /api/workflows`, `GET /api/knowledge`, `POST /api/knowledge/search`,
`GET /api/scheduled-actions`.

## 8. n8n workflows (`n8n/workflows/*.json`, generated by `n8n/build_workflows.py`)

All three share one pattern for human approval: call the API → wait → `GET pending-approval` (loop until raised) →
`POST resume-url` with `$execution.resumeUrl` → **Wait (resume on webhook)** → branch on the decision. The API calls
the resume address when a person decides, so a workflow waits for as long as the person takes.

| Workflow | Triggers | Steps |
| --- | --- | --- |
| Recruitment | Webhook `opspilot/application`; webhook `opspilot/candidate-email`; Gmail trigger (disabled until a credential is attached) | Create candidate → duplicate? → approval gate → interview approved? · Classify email intent and act → needs a person? |
| Sales | Webhook `opspilot/lead`; webhook `opspilot/lead-reply`; every 5 min; daily 18:00; Monday 09:00 | Ingest lead → duplicate? → approval gate → outreach approved? · Reply → intent, plan, policy, act · Flush CRM queue · Reports |
| Finance | Webhook `opspilot/invoice` (file); 1st of month 06:00; hourly | Store invoice → approval gate · Sync deals → commissions → payroll → approval gate · Reminders |

Every HTTP node retries three times and sends `X-Service-Key`; intake nodes send an `Idempotency-Key`.

## 9. Folder structure

```
backend/app/
  config.py  db.py  models.py  security.py  core.py  shared.py  platform.py  main.py  seed.py  synthetic.py
  integrations/   llm_api, google_api, crm_api, phone_api, vector_store (each real + fake)
  agents/         recruitment, sales, finance (schemas, prompts, graphs, offline answers)
  modules/        recruitment, sales (+ policy), finance (+ engines), voice (bridge, g711)
  workers/        tasks.py (Celery)
backend/tests/    one test per PRD acceptance criterion and edge case
backend/alembic/  migrations
frontend/         Next.js dashboard
n8n/              build_workflows.py, workflows/*.json
data/synthetic/   invented résumés, invoices and leads
```

## 10. Not in the MVP

Multi-tenancy, SSO, fine-grained RBAC, multiple ATS or accounting integrations, tax and country-specific payroll,
payments, encrypted per-tenant secrets (secrets are environment variables), data-retention jobs, LangSmith
tracing, inbound phone calls, and voice-agent safeguards beyond the test-number restriction.
