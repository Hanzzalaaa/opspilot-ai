"""Writes the three n8n workflow exports in n8n/workflows/. Run it after changing a workflow here:

    python3 n8n/build_workflows.py

n8n is the orchestration spine: triggers, branching, waiting for a person, retries. Every step is one idempotent
call to the OpsPilot API, which owns the state and the logic. The workflows read two environment variables that
docker-compose sets on the n8n container: OPSPILOT_API_URL and OPSPILOT_SERVICE_KEY.
"""

import json
import uuid
from pathlib import Path

API = "={{ $env.OPSPILOT_API_URL }}"
KEY = "={{ $env.OPSPILOT_SERVICE_KEY }}"
OUT = Path(__file__).parent / "workflows"


class Flow:
    def __init__(self, name: str) -> None:
        self.name, self.nodes, self.links = name, [], {}

    def add(self, name: str, kind: str, version: float, params: dict, at: tuple[int, int], **extra) -> str:
        node = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{name}")), "name": name,
            "type": f"n8n-nodes-base.{kind}", "typeVersion": version, "position": list(at), "parameters": params, **extra,
        }
        if kind == "webhook":
            node["webhookId"] = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{name}/hook"))
        self.nodes.append(node)
        return name

    def link(self, a: str, b: str, output: int = 0) -> None:
        outs = self.links.setdefault(a, {"main": []})["main"]
        while len(outs) <= output:
            outs.append([])
        outs[output].append({"node": b, "type": "main", "index": 0})

    def chain(self, *names: str) -> None:
        for a, b in zip(names, names[1:], strict=False):
            self.link(a, b)

    # ---- node shorthands

    def webhook(self, name: str, path: str, at) -> str:
        return self.add(name, "webhook", 2, {"httpMethod": "POST", "path": path, "responseMode": "onReceived", "options": {}}, at)

    def schedule(self, name: str, rule: dict, at) -> str:
        return self.add(name, "scheduleTrigger", 1.2, {"rule": {"interval": [rule]}}, at)

    def api(self, name: str, method: str, path: str, at, body: str | None = None, key: str | None = None) -> str:
        """One call to the API with the service key, retried three times with a growing wait."""
        headers = [{"name": "X-Service-Key", "value": KEY}]
        if key:
            headers.append({"name": "Idempotency-Key", "value": key})
        params = {
            "method": method, "url": f"{API}{path}", "sendHeaders": True, "headerParameters": {"parameters": headers},
            "options": {"timeout": 60000},
        }
        if body is not None:
            params.update(sendBody=True, specifyBody="json", jsonBody=body)
        return self.add(name, "httpRequest", 4.2, params, at, retryOnFail=True, maxTries=3, waitBetweenTries=3000)

    def wait_seconds(self, name: str, seconds: int, at) -> str:
        return self.add(name, "wait", 1.1, {"amount": seconds, "unit": "seconds"}, at, webhookId=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{name}/wait")))

    def wait_for_person(self, name: str, at) -> str:
        """Stops here until the API calls this execution's resume address: when the approval is decided."""
        return self.add(name, "wait", 1.1, {"resume": "webhook", "httpMethod": "POST", "options": {}}, at, webhookId=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{name}/wait")))

    def when(self, name: str, left: str, op: str, right: str, at) -> str:
        cond = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{self.name}/{name}/c")), "leftValue": left, "rightValue": right, "operator": {"type": "string", "operation": op}}
        if op in ("notEmpty", "empty", "true"):
            cond["operator"]["singleValue"] = True
        return self.add(name, "if", 2.2, {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2}, "conditions": [cond], "combinator": "and"}, "options": {}}, at)

    def note(self, name: str, at) -> str:
        return self.add(name, "noOp", 1, {}, at)

    def approval_gate(self, label: str, entity: str, x: int, y: int, after: str) -> str:
        """After `after`: find the approval the API raised for this entity, give it this run's resume address, and
        wait for the person. Returns the wait node, whose output carries {approval_id, decision, note}."""
        pause = self.wait_seconds(f"Give the AI a moment ({label})", 10, (x, y))
        find = self.api(f"Find pending approval ({label})", "GET", f"/api/entities/{{{{ {entity} }}}}/pending-approval", (x + 220, y))
        ready = self.when(f"Approval raised? ({label})", "={{ $json.id }}", "notEmpty", "", (x + 440, y))
        hand = self.api(f"Register resume address ({label})", "POST", "/api/approvals/{{ $json.id }}/resume-url", (x + 660, y), body='={{ JSON.stringify({ resume_url: $execution.resumeUrl }) }}')
        person = self.wait_for_person(f"Wait for the decision ({label})", (x + 880, y))
        self.chain(after, pause, find, ready)
        self.link(ready, hand, 0)
        # Not raised yet: look again, for five minutes at most. Many runs need no person at all (a lead told to
        # wait, an invoice with no exception), and those must end and not poll for ever.
        again = self.when(f"Keep looking? ({label})", "={{ String($runIndex < 30) }}", "equals", "true", (x + 440, y + 180))
        self.link(ready, again, 1)
        self.link(again, pause, 0)
        self.link(again, self.note(f"No approval was needed ({label})", (x + 660, y + 180)), 1)
        self.link(hand, person)
        return person

    def save(self, filename: str) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        data = {"id": uuid.uuid5(uuid.NAMESPACE_URL, self.name).hex[:16], "name": self.name, "nodes": self.nodes, "connections": self.links, "active": False, "settings": {"executionOrder": "v1"}, "pinData": {}, "tags": []}
        (OUT / filename).write_text(json.dumps(data, indent=2) + "\n")


def recruitment() -> None:
    f = Flow("OpsPilot 01 - Recruitment")
    # Application in (form, API, or Gmail through the trigger below) -> candidate -> recruiter decision.
    hook = f.webhook("Application received", "opspilot/application", (0, 0))
    intake = f.api("Create candidate (validate, dedupe, store, acknowledge)", "POST", "/api/recruitment/applications/webhook", (220, 0), body="={{ JSON.stringify($json.body) }}", key="={{ $json.body.message_id || $execution.id }}")
    dup = f.when("Duplicate application?", "={{ String($json.duplicate) }}", "equals", "true", (440, 0))
    f.chain(hook, intake, dup)
    f.link(dup, f.note("Existing record found: stop", (660, -140)), 0)
    gate_start = f.note("New candidate: AI extraction and review run on the worker", (660, 60))
    f.link(dup, gate_start, 1)
    person = f.approval_gate("candidate", "$('Create candidate (validate, dedupe, store, acknowledge)').item.json.candidate_id", 880, 60, gate_start)
    ok = f.when("Interview approved?", "={{ $json.body.decision }}", "equals", "approve_interview", (1980, 60))
    f.link(person, ok)
    f.link(ok, f.note("Slots emailed by the API; the candidate's reply comes in below", (2200, -20)), 0)
    f.link(ok, f.note("Information requested, manual review, or rejected by the recruiter", (2200, 140)), 1)

    # Candidate emails (confirmation, reschedule, question, document, withdrawal, complex).
    mail = f.webhook("Candidate email received", "opspilot/candidate-email", (0, 360))
    gmail = f.add("Gmail: new candidate email (attach a credential, then enable)", "gmailTrigger", 1.2, {"pollTimes": {"item": [{"mode": "everyMinute"}]}, "simple": True, "filters": {"labelIds": ["INBOX"]}}, (0, 520), disabled=True)
    shape = f.add("Shape Gmail message", "set", 3.4, {"assignments": {"assignments": [{"id": "1", "name": "body", "type": "object", "value": "={{ { from: ($json.From || '').replace(/.*<|>.*/g, ''), subject: $json.Subject, body: $json.snippet, message_id: $json.id } }}"}]}, "options": {}}, (220, 520))
    handle = f.api("Classify intent and act", "POST", "/api/recruitment/inbound-email", (440, 360), body="={{ JSON.stringify($json.body) }}")
    handoff = f.when("Needs a person?", "={{ String($json.handoff) }}", "equals", "true", (660, 360))
    f.chain(mail, handle, handoff)
    f.chain(gmail, shape, handle)
    f.link(handoff, f.note("Recruiter notified in the dashboard", (880, 300)), 0)
    f.link(handoff, f.note("Handled automatically", (880, 440)), 1)
    f.save("recruitment.json")


def sales() -> None:
    f = Flow("OpsPilot 02 - Sales")
    hook = f.webhook("New lead", "opspilot/lead", (0, 0))
    ingest = f.api("Ingest lead (dedupe, CRM, queue research)", "POST", "/api/sales/leads/webhook", (220, 0), body="={{ JSON.stringify($json.body) }}", key="={{ $json.headers['idempotency-key'] || $json.body.email }}")
    dup = f.when("Lead already exists?", "={{ String($json.duplicate) }}", "equals", "true", (440, 0))
    f.chain(hook, ingest, dup)
    f.link(dup, f.note("Duplicate outreach prevented", (660, -140)), 0)
    start = f.note("Research, plan and policy check run on the worker", (660, 60))
    f.link(dup, start, 1)
    person = f.approval_gate("lead", "$('Ingest lead (dedupe, CRM, queue research)').item.json.lead_id", 880, 60, start)
    ok = f.when("Outreach approved?", "={{ $json.body.decision }}", "equals", "approve", (1980, 60))
    f.link(person, ok)
    f.link(ok, f.note("Sent by the API after a second policy check", (2200, -20)), 0)
    f.link(ok, f.note("Rejected: lead moved to manual review", (2200, 140)), 1)

    reply = f.webhook("Lead reply received", "opspilot/lead-reply", (0, 360))
    act = f.api("Classify intent, plan, policy, act", "POST", "/api/sales/inbound", (220, 360), body="={{ JSON.stringify($json.body) }}")
    f.chain(reply, act)

    flush = f.schedule("Every 5 minutes", {"field": "minutes", "minutesInterval": 5}, (0, 620))
    f.chain(flush, f.api("Send queued CRM updates", "POST", "/api/sales/crm/flush", (220, 620)))
    daily = f.schedule("Every day at 18:00", {"field": "days", "daysInterval": 1, "triggerAtHour": 18}, (0, 800))
    weekly = f.schedule("Every Monday at 09:00", {"field": "weeks", "weeksInterval": 1, "triggerAtDay": [1], "triggerAtHour": 9}, (0, 960))
    f.chain(daily, f.api("Daily sales report", "GET", "/api/sales/reports/daily", (220, 800)), f.note("Report ready (add an email or Slack node here)", (440, 880)))
    f.chain(weekly, f.api("Weekly sales report", "GET", "/api/sales/reports/weekly", (220, 960)), "Report ready (add an email or Slack node here)")
    f.save("sales.json")


def finance() -> None:
    f = Flow("OpsPilot 03 - Finance and Payroll")
    hook = f.add("Invoice file received", "webhook", 2, {"httpMethod": "POST", "path": "opspilot/invoice", "responseMode": "onReceived", "options": {"binaryPropertyName": "data"}}, (0, 0), webhookId=str(uuid.uuid5(uuid.NAMESPACE_URL, "finance/invoice/hook")))
    upload = f.add(
        "Store invoice and queue extraction", "httpRequest", 4.2,
        {
            "method": "POST", "url": f"{API}/api/finance/invoices", "sendHeaders": True,
            "headerParameters": {"parameters": [{"name": "X-Service-Key", "value": KEY}, {"name": "Idempotency-Key", "value": "={{ $json.headers['idempotency-key'] || $execution.id }}"}]},
            "sendBody": True, "contentType": "multipart-form-data",
            "bodyParameters": {"parameters": [{"parameterType": "formBinaryData", "name": "file", "inputDataFieldName": "data0"}]},
            "options": {"timeout": 60000},
        },
        (220, 0), retryOnFail=True, maxTries=3, waitBetweenTries=3000,
    )
    f.chain(hook, upload)
    person = f.approval_gate("invoice", "$('Store invoice and queue extraction').item.json.invoice_id", 440, 0, upload)
    ok = f.when("Approved by the finance manager?", "={{ $json.body.decision }}", "contains", "approve", (1540, 0))
    f.link(person, ok)
    f.link(ok, f.note("Approved record: included in exports", (1760, -80)), 0)
    f.link(ok, f.note("Rejected: excluded from every export", (1760, 80)), 1)

    month = f.schedule("First day of the month, 06:00", {"field": "months", "monthsInterval": 1, "triggerAtDayOfMonth": 1, "triggerAtHour": 6}, (0, 360))
    period = "={{ JSON.stringify({ period: $now.minus({ months: 1 }).toFormat('yyyy-MM') }) }}"
    deals = f.api("Sync closed deals from the CRM", "POST", "/api/finance/deals/sync", (220, 360))
    com = f.api("Calculate commissions (versioned rules)", "POST", "/api/finance/commissions/calculate", (440, 360), body=period)
    pay = f.api("Run payroll (deterministic engine)", "POST", "/api/finance/payroll/runs", (660, 360), body=period)
    f.chain(month, deals, com, pay)
    gate = f.approval_gate("payroll", "$('Run payroll (deterministic engine)').item.json.id", 880, 360, pay)
    done = f.when("Payroll approved?", "={{ $json.body.decision }}", "equals", "approve", (1980, 360))
    f.link(gate, done)
    f.link(done, f.note("Approved: export from the dashboard (CSV or Google Sheets). No payment is made.", (2200, 280)), 0)
    f.link(done, f.note("Rejected: fix the inputs and run payroll again", (2200, 440)), 1)

    hourly = f.schedule("Every hour", {"field": "hours", "hoursInterval": 1}, (0, 660))
    f.chain(hourly, f.api("Raise finance reminders", "POST", "/api/finance/reminders/run", (220, 660)))
    f.save("finance.json")


if __name__ == "__main__":
    recruitment()
    sales()
    finance()
    print("\n".join(sorted(p.name for p in OUT.glob("*.json"))))
