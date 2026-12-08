# OpsPilot AI

AI-powered business process automation for three departments, on one shared core:

1. **Recruitment** — application intake, résumé extraction, an evidence summary for the recruiter, interview
   scheduling, candidate email handling, onboarding.
2. **Sales** — lead ingestion, research, a next-action planner, a deterministic policy engine, email outreach, a
   real-time voice agent, CRM synchronisation, reporting.
3. **Finance and payroll** — invoice extraction and validation, timesheets, commissions, payroll, approvals,
   exports.

The rule throughout: **the model proposes, code decides, a person approves.** Models extract, summarise, classify
and draft. Policies, validation and every amount of money are plain Python. Hiring, rejection, restricted outreach
and every financial record wait for a named role.

> **About this repository.** OpsPilot AI is a proof of concept built new for this submission. It is not production
> software and has not run for a real customer. The voice bridge adapts the GPT-Live protocol handling and audio
> conversion from the author's earlier project, NeverLoseLead. All people, companies and amounts in `data/` are
> invented.

Design: [docs/TDD.md](docs/TDD.md).

## Run it

Needs Docker. Nothing else is required: with no credentials every integration runs as a fake that records what it
would have done.

```bash
cp .env.example .env      # set JWT_SECRET, SERVICE_KEY, STREAM_SECRET and SEED_PASSWORD; keys are optional
make up                   # postgres, redis, qdrant, n8n, api, worker, beat, web
make n8n-import           # load the three workflows into n8n
```

| | |
| --- | --- |
| Dashboard | Builds and runs in Docker. Used in a browser against the live stack: add a lead, upload an invoice, upload a résumé and open the candidate's review, approve an outreach email and reject an invoice exception with a note, and the executions list. **Not used in a browser:** CSV import, simulate reply, payroll and commission actions, knowledge upload, settings, and notification links (not wired) |
| API and docs | http://localhost:8000/docs |
| n8n | http://localhost:5678 |

Sign in as `<role>@opspilot.example` with the password you set as `SEED_PASSWORD`. Roles: `admin`, `recruiter`,
`hiring_manager`, `sales_manager`, `sdr`, `account_executive`, `finance_manager`, `hr_manager`. `admin` can do
everything; the others see and approve only what their role allows.

Sample files are in [data/synthetic](data/synthetic) (`make synthetic` rewrites them).

### Integrations

| Integration | Real when `.env` has | Otherwise |
| --- | --- | --- |
| Text model (`gpt-6-luna`), embeddings | `OPENAI_API_KEY` | Offline answers computed by plain code from the input |
| Voice (`gpt-live-1` + `gpt-6-luna`) and Twilio | `OPENAI_API_KEY`, `TWILIO_*`, `VOICE_TEST_NUMBER`, a public `PUBLIC_URL` | Calls are recorded, not placed |
| Gmail, Calendar, Sheets | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | Emails, events and sheets are recorded in memory |
| HubSpot | `HUBSPOT_TOKEN` | Contacts and notes kept in memory |
| Groq | `GROQ_API_KEY` | Not used (it is only a fallback when OpenAI fails) |

Google needs one consent, once: with `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` set, run
`cd backend && .venv/bin/python google_consent.py`, open the link and approve; the refresh token is written to
`.env`. While the Google app is in testing mode the token lasts 7 days.

The Integrations page of the dashboard shows which mode each one is in. Set `EMAIL_TEST_TO` while developing: every
outgoing email and calendar invite then goes to that one address.

### Voice calls

An outbound call can only ring `VOICE_TEST_NUMBER`. That is enforced twice: by the policy engine and again where
the call is placed.

```bash
make tunnel                                   # ngrok; put the https address in .env as PUBLIC_URL, then restart api
docker compose exec api python -m app.modules.voice.check   # self-test against GPT-Live; rings nobody
```

**Without a phone.** Open a lead that has voice consent and press **Talk in browser** (sales manager): the
same agent answers through the computer's microphone, and nothing is dialled. This needs `TWILIO_API_KEY_SID`,
`TWILIO_API_KEY_SECRET` and `TWILIO_TWIML_APP_SID` (a Twilio TwiML app whose voice URL is
`PUBLIC_URL/api/voice/browser-twiml`; change it there whenever the tunnel's address changes).

**To a phone.** Create a lead whose phone is the test number with voice consent, and press **Start voice call** on the lead
(sales manager). The transcript, tools used, summary and cost appear on the lead afterwards.

## A five-minute walk through

**Recruitment.** Recruitment → submit `resume_ayesha_demo.pdf` for the seeded job. A candidate appears with
extracted fields and an evidence review. Approvals → *Approve interview* (as recruiter): three free slots are
emailed. Confirm one (`POST /api/recruitment/candidates/{id}/confirm-slot`, or the candidate's reply through
`POST /api/recruitment/inbound-email`): a calendar event and a confirmation email. *Request hire* → the hiring
manager approves → an employee, onboarding tasks, a welcome email and an orientation event. Try
`resume_corrupted.pdf`, `resume_no_email.pdf` and `resume_prompt_injection.pdf` too.

**Sales.** Sales → add a lead (or import `leads.csv`). Research, a proposed next action and a policy decision
appear. At autonomy level 2 the first email waits in Approvals for the sales manager. Use *Simulate reply* with
"Can we book a demo at 2026-12-15T10:00:00+00:00?" (a meeting is booked), a product question (answered from the
knowledge base), or "unsubscribe" (everything planned is cancelled, for good).

**Finance.** Finance → upload `invoice_valid.pdf` (passes, waits for approval), the same file again (blocked as a
duplicate), `invoice_wrong_total.pdf` (exception, with an explanation), `invoice_unsupported_currency.pdf`
(blocked). Commissions → calculate `2026-11` → approve. Submit and approve a timesheet, then Payroll → run
`2026-11` → approve → export CSV. Exporting before approval is refused.

**Executions.** Every run above is on the Workflow Executions page with its steps, model usage and cost. A failed
run has a Retry button.

## Tests

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
make test      # 61 tests, about two minutes; no network, no keys, in-memory database
```

The first tests in each file are the PRD's acceptance criteria, in the PRD's order:

| PRD | File | Acceptance criteria | Edge cases also covered |
| --- | --- | --- | --- |
| 01 Recruitment | `tests/test_recruitment.py` | `test_1` … `test_8` | corrupted résumé, missing email, invalid model JSON, calendar conflict, Gmail failure and retry, instructions hidden in a résumé, wrong role approving, duplicate webhook, candidate email intents |
| 02 Sales | `tests/test_sales.py` | `test_1` … `test_10` | duplicate webhook and lead, website unavailable, CRM unavailable, slot unavailable, quiet hours, frequency limit, autonomy levels, follow-ups, a whole voice call against a scripted GPT-Live |
| 03 Finance | `tests/test_finance.py` | `test_1` … `test_10` | unsupported currency, unknown vendor, contract mismatch, extraction failure and retry, missing timesheet, unapproved overtime, negative pay, contract change, refunded deal, access to salaries, repeated upload |

## What was checked, and how

| Check | Result |
| --- | --- |
| Test suite on fakes | 61 passed |
| Text agents against the real `gpt-6-luna` (extraction, review, intents, research, planner, invoice) | Ran; structured output valid; the résumé with hidden instructions was reported as documenting none of the requirements |
| GPT-Live session through the real bridge (`voice.check`, simulated silent phone line) | Session opened, the agent spoke its opening line, audio reached the line side |
| The whole stack in Docker with the real `gpt-6-luna` (`python backend/smoke.py`) | 14 of 14 passed: résumé to onboarding, lead to approved outreach and opt-out, invoice checks and approval by role, executions with cost. Google and HubSpot were fakes in that run |
| n8n (3.4.5): import of the three workflows | Imported; importing twice does not duplicate them |
| n8n: all three workflows run for real | **Sales:** a lead posted to its webhook was ingested, the run waited for the sales manager, resumed on approval and finished; the five-minute CRM branch ran on its schedule. **Recruitment:** an application was ingested, the run waited for the recruiter, resumed on approval; the candidate's reply through the second webhook was classified and the interview was scheduled. **Finance:** an invoice file posted to the webhook was stored and extracted, the run waited for the finance manager, resumed on approval |
| n8n: the Gmail trigger, the monthly payroll branch and the daily/weekly/hourly branches | **Not run** (the Gmail trigger is disabled until a credential is attached; the others wait for their time) |
| Dashboard | http://localhost:3000 |
| API and docs | http://localhost:8000/docs |
| n8n | http://localhost:5678 |

Sign in as `<role>@opspilot.example` with the password you set as `SEED_PASSWORD`. Roles: `admin`, `recruiter`,
`hiring_manager`, `sales_manager`, `sdr`, `account_executive`, `finance_manager`, `hr_manager`. `admin` can do
everything; the others see and approve only what their role allows.

Sample files are in [data/synthetic](data/synthetic) (`make synthetic` rewrites them).

### Integrations

| Integration | Real when `.env` has | Otherwise |
| --- | --- | --- |
| Text model (`gpt-6-luna`), embeddings | `OPENAI_API_KEY` | Offline answers computed by plain code from the input |
| Voice (`gpt-live-1` + `gpt-6-luna`) and Twilio | `OPENAI_API_KEY`, `TWILIO_*`, `VOICE_TEST_NUMBER`, a public `PUBLIC_URL` | Calls are recorded, not placed |
| Gmail, Calendar, Sheets | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | Emails, events and sheets are recorded in memory |
| HubSpot | `HUBSPOT_TOKEN` | Contacts and notes kept in memory |
| Groq | `GROQ_API_KEY` | Not used (it is only a fallback when OpenAI fails) |

Google needs one consent, once: with `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` set, run
`cd backend && .venv/bin/python google_consent.py`, open the link and approve; the refresh token is written to
`.env`. While the Google app is in testing mode the token lasts 7 days.

The Integrations page of the dashboard shows which mode each one is in. Set `EMAIL_TEST_TO` while developing: every
outgoing email and calendar invite then goes to that one address.

### Voice calls

An outbound call can only ring `VOICE_TEST_NUMBER`. That is enforced twice: by the policy engine and again where
the call is placed.

```bash
make tunnel                                   # ngrok; put the https address in .env as PUBLIC_URL, then restart api
docker compose exec api python -m app.modules.voice.check   # self-test against GPT-Live; rings nobody
```

Then create a lead whose phone is the test number with voice consent, and press **Start voice call** on the lead
(sales manager). The transcript, tools used, summary and cost appear on the lead afterwards.

## A five-minute walk through

**Recruitment.** Recruitment → submit `resume_ayesha_demo.pdf` for the seeded job. A candidate appears with
extracted fields and an evidence review. Approvals → *Approve interview* (as recruiter): three free slots are
emailed. Confirm one (`POST /api/recruitment/candidates/{id}/confirm-slot`, or the candidate's reply through
`POST /api/recruitment/inbound-email`): a calendar event and a confirmation email. *Request hire* → the hiring
manager approves → an employee, onboarding tasks, a welcome email and an orientation event. Try
`resume_corrupted.pdf`, `resume_no_email.pdf` and `resume_prompt_injection.pdf` too.

**Sales.** Sales → add a lead (or import `leads.csv`). Research, a proposed next action and a policy decision
appear. At autonomy level 2 the first email waits in Approvals for the sales manager. Use *Simulate reply* with
"Can we book a demo at 2026-12-15T10:00:00+00:00?" (a meeting is booked), a product question (answered from the
knowledge base), or "unsubscribe" (everything planned is cancelled, for good).

**Finance.** Finance → upload `invoice_valid.pdf` (passes, waits for approval), the same file again (blocked as a
duplicate), `invoice_wrong_total.pdf` (exception, with an explanation), `invoice_unsupported_currency.pdf`
(blocked). Commissions → calculate `2026-11` → approve. Submit and approve a timesheet, then Payroll → run
`2026-11` → approve → export CSV. Exporting before approval is refused.

**Executions.** Every run above is on the Workflow Executions page with its steps, model usage and cost. A failed
run has a Retry button.

## Tests

```bash
cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
make test      # 61 tests, about two minutes; no network, no keys, in-memory database
```

The first tests in each file are the PRD's acceptance criteria, in the PRD's order:

| PRD | File | Acceptance criteria | Edge cases also covered |
| --- | --- | --- | --- |
| 01 Recruitment | `tests/test_recruitment.py` | `test_1` … `test_8` | corrupted résumé, missing email, invalid model JSON, calendar conflict, Gmail failure and retry, instructions hidden in a résumé, wrong role approving, duplicate webhook, candidate email intents |
| 02 Sales | `tests/test_sales.py` | `test_1` … `test_10` | duplicate webhook and lead, website unavailable, CRM unavailable, slot unavailable, quiet hours, frequency limit, autonomy levels, follow-ups, a whole voice call against a scripted GPT-Live |
| 03 Finance | `tests/test_finance.py` | `test_1` … `test_10` | unsupported currency, unknown vendor, contract mismatch, extraction failure and retry, missing timesheet, unapproved overtime, negative pay, contract change, refunded deal, access to salaries, repeated upload |

## What was checked, and how

| Check | Result |
| --- | --- |
| Test suite on fakes | 61 passed |
| Text agents against the real `gpt-6-luna` (extraction, review, intents, research, planner, invoice) | Ran; structured output valid; the résumé with hidden instructions was reported as documenting none of the requirements |
| GPT-Live session through the real bridge (`voice.check`, simulated silent phone line) | Session opened, the agent spoke its opening line, audio reached the line side |
| The whole stack in Docker with the real `gpt-6-luna` (`python backend/smoke.py`) | 14 of 14 passed: résumé to onboarding, lead to approved outreach and opt-out, invoice checks and approval by role, executions with cost. Google and HubSpot were fakes in that run |
| n8n (3.4.5): import of the three workflows | Imported; importing twice does not duplicate them |
| n8n: the sales workflow run for real | A lead posted to its webhook was ingested, the run waited for the sales manager, resumed when the approval was given through the API, and finished |
| n8n: the recruitment and finance workflows | Imported, **not run**. Their approval step is the same generated pattern as the sales one |
| n8n: the Gmail trigger and the scheduled branches | **Not run** (the Gmail trigger is disabled until a credential is attached) |
| Dashboard | Builds and runs in Docker; every route answers. It was looked at in a browser against a backend on fakes, where sign-in was the only form used; the other forms are **not exercised in a browser** |
| A real spoken call with the agent, from the browser (Twilio browser calling → our stream → GPT-Live with `gpt-6-luna`) | **Done, one call:** 3 min 18 s. The agent asked about the need, looked up product facts, recorded "recruitment", read out three free times, confirmed the chosen one and booked it: a real Calendar event, a confirmation email, transcript, summary, tools used and cost ($0.23) on the lead, and notes in HubSpot. It also read the meeting link aloud, which it is now told not to do; that fix is **not yet heard on a call** |
| A call to a real phone number through Twilio | **Not connected.** Four attempts to a Pakistani mobile: Twilio accepted each, one rang unanswered, three failed at the carrier before ringing. A US number was refused by Twilio as blocklisted. So ringing a phone and talking on it is **unproven**; the audio path after Twilio is the same one the browser call used |
| Everything live at once (`python backend/smoke.py` with the real model, Gmail, Calendar and HubSpot) | 14 of 14 passed. Emails and invites went to the one `EMAIL_TEST_TO` address |
| Gmail, Calendar, Sheets against the real services | A real email sent; free/busy read; an event created, seen as busy, and cancelled; a sheet created and filled |
| HubSpot against the real service | Leads appeared as contacts with their lead status, and notes were attached. Contacts with a `.example` address (the synthetic data) are refused by HubSpot as invalid; they are marked failed and do not block the queue. Reading closed deals ran against the real service and returned none (the account has no closed-won deal), so the mapping of a real deal is **unproven** |
| Groq fallback | **Not done** (no key) |

To run a workflow in n8n, publish it first (open it and press Publish, or
`docker compose exec n8n n8n publish:workflow --id=<id>`); a workflow's webhooks answer about half a minute later.

## Limits

- A fake integration keeps what it recorded in the memory of its own process, so the API and the worker each
  have their own fake mailbox, calendar and CRM. The database holds the real record of what happened.
- An n8n run waits up to five minutes for an approval to be raised; a run that needs no person ends there.
- No payments are made anywhere. Finance ends at an approved record and an export.
- Payroll is illustrative: no tax, statutory deductions or country rules.
- Lead research reads one public page (the company's home page).
- Secrets are environment variables; there is one tenant; access control is by role only.
- The policy engine's quiet hours, frequency limit and autonomy level are settings, not per-campaign rules.
- "Estimated administrative time saved" on the recruitment metrics is an assumption (20 minutes per processed
  application), labelled as one.

## Layout

```
backend/     FastAPI, LangGraph agents, engines, Celery tasks, tests, migrations
frontend/    Next.js dashboard
n8n/         build_workflows.py and the three exported workflows
data/        synthetic demonstration files
docs/        TDD.md
```
