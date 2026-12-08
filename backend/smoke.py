"""An end-to-end pass over a running stack, through the public API only.

    python smoke.py [http://localhost:8000]      (reads SEED_PASSWORD and SERVICE_KEY from ../.env or the environment)
"""

import os
import sys
import time
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
DATA = Path(__file__).parent.parent / "data" / "synthetic"
env = dict(line.split("=", 1) for line in (Path(__file__).parent.parent / ".env").read_text().splitlines() if "=" in line and not line.startswith("#")) if (Path(__file__).parent.parent / ".env").exists() else {}
PASSWORD = os.environ.get("SEED_PASSWORD") or env.get("SEED_PASSWORD", "")
SERVICE = {"X-Service-Key": os.environ.get("SERVICE_KEY") or env.get("SERVICE_KEY", "dev-service-key")}
http = httpx.Client(base_url=BASE, timeout=120)
failures = 0


def auth(role: str) -> dict:
    r = http.post("/api/auth/login", json={"email": f"{role}@opspilot.example", "password": PASSWORD})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def check(label: str, ok: bool, detail: object = "") -> None:
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  — {detail}" if detail != "" else ""))


def wait(fn, seconds: int = 90):
    """Poll until fn() returns something truthy (the worker does the processing)."""
    end = time.time() + seconds
    while time.time() < end:
        out = fn()
        if out:
            return out
        time.sleep(2)
    return None


def decide(entity: str, action: str, role: str) -> httpx.Response:
    approval = wait(lambda: (http.get(f"/api/entities/{entity}/pending-approval", headers=SERVICE).json() or {}).get("id"))
    return http.post(f"/api/approvals/{approval}/decide", json={"action": action}, headers=auth(role))


admin = auth("admin")
print("integrations:", {i["name"]: f"{i['mode']}/{i['status']}" for i in http.get("/api/integrations", headers=admin).json()})
stamp = int(time.time())

# ---- recruitment
job = http.get("/api/recruitment/jobs", headers=admin).json()[0]["id"]
resume = (DATA / "resume_ayesha_demo.pdf").read_bytes() + f"\n% smoke {stamp}\n".encode()  # new bytes each run
cid = http.post("/api/recruitment/applications", data={"job_id": job, "email": f"ayesha.demo+{stamp}@example.com"}, files={"file": ("resume.pdf", resume)}).json()["candidate_id"]
cand = wait(lambda: (c := http.get(f"/api/recruitment/candidates/{cid}", headers=admin).json())["status"] in ("pending_review", "manual_review") and c)
check("recruitment: résumé processed by the worker", bool(cand) and cand["status"] == "pending_review", cand and {k: cand["extracted"].get(k) for k in ("name", "experience_years", "skills")})
check("recruitment: no slot can be confirmed before approval", http.post(f"/api/recruitment/candidates/{cid}/confirm-slot", json={"slot": "2027-01-04T05:00:00+00:00"}, headers=SERVICE).status_code == 409)
slots = decide(cid, "approve_interview", "recruiter").json().get("offered_slots", [])
booked = http.post(f"/api/recruitment/candidates/{cid}/confirm-slot", json={"slot": slots[0]}, headers=SERVICE).json() if slots else {}
check("recruitment: interview scheduled after approval", booked.get("scheduled") is True, booked.get("starts_at"))
http.post(f"/api/recruitment/candidates/{cid}/request-hire", headers=auth("recruiter"))
hired = decide(cid, "approve_hire", "hiring_manager").json()
check("recruitment: hire approval starts onboarding", hired.get("status") == "hired", hired.get("employee_id"))

# ---- sales
http.put("/api/sales/settings/autonomy", json={"level": 2}, headers=auth("sales_manager"))
lead = http.post("/api/sales/leads/webhook", json={"name": "Farah Example", "email": f"farah+{stamp}@demo-technologies.example", "company": "Python Software Foundation", "website": "https://www.python.org", "title": "Head of Operations", "timezone": "Europe/London", "consent_email": True}, headers={**SERVICE, "Idempotency-Key": f"smoke-{stamp}"}).json()["lead_id"]
approval = wait(lambda: (a := http.get(f"/api/entities/{lead}/pending-approval", headers=SERVICE).json()).get("id") and a)
draft = (approval or {}).get("payload", {}).get("action", {})
research = http.get(f"/api/sales/leads/{lead}", headers=admin).json()["research"]
check("sales: research has sourced facts", research.get("research_status") == "completed" and bool(research.get("source_urls")), (research.get("verified_facts") or [""])[0][:120])
check("sales: drafted, waiting for the sales manager", draft.get("next_action") == "SEND_EMAIL", draft.get("email_subject"))
sent = decide(lead, "approve", "sales_manager").json()
check("sales: approved outreach sent", sent.get("executed") is True)
gone = http.post("/api/sales/inbound", json={"from": f"farah+{stamp}@demo-technologies.example", "subject": "Re", "body": "Please take me off your list."}, headers=SERVICE).json()
check("sales: opt-out stops everything", gone.get("action") == "STOP_COMMUNICATION" and http.post(f"/api/sales/leads/{lead}/plan", headers=SERVICE).json().get("blocked_by") == ["unsubscribed"])

# ---- finance
fm = auth("finance_manager")
number = f"INV-SMOKE-{stamp}"
text = (DATA / "product_knowledge.md").read_text()[:0] + f"INVOICE\nVendor: Demo Vendor\nInvoice Number: {number}\nInvoice Date: 2026-12-01\nDue Date: 2026-12-31\nCurrency: USD\n\nCloud hosting 1 x 1000.00 = 1000.00\n\nSubtotal: 1000.00\nTax: 100.00\nTotal: {{total}}\n"
good = http.post("/api/finance/invoices", files={"file": ("invoice.txt", text.format(total="1100.00").encode())}, headers=fm).json()["invoice_id"]
inv = wait(lambda: (i := http.get(f"/api/finance/invoices/{good}", headers=fm).json())["validation_status"] != "pending" and i)
check("finance: invoice extracted and validated", bool(inv) and inv["validation_status"] == "passed" and inv["total"] == "1100.00", inv and (inv["invoice_number"], inv["total"]))
dup = http.post("/api/finance/invoices", files={"file": ("invoice.txt", text.format(total="1100.00").encode())}, headers=fm).json()["invoice_id"]
inv2 = wait(lambda: (i := http.get(f"/api/finance/invoices/{dup}", headers=fm).json())["validation_status"] != "pending" and i)
check("finance: duplicate invoice blocked", bool(inv2) and inv2["validation_status"] == "blocked", inv2 and [i["rule"] for i in inv2["issues"]])
bad = http.post("/api/finance/invoices", files={"file": ("invoice.txt", text.replace(number, number + "-B").format(total="1250.00").encode())}, headers=fm).json()["invoice_id"]
inv3 = wait(lambda: (i := http.get(f"/api/finance/invoices/{bad}", headers=fm).json())["validation_status"] != "pending" and i)
check("finance: wrong total found and explained", bool(inv3) and "amount_mismatch" in [i["rule"] for i in inv3["issues"]], inv3 and inv3["explanation"][:160])
check("finance: recruiter cannot approve an invoice", decide(good, "approve", "recruiter").status_code == 403)
check("finance: finance manager approval recorded", decide(good, "approve", "finance_manager").json().get("approval_status") == "approved")

runs = http.get("/api/executions", headers=admin).json()
check("platform: executions logged with cost", len(runs) > 5, {"runs": len(runs), "failed": sum(r["status"] == "failed" for r in runs), "llm_cost_usd": http.get("/api/overview", headers=admin).json()["llm_cost_usd"]})
sys.exit(1 if failures else 0)
