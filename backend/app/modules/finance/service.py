"""Finance and payroll. The model extracts and explains; the engines validate and calculate; a finance manager
approves. Nothing here pays anyone: the product ends at an approved record and an export."""

import csv
import io
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import integrations
from app.agents import finance as agents
from app.config import get_settings
from app.core import Duplicate, audit, execution, notify, on_decision, request_approval, retryable
from app.integrations.crm_api import CrmError
from app.models import (
    ApprovalRequest,
    AuditLog,
    Commission,
    CommissionRule,
    Contract,
    Deal,
    Document,
    Employee,
    Expense,
    Invoice,
    Notification,
    PayrollItem,
    PayrollRun,
    Timesheet,
    Vendor,
    now,
)
from app.modules.finance import engines
from app.modules.finance.engines import ZERO, money
from app.security import Principal
from app.shared import enqueue, store_document

M = "finance"
FM = "finance_manager"


# ------------------------------------------------------------------ invoices


def receive_invoice(db: Session, filename: str, data: bytes, source: str = "upload", key: str | None = None) -> dict[str, Any]:
    try:
        with execution(db, "finance.invoice_intake", M, key=key, input={"filename": filename, "source": source}) as run:
            doc, _ = store_document(db, "invoice", filename, data, source)
            inv = Invoice(document_id=doc.id, document_hash=doc.sha256)
            db.add(inv)
            db.flush()
            run.entity("invoice", inv.id)
            run.event("document_stored", document=doc.id, readable=doc.readable)
            audit(db, "system", "invoice.received", "invoice", inv.id, document=doc.id, sha256=doc.sha256, source=source)
            out = {"invoice_id": inv.id, "document_id": doc.id}
            run.row.result = out
    except Duplicate as d:
        return {**d.execution.result, "replayed": True}
    enqueue("process_invoice", inv.id)
    return out


@retryable("finance.invoice")
def _retry_invoice(db: Session, input: dict[str, Any], attempts: int) -> None:
    process_invoice(db, input["invoice_id"], attempts)


def process_invoice(db: Session, invoice_id: str, attempts: int = 1) -> None:
    inv = db.get(Invoice, invoice_id)
    if inv is None or inv.approval_status != "pending":
        return
    doc = db.get(Document, inv.document_id)
    with execution(db, "finance.invoice", M, "invoice", inv.id, input={"invoice_id": inv.id}, attempts=attempts) as run:
        if not doc.readable:
            inv.validation_status = "exception"
            inv.issues = [engines.issue("unreadable_document", "exception", "The file could not be read")]
            inv.explanation = "The uploaded file could not be read. Open the original document and enter it by hand."
            _review(db, inv, "Unreadable invoice")
            run.event("document_unreadable", "blocked")
            run.waiting()
            return
        try:
            found = agents.extract_invoice(doc.text)
        except Exception as e:
            inv.validation_status = "exception"
            inv.issues = [engines.issue("extraction_failed", "exception", f"The invoice could not be extracted: {type(e).__name__}")]
            db.commit()
            raise  # recorded as failed, with a dead letter: retry it from the executions page
        # The model's answer is kept untouched; the typed columns are only a parse of it.
        inv.extracted = found.model_dump()
        inv.invoice_number, inv.vendor_name = found.invoice_number, found.vendor_name
        inv.invoice_date, inv.due_date = engines.to_date(found.invoice_date), engines.to_date(found.due_date)
        inv.currency = (found.currency or "").upper()[:3] or None
        inv.subtotal, inv.tax, inv.total = (engines.to_money(v) for v in (found.subtotal, found.tax, found.total))
        inv.line_items = [li.model_dump() for li in found.line_items]
        run.event("invoice_extracted", number=inv.invoice_number, vendor=inv.vendor_name, total=str(inv.total))

        vendor = db.scalar(select(Vendor).where(func.lower(Vendor.name) == (inv.vendor_name or "").lower()))
        inv.vendor_id = vendor.id if vendor else None
        twin = _duplicate(db, inv)
        inv.duplicate_of = twin.id if twin else None
        inv.issues = engines.validate_invoice(
            {"invoice_number": inv.invoice_number, "vendor_name": inv.vendor_name, "invoice_date": inv.invoice_date, "currency": inv.currency, "subtotal": inv.subtotal, "tax": inv.tax, "total": inv.total, "line_items": inv.line_items},
            twin.id if twin else None,
            engines.VendorFacts(vendor.approved, vendor.currency, vendor.contract_amount) if vendor else None,
            get_settings().currencies,
        )
        audit(db, "engine:validation", "invoice.validated", "invoice", inv.id, issues=[i["rule"] for i in inv.issues], extracted=inv.extracted)
        label = f"Invoice {inv.invoice_number or '(no number)'} from {inv.vendor_name or '(unknown vendor)'}"
        if any(i["severity"] == "block" for i in inv.issues):
            inv.validation_status, inv.approval_status = "blocked", "rejected"
            inv.explanation = "; ".join(i["message"] for i in inv.issues if i["severity"] == "block")
            notify(db, FM, M, f"Blocked: {label}", inv.explanation, f"/finance?invoice={inv.id}")
            run.event("processing_blocked", "blocked", rules=[i["rule"] for i in inv.issues])
        elif inv.issues:
            inv.validation_status = "exception"
            inv.explanation = agents.explain(label, inv.issues).explanation
            _review(db, inv, f"Exception: {label}")
            run.event("discrepancy_found", "blocked", rules=[i["rule"] for i in inv.issues])
            run.waiting()
        else:
            inv.validation_status = "passed"
            request_approval(db, M, "invoice", "invoice", inv.id, f"{label}: {inv.currency} {inv.total}", FM, ["approve", "reject"], _invoice_payload(inv))
            run.event("validation_passed")
            run.waiting()


def _duplicate(db: Session, inv: Invoice) -> Invoice | None:
    same_file = db.scalar(select(Invoice).where(Invoice.document_hash == inv.document_hash, Invoice.id != inv.id, Invoice.created_at <= inv.created_at).order_by(Invoice.created_at))
    if same_file is not None:
        return same_file
    if inv.invoice_number and inv.vendor_name:
        return db.scalar(
            select(Invoice).where(Invoice.invoice_number == inv.invoice_number, func.lower(Invoice.vendor_name) == inv.vendor_name.lower(), Invoice.id != inv.id, Invoice.validation_status != "blocked").order_by(Invoice.created_at)
        )
    return None


def _invoice_payload(inv: Invoice) -> dict[str, Any]:
    return {"invoice_number": inv.invoice_number, "vendor": inv.vendor_name, "currency": inv.currency, "subtotal": inv.subtotal, "tax": inv.tax, "total": inv.total, "issues": inv.issues, "explanation": inv.explanation}


def _review(db: Session, inv: Invoice, title: str) -> None:
    request_approval(db, M, "invoice_exception", "invoice", inv.id, title, FM, ["approve_anyway", "reject"], _invoice_payload(inv))


@on_decision("invoice")
@on_decision("invoice_exception")
def _invoice_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    inv = db.get(Invoice, approval.entity_id)
    inv.approval_status = "approved" if approval.decision in ("approve", "approve_anyway") else "rejected"
    inv.approver_id, inv.approved_at = who.id, now()
    return {"approval_status": inv.approval_status}


# ------------------------------------------------------------------ timesheets and expenses


def submit_timesheet(db: Session, employee_id: str, period: str, entries: list[dict[str, Any]]) -> Timesheet:
    if db.get(Employee, employee_id) is None:
        raise HTTPException(404, "no such employee")
    if db.scalar(select(Timesheet).where(Timesheet.employee_id == employee_id, Timesheet.period == period)):
        raise HTTPException(409, "a timesheet for this employee and period was already submitted")
    regular, overtime, issues = engines.check_timesheet(entries, period)
    sheet = Timesheet(employee_id=employee_id, period=period, entries=entries, regular_hours=regular, overtime_hours=overtime, issues=issues)
    db.add(sheet)
    db.flush()
    audit(db, employee_id, "timesheet.submitted", "timesheet", sheet.id, regular=str(regular), overtime=str(overtime), issues=issues)
    actions = ["approve", "approve_without_overtime", "reject"] if overtime > 0 else ["approve", "reject"]
    request_approval(db, M, "timesheet", "timesheet", sheet.id, f"Timesheet {period}: {db.get(Employee, employee_id).name} ({regular}h + {overtime}h overtime)", FM, actions, {"issues": issues, "regular_hours": regular, "overtime_hours": overtime})
    db.commit()
    return sheet


@on_decision("timesheet")
def _timesheet_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    sheet = db.get(Timesheet, approval.entity_id)
    sheet.status = "rejected" if approval.decision == "reject" else "approved"
    sheet.overtime_approved = approval.decision == "approve"
    sheet.approver_id = who.id
    return {"status": sheet.status, "overtime_approved": sheet.overtime_approved}


def submit_expense(db: Session, employee_id: str, period: str, description: str, amount: Decimal, currency: str, receipt: str | None) -> Expense:
    if db.get(Employee, employee_id) is None:
        raise HTTPException(404, "no such employee")
    exp = Expense(employee_id=employee_id, period=period, description=description, amount=money(amount), currency=currency.upper(), receipt_document_id=receipt)
    db.add(exp)
    db.flush()
    audit(db, employee_id, "expense.submitted", "expense", exp.id, amount=str(exp.amount), receipt=receipt)
    request_approval(db, M, "expense", "expense", exp.id, f"Expense: {description} ({exp.currency} {exp.amount})" + ("" if receipt else " - no receipt"), FM, ["approve", "reject"], {"amount": exp.amount, "has_receipt": bool(receipt)})
    db.commit()
    return exp


@on_decision("expense")
def _expense_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    exp = db.get(Expense, approval.entity_id)
    exp.status = "approved" if approval.decision == "approve" else "rejected"
    return {"status": exp.status}


# ------------------------------------------------------------------ contracts


def contract_on(db: Session, employee_id: str, day: date) -> Contract | None:
    """The contract version in force on a day: the latest one that started on or before it."""
    return db.scalar(select(Contract).where(Contract.employee_id == employee_id, Contract.effective_from <= day).order_by(Contract.effective_from.desc(), Contract.version.desc()))


def add_contract(db: Session, employee_id: str, data: dict[str, Any], who: Principal) -> Contract:
    if db.get(Employee, employee_id) is None:
        raise HTTPException(404, "no such employee")
    latest = db.scalar(select(func.max(Contract.version)).where(Contract.employee_id == employee_id)) or 0
    row = Contract(employee_id=employee_id, version=latest + 1, **data)
    db.add(row)
    db.flush()
    audit(db, who.id, "contract.added", "employee", employee_id, version=row.version, effective_from=str(row.effective_from))
    db.commit()
    return row


# ------------------------------------------------------------------ commissions


def sync_deals(db: Session) -> dict[str, int]:
    """Read closed deals from the CRM. A deal the CRM now shows cancelled or refunded is marked so here."""
    try:
        found = integrations.crm().closed_deals()
    except CrmError as e:
        raise HTTPException(503, f"the CRM is unavailable: {e}") from e
    new = changed = 0
    for d in found:
        row = db.scalar(select(Deal).where(Deal.crm_id == d["crm_id"]))
        if row is None:
            db.add(Deal(crm_id=d["crm_id"], name=d["name"], owner_id=d["owner_id"], amount=money(d["amount"]), currency=d.get("currency", "USD"), status=d.get("status", "closed_won"), approved=bool(d.get("approved", False)), closed_on=engines.to_date(d["closed_on"]) or date.today()))
            new += 1
        elif row.status != d.get("status", row.status):
            row.status = d["status"]
            changed += 1
    db.commit()
    return {"new": new, "changed": changed}


def calculate_commissions(db: Session, period: str, who: Principal) -> dict[str, Any]:
    """Commission for each sales employee from that period's approved closed-won deals, by their contract's rule
    version; and an adjustment for each deal cancelled or refunded after its commission was approved."""
    end = engines.period_end(period)
    start = end.replace(day=1)
    made: list[str] = []
    with execution(db, "finance.commissions", M, input={"period": period}) as run:
        for emp in db.scalars(select(Employee).where(Employee.crm_owner_id.is_not(None))):
            contract = contract_on(db, emp.id, end)
            if contract is None or not contract.commission_rule_version:
                continue
            rule = db.get(CommissionRule, contract.commission_rule_version)
            deals = list(db.scalars(select(Deal).where(Deal.owner_id == emp.crm_owner_id, Deal.status == "closed_won", Deal.approved.is_(True), Deal.closed_on >= start, Deal.closed_on <= end)))
            total = money(sum((d.amount for d in deals), ZERO))
            row = db.scalar(select(Commission).where(Commission.employee_id == emp.id, Commission.period == period, Commission.kind == "earned"))
            if row is not None and row.status == "approved":
                pass  # an approved commission is never recalculated: changes arrive as adjustments
            elif deals:
                amount = engines.commission(total, rule.tiers)
                inputs = {"deals": [{"crm_id": d.crm_id, "amount": str(d.amount)} for d in deals], "tiers": rule.tiers, "contract_version": contract.version}
                if row is None:
                    row = Commission(employee_id=emp.id, period=period, rule_version=rule.version, deals_total=total, amount=amount, inputs=inputs)
                    db.add(row)
                    db.flush()
                else:
                    row.rule_version, row.deals_total, row.amount, row.inputs, row.status = rule.version, total, amount, inputs, "pending"
                made.append(row.id)
                audit(db, "engine:commission", "commission.calculated", "commission", row.id, period=period, rule_version=rule.version, deals_total=str(total), amount=str(amount), inputs=inputs)
                request_approval(db, M, "commission", "commission", row.id, f"Commission {period}: {emp.name} {amount}", FM, ["approve", "reject"], {"deals_total": total, "amount": amount, "rule_version": rule.version, "deals": inputs["deals"]})
            # Deals that were paid on in an approved commission and have since been cancelled or refunded.
            for gone in db.scalars(select(Deal).where(Deal.owner_id == emp.crm_owner_id, Deal.status.in_(("cancelled", "refunded")), Deal.approved.is_(True))):
                paid = db.scalar(select(Commission).where(Commission.employee_id == emp.id, Commission.period == f"{gone.closed_on:%Y-%m}", Commission.kind == "earned", Commission.status == "approved"))
                if paid is None or not any(d["crm_id"] == gone.crm_id for d in paid.inputs.get("deals", [])):
                    continue
                if db.scalar(select(Commission).where(Commission.employee_id == emp.id, Commission.kind == "adjustment", Commission.deal_id == gone.id)):
                    continue
                tiers = db.get(CommissionRule, paid.rule_version).tiers
                back = money(paid.amount - engines.commission(paid.deals_total - gone.amount, tiers))
                adj = Commission(employee_id=emp.id, period=period, kind="adjustment", deal_id=gone.id, rule_version=paid.rule_version, deals_total=-gone.amount, amount=-back, inputs={"deal": gone.crm_id, "reason": gone.status, "original_commission": paid.id})
                db.add(adj)
                db.flush()
                made.append(adj.id)
                audit(db, "engine:commission", "commission.adjustment", "commission", adj.id, deal=gone.crm_id, reason=gone.status, amount=str(adj.amount))
                request_approval(db, M, "commission", "commission", adj.id, f"Commission adjustment: {emp.name} {adj.amount} ({gone.name} {gone.status})", FM, ["approve", "reject"], {"amount": adj.amount, "deal": gone.name, "reason": gone.status})
        run.event("commissions_calculated", records=len(made))
        run.row.result = {"period": period, "commissions": made}
        return run.row.result


@on_decision("commission")
def _commission_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    row = db.get(Commission, approval.entity_id)
    row.status = "approved" if approval.decision == "approve" else "rejected"
    row.approver_id = who.id
    return {"status": row.status}


# ------------------------------------------------------------------ payroll


def run_payroll(db: Session, period: str, who: Principal) -> PayrollRun:
    """One payroll run per period. Running it again never makes a second: an open run is recalculated, a run
    waiting for approval or approved is returned as it is."""
    run_row = db.scalar(select(PayrollRun).where(PayrollRun.period == period))
    if run_row is not None and run_row.status in ("pending_approval", "approved"):
        return run_row
    end = engines.period_end(period)
    with execution(db, "finance.payroll", M, input={"period": period}) as run:
        if run_row is None:
            run_row = PayrollRun(period=period)
            db.add(run_row)
            db.flush()
        else:
            for old in db.scalars(select(PayrollItem).where(PayrollItem.run_id == run_row.id)):
                db.delete(old)
            db.flush()
        run.entity("payroll_run", run_row.id)
        total = ZERO
        for emp in db.scalars(select(Employee).where(Employee.status == "active").order_by(Employee.name)):
            contract = contract_on(db, emp.id, end)
            if contract is None:
                continue
            earned = db.scalar(select(func.coalesce(func.sum(Commission.amount), 0)).where(Commission.employee_id == emp.id, Commission.period == period, Commission.status == "approved"))
            spent = db.scalar(select(func.coalesce(func.sum(Expense.amount), 0)).where(Expense.employee_id == emp.id, Expense.period == period, Expense.status == "approved"))
            sheet = db.scalar(select(Timesheet).where(Timesheet.employee_id == emp.id, Timesheet.period == period))
            item = engines.payroll_item(
                contract.base_salary, contract.overtime_rate, contract.deductions, money(earned or 0),
                {"status": sheet.status, "overtime_hours": sheet.overtime_hours, "overtime_approved": sheet.overtime_approved} if sheet else None,
                money(spent or 0),
            )
            inputs = {**item.pop("inputs"), "contract_id": contract.id, "contract_version": contract.version, "timesheet_id": sheet.id if sheet else None, "commission_rule_version": contract.commission_rule_version, "period": period}
            row = PayrollItem(run_id=run_row.id, employee_id=emp.id, contract_version=contract.version, currency=contract.currency, inputs=inputs, **item)
            db.add(row)
            db.flush()
            audit(db, "engine:payroll", "payroll.calculated", "payroll_item", row.id, employee=emp.id, net_payable=str(row.net_payable), status=row.status, inputs=inputs)
            if row.status == "calculated":
                total += row.net_payable
        run_row.total, run_row.status = total, "pending_approval"
        request_approval(db, M, "payroll", "payroll_run", run_row.id, f"Payroll {period}: total {total}", FM, ["approve", "reject"], {"period": period, "total": total})
        audit(db, who.id, "payroll.run", "payroll_run", run_row.id, period=period, total=str(total))
        run.event("payroll_calculated", total=str(total))
        run.waiting()
    return run_row


@on_decision("payroll")
def _payroll_decided(db: Session, approval: ApprovalRequest, who: Principal) -> dict[str, Any]:
    run_row = db.get(PayrollRun, approval.entity_id)
    run_row.status = "approved" if approval.decision == "approve" else "rejected"
    run_row.approver_id, run_row.approved_at = who.id, now()
    return {"status": run_row.status}


# ------------------------------------------------------------------ reports and exports


def _names(db: Session) -> dict[str, str]:
    return {e.id: e.name for e in db.scalars(select(Employee))}


def report(db: Session, kind: str, period: str | None, approved_only: bool = False) -> list[dict[str, Any]]:
    names = _names(db)
    if kind == "payroll":
        run_row = db.scalar(select(PayrollRun).where(PayrollRun.period == period))
        if run_row is None or (approved_only and run_row.status != "approved"):
            return []
        return [
            {"period": period, "employee": names.get(i.employee_id, i.employee_id), "currency": i.currency, "base_salary": i.base_salary, "commission": i.commission, "overtime": i.overtime, "reimbursements": i.reimbursements, "deductions": i.deductions, "net_payable": i.net_payable, "status": i.status, "contract_version": i.contract_version, "run_status": run_row.status}
            for i in db.scalars(select(PayrollItem).where(PayrollItem.run_id == run_row.id))
            if not approved_only or i.status == "calculated"
        ]
    if kind in ("invoices", "pending_payments", "anomalies"):
        q = select(Invoice).order_by(Invoice.created_at)
        if kind == "pending_payments" or approved_only:
            q = q.where(Invoice.approval_status == "approved")
        if kind == "anomalies":
            q = q.where(Invoice.validation_status.in_(("exception", "blocked")))
        if period and kind != "pending_payments":
            end = engines.period_end(period)
            q = q.where(Invoice.invoice_date >= end.replace(day=1), Invoice.invoice_date <= end)
        return [
            {"invoice_number": i.invoice_number, "vendor": i.vendor_name, "invoice_date": i.invoice_date, "due_date": i.due_date, "currency": i.currency, "subtotal": i.subtotal, "tax": i.tax, "total": i.total, "validation": i.validation_status, "approval": i.approval_status, "issues": "; ".join(x["rule"] for x in i.issues), "approver": i.approver_id}
            for i in db.scalars(q)
        ]
    if kind == "commissions":
        q = select(Commission).order_by(Commission.period)
        if period:
            q = q.where(Commission.period == period)
        if approved_only:
            q = q.where(Commission.status == "approved")
        return [{"period": c.period, "employee": names.get(c.employee_id, c.employee_id), "kind": c.kind, "rule_version": c.rule_version, "deals_total": c.deals_total, "amount": c.amount, "status": c.status} for c in db.scalars(q)]
    if kind == "expenses":
        q = select(Expense).order_by(Expense.created_at)
        if period:
            q = q.where(Expense.period == period)
        if approved_only:
            q = q.where(Expense.status == "approved")
        return [{"period": e.period, "employee": names.get(e.employee_id, e.employee_id), "description": e.description, "currency": e.currency, "amount": e.amount, "has_receipt": bool(e.receipt_document_id), "status": e.status} for e in db.scalars(q)]
    raise HTTPException(404, "report must be payroll, invoices, commissions, pending_payments, expenses or anomalies")


def to_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return out.getvalue()


def export(db: Session, kind: str, period: str | None, target: str, who: Principal) -> dict[str, Any]:
    """An export holds approved records only. An unapproved payroll run cannot be exported at all."""
    if kind == "payroll":
        run_row = db.scalar(select(PayrollRun).where(PayrollRun.period == period))
        if run_row is None:
            raise HTTPException(404, "no payroll run for this period")
        if run_row.status != "approved":
            raise HTTPException(409, "this payroll run is not approved: nothing can be exported")
        run_row.exported_at = now()
    rows = report(db, kind, period, approved_only=True)
    audit(db, who.id, f"export.{target}", kind, period or "all", rows=len(rows))
    db.commit()
    if target == "sheets":
        table = [list(rows[0])] + [list(r.values()) for r in rows] if rows else [["no approved records"]]
        return {"rows": len(rows), "url": integrations.google().write_sheet(f"OpsPilot {kind} {period or ''}".strip(), table)}
    return {"rows": len(rows), "csv": to_csv(rows)}


# ------------------------------------------------------------------ reminders and the audit trail


def reminders(db: Session, today: date | None = None) -> int:
    """Notifications for what is waiting. Each is raised once while it stays unread."""
    today = today or date.today()
    period = f"{today:%Y-%m}"
    wanted: list[tuple[str, str]] = []
    waiting = db.scalar(select(func.count()).select_from(ApprovalRequest).where(ApprovalRequest.module == M, ApprovalRequest.status == "pending", ApprovalRequest.kind.in_(("invoice", "invoice_exception")))) or 0
    if waiting:
        wanted.append((f"{waiting} invoices are waiting for approval", ""))
    have = set(db.scalars(select(Timesheet.employee_id).where(Timesheet.period == period)))
    for emp in db.scalars(select(Employee).where(Employee.status == "active")):
        if emp.id not in have and today.day >= 25:
            wanted.append((f"Missing timesheet for {period}: {emp.name}", ""))
    for exp in db.scalars(select(Expense).where(Expense.receipt_document_id.is_(None), Expense.status == "submitted")):
        wanted.append((f"Expense without a receipt: {exp.description}", f"{exp.currency} {exp.amount}"))
    for inv in db.scalars(select(Invoice).where(Invoice.approval_status == "approved", Invoice.due_date.is_not(None), Invoice.due_date <= today + timedelta(days=3))):
        wanted.append((f"Payment due {inv.due_date}: {inv.vendor_name} {inv.invoice_number}", f"{inv.currency} {inv.total}"))
    raised = 0
    for title, body in wanted:
        if not db.scalar(select(Notification).where(Notification.title == title, Notification.read.is_(False))):
            notify(db, FM, M, title, body, "/finance")
            raised += 1
    db.commit()
    return raised


def trail(db: Session, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(select(AuditLog).where(AuditLog.entity_type == entity_type, AuditLog.entity_id == entity_id).order_by(AuditLog.id))
    return [{"at": r.at, "actor": r.actor, "action": r.action, "detail": r.detail} for r in rows]
