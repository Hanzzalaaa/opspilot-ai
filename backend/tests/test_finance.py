"""PRD 03 acceptance criteria (the first ten tests, in the PRD's order) and edge cases."""

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app import integrations, synthetic
from app.integrations.llm_api import LlmError
from app.models import ApprovalRequest, Commission, Contract, Deal, Employee, Invoice, PayrollItem, PayrollRun, WorkflowExecution
from app.modules.finance import engines
from tests.conftest import SERVICE, decide, pending

PERIOD = "2026-11"


def upload(client, auth, text=None, name="invoice.txt", data=None, key=None):
    body = data if data is not None else (text or synthetic.invoice_text()).encode()
    headers = {**auth("finance_manager"), **({"Idempotency-Key": key} if key else {})}
    r = client.post("/api/finance/invoices", files={"file": (name, body)}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["invoice_id"]


def employee(db, name):
    return db.scalar(select(Employee).where(Employee.name == name))


def month_entries(overtime_days=0):
    days = [date(2026, 11, d) for d in range(1, 31) if date(2026, 11, d).weekday() < 5]
    return [{"date": d.isoformat(), "hours": 8, "overtime_hours": 2 if i < overtime_days else 0} for i, d in enumerate(days)]


def ready_for_payroll(client, auth, db):
    """Sara: commission approved, a timesheet with 6 overtime hours approved, a 100.00 expense approved."""
    sara = employee(db, "Sara Seller")
    out = client.post("/api/finance/commissions/calculate", json={"period": PERIOD}, headers=auth("finance_manager")).json()
    assert decide(client, auth, out["commissions"][0], "approve", "finance_manager").status_code == 200
    sheet = client.post("/api/finance/timesheets", json={"employee_id": sara.id, "period": PERIOD, "entries": month_entries(3)}, headers=auth("finance_manager")).json()
    assert decide(client, auth, sheet["id"], "approve", "finance_manager").status_code == 200
    exp = client.post("/api/finance/expenses", json={"employee_id": sara.id, "period": PERIOD, "description": "Client travel", "amount": "100.00", "receipt_document_id": "doc_receipt"}, headers=auth("finance_manager")).json()
    assert decide(client, auth, exp["id"], "approve", "finance_manager").status_code == 200
    return sara


def run_payroll(client, auth):
    r = client.post("/api/finance/payroll/runs", json={"period": PERIOD}, headers=auth("finance_manager"))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ acceptance criteria


def test_1_invoice_upload_triggers_processing(client, auth, db):
    inv_id = upload(client, auth, data=synthetic.pdf(synthetic.invoice_text()), name="invoice.pdf")
    keys = [e.workflow_key for e in db.scalars(select(WorkflowExecution).where(WorkflowExecution.entity_id == inv_id).order_by(WorkflowExecution.started_at))]
    assert keys == ["finance.invoice_intake", "finance.invoice"]


def test_2_invoice_is_extracted_as_structured_data(client, auth, db):
    inv = db.get(Invoice, upload(client, auth, data=synthetic.pdf(synthetic.invoice_text()), name="invoice.pdf"))
    assert (inv.invoice_number, inv.vendor_name, inv.currency) == ("INV-2026-001", "Demo Vendor", "USD")
    assert (inv.invoice_date, inv.subtotal, inv.tax, inv.total) == (date(2026, 12, 1), Decimal("1000.00"), Decimal("100.00"), Decimal("1100.00"))
    assert inv.extracted["total"] == "1100.00"  # the model's answer is kept as it came
    assert inv.validation_status == "passed" and inv.approval_status == "pending"


def test_3_duplicate_invoice_is_detected_and_blocked(client, auth, db):
    first = upload(client, auth)
    same_file = db.get(Invoice, upload(client, auth))
    retyped = db.get(Invoice, upload(client, auth, text=synthetic.invoice_text() + "\nThank you for your business.\n"))
    for dup in (same_file, retyped):  # the same bytes, and the same number and vendor in a different file
        assert dup.validation_status == "blocked" and dup.duplicate_of == first
        assert dup.issues[0]["rule"] == "duplicate_invoice" and dup.approval_status == "rejected"
        assert pending(client, auth, dup.id)["id"] is None  # blocked: it never reaches the approval queue


def test_4_incorrect_invoice_total_is_identified(client, auth, db):
    inv = db.get(Invoice, upload(client, auth, text=synthetic.invoice_text("INV-2026-002", total="1250.00")))
    assert inv.validation_status == "exception"
    wrong = next(i for i in inv.issues if i["rule"] == "amount_mismatch")
    assert (wrong["expected"], wrong["found"]) == ("1100.00", "1250.00")
    assert "1250.00" in inv.explanation and inv.total == Decimal("1250.00")  # explained, never corrected
    assert pending(client, auth, inv.id)["kind"] == "invoice_exception"


def test_5_payroll_calculation_is_deterministic(client, auth, db):
    # The PRD's illustration: 2,000 base + 400 commission + 150 overtime + 100 reimbursements - 100 deductions.
    assert engines.net_pay(Decimal("2000"), Decimal("400"), Decimal("150"), Decimal("100"), Decimal("100")) == Decimal("2550.00")
    assert engines.money("0.125") == Decimal("0.13") and engines.money(Decimal("0.1") + Decimal("0.2")) == Decimal("0.30")
    sara = ready_for_payroll(client, auth, db)
    run = run_payroll(client, auth)
    item = db.scalar(select(PayrollItem).where(PayrollItem.run_id == run["id"], PayrollItem.employee_id == sara.id))
    assert (item.base_salary, item.commission, item.overtime, item.reimbursements, item.deductions) == tuple(Decimal(x) for x in ("2000.00", "400.00", "150.00", "100.00", "100.00"))
    assert item.net_payable == Decimal("2550.00") and item.status == "calculated"
    # Run it again: the same run, the same items, the same amounts.
    again = run_payroll(client, auth)
    assert again["id"] == run["id"] and len(db.scalars(select(PayrollRun)).all()) == 1
    assert len(db.scalars(select(PayrollItem).where(PayrollItem.employee_id == sara.id)).all()) == 1


def test_6_commission_comes_from_approved_crm_deals(client, auth, db):
    sara = employee(db, "Sara Seller")
    db.add(Deal(crm_id="D-1003", name="Not approved yet", owner_id="owner-1", amount=Decimal("50000"), approved=False, closed_on=date(2026, 11, 20)))
    db.commit()
    assert client.post("/api/finance/deals/sync", headers=auth("finance_manager")).json() == {"new": 0, "changed": 0}
    client.post("/api/finance/commissions/calculate", json={"period": PERIOD}, headers=auth("finance_manager"))
    com = db.scalar(select(Commission).where(Commission.employee_id == sara.id))
    assert (com.deals_total, com.amount, com.rule_version, com.status) == (Decimal("8000.00"), Decimal("400.00"), "v1", "pending")
    assert [d["crm_id"] for d in com.inputs["deals"]] == ["D-1001", "D-1002"]  # the unapproved deal is not counted
    assert engines.commission(Decimal("15000"), com.inputs["tiers"]) == Decimal("900.00")  # 10,000 at 5% + 5,000 at 8%


def test_7_unapproved_records_are_not_exported(client, auth, db):
    ready_for_payroll(client, auth, db)
    run_payroll(client, auth)
    fm = auth("finance_manager")
    assert client.get(f"/api/finance/exports/payroll.csv?period={PERIOD}", headers=fm).status_code == 409
    approved, waiting = upload(client, auth), upload(client, auth, text=synthetic.invoice_text("INV-2026-009"))
    decide(client, auth, approved, "approve", "finance_manager")
    rows = client.get("/api/finance/exports/invoices.csv", headers=fm).text.strip().splitlines()
    assert len(rows) == 2 and "INV-2026-001" in rows[1] and "INV-2026-009" not in "\n".join(rows)
    assert db.get(Invoice, waiting).approval_status == "pending"


def test_8_finance_manager_approval_is_recorded(client, auth, db):
    inv_id = upload(client, auth)
    assert decide(client, auth, inv_id, "approve", "recruiter").status_code == 403  # not their decision to make
    assert decide(client, auth, inv_id, "approve", "finance_manager", note="Matches the contract").status_code == 200
    inv = db.get(Invoice, inv_id)
    fm = client.get("/api/me", headers=auth("finance_manager")).json()["id"]
    assert (inv.approval_status, inv.approver_id) == ("approved", fm) and inv.approved_at is not None
    approval = db.scalar(select(ApprovalRequest).where(ApprovalRequest.entity_id == inv_id))
    assert (approval.decision, approval.decided_by, approval.note) == ("approve", fm, "Matches the contract")


def test_9_csv_and_google_sheets_reports_are_generated(client, auth, db, google):
    ready_for_payroll(client, auth, db)
    run = run_payroll(client, auth)
    decide(client, auth, run["id"], "approve", "finance_manager")
    fm = auth("finance_manager")
    csv_text = client.get(f"/api/finance/exports/payroll.csv?period={PERIOD}", headers=fm).text
    assert csv_text.splitlines()[0].startswith("period,employee,currency,base_salary") and "Sara Seller,USD,2000.00,400.00,150.00,100.00,100.00,2550.00" in csv_text
    assert client.post(f"/api/finance/exports/payroll/sheets?period={PERIOD}", headers=fm).json()["url"].startswith("https://")
    assert google.sheets[0]["rows"][0][:2] == ["period", "employee"]
    for kind in ("invoices", "commissions", "pending_payments", "expenses", "anomalies"):
        assert client.get(f"/api/finance/reports/{kind}", headers=fm).status_code == 200


def test_10_complete_financial_audit_trail(client, auth, db):
    inv_id = upload(client, auth)
    decide(client, auth, inv_id, "approve", "finance_manager")
    trail = client.get(f"/api/finance/invoices/{inv_id}", headers=auth("finance_manager")).json()["audit_trail"]
    assert [t["action"] for t in trail] == ["invoice.received", "invoice.validated", "approval.requested", "approval.approve"]
    assert trail[0]["detail"]["document"].startswith("doc_") and len(trail[0]["detail"]["sha256"]) == 64
    assert trail[1]["detail"]["extracted"]["total"] == "1100.00"

    sara = ready_for_payroll(client, auth, db)
    run = run_payroll(client, auth)
    decide(client, auth, run["id"], "approve", "finance_manager")
    item = db.scalar(select(PayrollItem).where(PayrollItem.employee_id == sara.id))
    out = client.get(f"/api/finance/payroll/items/{item.id}/audit", headers=auth("finance_manager")).json()
    inputs = out["audit_trail"][0]["detail"]["inputs"]
    assert inputs["contract_version"] == 1 and inputs["commission_rule_version"] == "v1" and inputs["overtime_hours_paid"] == "6.00"
    assert out["audit_trail"][0]["detail"]["net_payable"] == "2550.00"
    assert [t["action"] for t in out["run_trail"]][-1] == "approval.approve" and out["run_trail"][-1]["actor"].startswith("usr_")


# ------------------------------------------------------------------ edge cases


def test_unsupported_currency_blocks_processing(client, auth, db):
    inv = db.get(Invoice, upload(client, auth, text=synthetic.invoice_text("INV-2026-004", currency="XBT")))
    assert inv.validation_status == "blocked" and inv.issues[0]["rule"] == "unsupported_currency"


def test_unknown_vendor_and_contract_mismatch_are_exceptions(client, auth, db):
    unknown = db.get(Invoice, upload(client, auth, text=synthetic.invoice_text("INV-2026-003", vendor="Mystery Supplies")))
    assert [i["rule"] for i in unknown.issues] == ["unknown_vendor"]
    pricey = db.get(Invoice, upload(client, auth, text=synthetic.invoice_text("INV-2026-005", subtotal="2000.00", tax="200.00", total="2200.00")))
    assert [i["rule"] for i in pricey.issues] == ["contract_mismatch"] and pricey.validation_status == "exception"


def test_extraction_error_fails_validation_and_can_be_retried(client, auth, db, llm):
    llm.script["InvoiceExtract"] = [LlmError("openai 500")]
    inv_id = upload(client, auth)
    assert db.get(Invoice, inv_id).issues[0]["rule"] == "extraction_failed"
    failed = db.scalar(select(WorkflowExecution).where(WorkflowExecution.workflow_key == "finance.invoice"))
    assert failed.status == "failed"
    assert client.post(f"/api/executions/{failed.id}/retry", headers=auth("finance_manager")).status_code == 200
    db.expire_all()
    assert db.get(Invoice, inv_id).validation_status == "passed"


def test_missing_timesheet_keeps_the_payroll_record_pending(client, auth, db):
    run = run_payroll(client, auth)
    items = db.scalars(select(PayrollItem).where(PayrollItem.run_id == run["id"])).all()
    assert {i.status for i in items} == {"pending"} and Decimal(run["total"]) == 0


def test_unapproved_overtime_is_not_paid(client, auth, db):
    omar = employee(db, "Omar Ops")
    sheet = client.post("/api/finance/timesheets", json={"employee_id": omar.id, "period": PERIOD, "entries": month_entries(5)}, headers=auth("finance_manager")).json()
    assert Decimal(sheet["overtime_hours"]) == 10
    decide(client, auth, sheet["id"], "approve_without_overtime", "finance_manager")
    run = run_payroll(client, auth)
    item = db.scalar(select(PayrollItem).where(PayrollItem.run_id == run["id"], PayrollItem.employee_id == omar.id))
    assert item.overtime == 0 and item.net_payable == Decimal("1800.00") and "not approved" in item.notes[0]


def test_duplicate_timesheet_and_bad_hours(client, auth, db):
    omar = employee(db, "Omar Ops")
    body = {"employee_id": omar.id, "period": PERIOD, "entries": [{"date": "2026-11-02", "hours": 30}, {"date": "2026-11-03", "hours": 8}, {"date": "2026-11-03", "hours": 8}]}
    sheet = client.post("/api/finance/timesheets", json=body, headers=auth("finance_manager")).json()
    assert any("impossible hours" in i for i in sheet["issues"]) and any("duplicate entry" in i for i in sheet["issues"]) and any("no entry" in i for i in sheet["issues"])
    assert client.post("/api/finance/timesheets", json=body, headers=auth("finance_manager")).status_code == 409


def test_negative_payroll_goes_to_manual_review():
    item = engines.payroll_item(Decimal("100"), Decimal("0"), Decimal("500"), Decimal("0"), {"status": "approved", "overtime_hours": "0", "overtime_approved": True}, Decimal("0"))
    assert item["net_payable"] == Decimal("-400.00") and item["status"] == "manual_review"


def test_changed_contract_uses_the_version_in_force(client, auth, db):
    omar = employee(db, "Omar Ops")
    r = client.post(f"/api/finance/employees/{omar.id}/contracts", json={"effective_from": "2026-12-01", "base_salary": "2500.00", "overtime_rate": "20.00"}, headers=auth("hr_manager"))
    assert r.json()["version"] == 2
    sheet = client.post("/api/finance/timesheets", json={"employee_id": omar.id, "period": PERIOD, "entries": month_entries()}, headers=auth("finance_manager")).json()
    decide(client, auth, sheet["id"], "approve", "finance_manager")
    run = run_payroll(client, auth)
    item = db.scalar(select(PayrollItem).where(PayrollItem.run_id == run["id"], PayrollItem.employee_id == omar.id))
    assert (item.contract_version, item.base_salary) == (1, Decimal("1800.00"))  # November is paid on the November contract
    assert len(db.scalars(select(Contract).where(Contract.employee_id == omar.id)).all()) == 2


def test_refunded_deal_creates_an_adjustment_for_approval(client, auth, db):
    sara = ready_for_payroll(client, auth, db)
    crm = integrations.crm()
    next(d for d in crm.deals if d["crm_id"] == "D-1002")["status"] = "refunded"
    assert client.post("/api/finance/deals/sync", headers=auth("finance_manager")).json()["changed"] == 1
    client.post("/api/finance/commissions/calculate", json={"period": "2026-12"}, headers=auth("finance_manager"))
    adj = db.scalar(select(Commission).where(Commission.employee_id == sara.id, Commission.kind == "adjustment"))
    assert (adj.amount, adj.status, adj.period) == (Decimal("-150.00"), "pending", "2026-12")  # 3,000 at 5%
    assert pending(client, auth, adj.id)["title"].startswith("Commission adjustment")
    paid = db.scalar(select(Commission).where(Commission.employee_id == sara.id, Commission.kind == "earned"))
    assert paid.amount == Decimal("400.00")  # the approved record is not rewritten


def test_salaries_are_for_finance_and_hr_only(client, auth):
    assert client.get("/api/finance/employees", headers=auth("recruiter")).status_code == 403
    assert client.get("/api/finance/payroll/runs", headers=auth("sales_manager")).status_code == 403
    assert client.get("/api/finance/employees", headers=auth("hr_manager")).status_code == 200
    assert client.get("/api/finance/employees").status_code == 401


def test_same_upload_key_is_processed_once(client, auth, db):
    a, b = upload(client, auth, key="drive-file-1"), upload(client, auth, key="drive-file-1")
    assert a == b and len(db.scalars(select(Invoice)).all()) == 1


def test_reminders_are_raised_once(client, auth, db):
    upload(client, auth)
    assert client.post("/api/finance/reminders/run", headers=SERVICE).json()["raised"] == 1
    assert client.post("/api/finance/reminders/run", headers=SERVICE).json()["raised"] == 0
