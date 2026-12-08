from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Header, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import jsonable, row
from app.db import get_db
from app.models import Commission, CommissionRule, Contract, Deal, Employee, Expense, Invoice, PayrollItem, PayrollRun, Timesheet, Vendor
from app.modules.finance import service
from app.security import Principal, allow

router = APIRouter(prefix="/api/finance", tags=["finance"])
# Salaries and contracts are for finance and HR only. Admin passes every check.
finance = allow("finance_manager")
finance_hr = allow("finance_manager", "hr_manager")
machines = allow("finance_manager", "service")


class TimesheetIn(BaseModel):
    employee_id: str
    period: str
    entries: list[dict[str, Any]]


class ExpenseIn(BaseModel):
    employee_id: str
    period: str
    description: str
    amount: Decimal
    currency: str = "USD"
    receipt_document_id: str | None = None


class ContractIn(BaseModel):
    effective_from: date
    base_salary: Decimal
    currency: str = "USD"
    payment_cycle: str = "monthly"
    overtime_rate: Decimal = Decimal("0")
    commission_rule_version: str | None = None
    deductions: Decimal = Decimal("0")


class EmployeeIn(BaseModel):
    name: str
    email: str
    title: str = ""
    employment_type: str = "full_time"
    crm_owner_id: str | None = None


class VendorIn(BaseModel):
    name: str
    approved: bool = True
    currency: str = "USD"
    contract_amount: Decimal | None = None
    email: str | None = None


class Period(BaseModel):
    period: str



# ---------------------------------------------------------------- invoices


@router.post("/invoices")
async def upload_invoice(file: UploadFile = File(...), idempotency_key: str | None = Header(None), db: Session = Depends(get_db), _: Principal = Depends(machines)):
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "file too large (15 MB at most)")
    return service.receive_invoice(db, file.filename or "invoice", data, "upload", idempotency_key)


@router.get("/invoices")
def invoices(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(i, "extracted") for i in db.scalars(select(Invoice).order_by(Invoice.created_at.desc()).limit(200))]


@router.get("/invoices/{invoice_id}")
def invoice(invoice_id: str, db: Session = Depends(get_db), _: Principal = Depends(finance)):
    inv = db.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "no such invoice")
    return {**row(inv), "audit_trail": service.trail(db, "invoice", inv.id)}


@router.post("/vendors")
def add_vendor(body: VendorIn, db: Session = Depends(get_db), _: Principal = Depends(finance)):
    vendor = Vendor(**body.model_dump())
    db.add(vendor)
    db.commit()
    return row(vendor)


@router.get("/vendors")
def vendors(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(v) for v in db.scalars(select(Vendor).order_by(Vendor.name))]


# ---------------------------------------------------------------- employees and contracts


@router.post("/employees")
def add_employee(body: EmployeeIn, db: Session = Depends(get_db), who: Principal = Depends(finance_hr)):
    emp = Employee(**body.model_dump())
    db.add(emp)
    db.flush()
    service.audit(db, who.id, "employee.created", "employee", emp.id)
    db.commit()
    return row(emp)


@router.get("/employees")
def employees(db: Session = Depends(get_db), _: Principal = Depends(finance_hr)):
    out = []
    for emp in db.scalars(select(Employee).order_by(Employee.name)):
        contracts = [row(c) for c in db.scalars(select(Contract).where(Contract.employee_id == emp.id).order_by(Contract.version))]
        out.append({**row(emp), "contracts": contracts})
    return out


@router.post("/employees/{employee_id}/contracts")
def add_contract(employee_id: str, body: ContractIn, db: Session = Depends(get_db), who: Principal = Depends(finance_hr)):
    return row(service.add_contract(db, employee_id, body.model_dump(), who))


# ---------------------------------------------------------------- timesheets and expenses


@router.post("/timesheets")
def submit_timesheet(body: TimesheetIn, db: Session = Depends(get_db), _: Principal = Depends(allow("finance_manager", "hr_manager", "service"))):
    return row(service.submit_timesheet(db, body.employee_id, body.period, body.entries))


@router.get("/timesheets")
def timesheets(period: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(finance_hr)):
    q = select(Timesheet).order_by(Timesheet.created_at.desc())
    return [row(t, "entries") for t in db.scalars(q.where(Timesheet.period == period) if period else q)]


@router.post("/expenses")
def submit_expense(body: ExpenseIn, db: Session = Depends(get_db), _: Principal = Depends(allow("finance_manager", "hr_manager", "service"))):
    return row(service.submit_expense(db, body.employee_id, body.period, body.description, body.amount, body.currency, body.receipt_document_id))


@router.get("/expenses")
def expenses(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(e) for e in db.scalars(select(Expense).order_by(Expense.created_at.desc()))]


# ---------------------------------------------------------------- commissions and payroll


@router.post("/deals/sync")
def sync_deals(db: Session = Depends(get_db), _: Principal = Depends(machines)):
    return service.sync_deals(db)


@router.get("/deals")
def deals(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(d) for d in db.scalars(select(Deal).order_by(Deal.closed_on.desc()))]


@router.post("/deals/{deal_id}/approve")
def approve_deal(deal_id: str, db: Session = Depends(get_db), who: Principal = Depends(finance)):
    deal = db.get(Deal, deal_id)
    if deal is None:
        raise HTTPException(404, "no such deal")
    deal.approved = True
    service.audit(db, who.id, "deal.approved", "deal", deal.id, amount=str(deal.amount))
    db.commit()
    return row(deal)


@router.get("/commission-rules")
def rules(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(r) for r in db.scalars(select(CommissionRule))]


@router.post("/commissions/calculate")
def commissions_calculate(body: Period, db: Session = Depends(get_db), who: Principal = Depends(machines)):
    return service.calculate_commissions(db, body.period, who)


@router.get("/commissions")
def commissions(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return [row(c) for c in db.scalars(select(Commission).order_by(Commission.created_at.desc()))]


@router.post("/payroll/runs")
def payroll_run(body: Period, db: Session = Depends(get_db), who: Principal = Depends(machines)):
    return row(service.run_payroll(db, body.period, who))


@router.get("/payroll/runs")
def payroll_runs(db: Session = Depends(get_db), _: Principal = Depends(finance)):
    out = []
    for run in db.scalars(select(PayrollRun).order_by(PayrollRun.period.desc())):
        out.append({**row(run), "items": [row(i) for i in db.scalars(select(PayrollItem).where(PayrollItem.run_id == run.id))]})
    return out


@router.get("/payroll/items/{item_id}/audit")
def item_audit(item_id: str, db: Session = Depends(get_db), _: Principal = Depends(finance)):
    item = db.get(PayrollItem, item_id)
    if item is None:
        raise HTTPException(404, "no such payroll item")
    return {**row(item), "audit_trail": service.trail(db, "payroll_item", item.id), "run_trail": service.trail(db, "payroll_run", item.run_id)}


# ---------------------------------------------------------------- reports, exports, reminders


@router.get("/reports/{kind}")
def report(kind: str, period: str | None = None, db: Session = Depends(get_db), _: Principal = Depends(finance)):
    return jsonable(service.report(db, kind, period))


@router.get("/exports/{kind}.csv")
def export_csv(kind: str, period: str | None = None, db: Session = Depends(get_db), who: Principal = Depends(finance)):
    out = service.export(db, kind, period, "csv", who)
    return Response(out["csv"], media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{kind}-{period or "all"}.csv"'})


@router.post("/exports/{kind}/sheets")
def export_sheets(kind: str, period: str | None = None, db: Session = Depends(get_db), who: Principal = Depends(finance)):
    return service.export(db, kind, period, "sheets", who)


@router.post("/reminders/run")
def run_reminders(db: Session = Depends(get_db), _: Principal = Depends(machines)):
    return {"raised": service.reminders(db)}
