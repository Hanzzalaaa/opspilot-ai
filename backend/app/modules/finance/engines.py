"""The finance engines. Plain Python and Decimal: no model, no float, no clock. The same inputs always give the
same amounts, and every result carries the inputs and rule version it came from.

These are illustrative rules for the MVP. Tax, statutory deductions and country-specific payroll are not modelled.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def to_money(value: Any) -> Decimal | None:
    """An extracted amount as money, or None when it is missing or not a number. "1,100.00" and "$1100" are read."""
    if value is None or value == "":
        return None
    try:
        return money(str(value).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        return None


def to_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def period_end(period: str) -> date:
    """The last day of a YYYY-MM period."""
    year, month = int(period[:4]), int(period[5:7])
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


# ------------------------------------------------------------------ invoice validation


@dataclass
class VendorFacts:
    approved: bool
    currency: str
    contract_amount: Decimal | None


def issue(rule: str, severity: str, message: str, expected: Any = None, found: Any = None) -> dict[str, Any]:
    """severity "block": processing stops. "exception": a person reviews it."""
    return {"rule": rule, "severity": severity, "message": message, "expected": None if expected is None else str(expected), "found": None if found is None else str(found)}


def validate_invoice(
    inv: dict[str, Any], duplicate_of: str | None, vendor: VendorFacts | None, currencies: set[str], tolerance: Decimal = Decimal("0.10")
) -> list[dict[str, Any]]:
    """inv: invoice_number, vendor_name, invoice_date, currency, subtotal, tax, total (Decimal or None), line_items."""
    out: list[dict[str, Any]] = []
    if duplicate_of:
        out.append(issue("duplicate_invoice", "block", f"This invoice was already received as {duplicate_of}", found=inv.get("invoice_number")))
    missing = [f for f in ("invoice_number", "vendor_name", "invoice_date", "currency", "total") if inv.get(f) in (None, "")]
    if missing:
        out.append(issue("missing_fields", "exception", "Required fields are missing: " + ", ".join(missing), found=", ".join(missing)))
    subtotal, tax, total = inv.get("subtotal"), inv.get("tax"), inv.get("total")
    if subtotal is not None and total is not None:
        want = money(subtotal + (tax or ZERO))
        if want != total:
            out.append(issue("amount_mismatch", "exception", "Subtotal plus tax does not equal the total", expected=want, found=total))
    lines = [to_money(li.get("amount")) for li in inv.get("line_items") or []]
    if lines and all(a is not None for a in lines) and subtotal is not None and money(sum(lines, ZERO)) != subtotal:
        out.append(issue("line_items_mismatch", "exception", "Line items do not add up to the subtotal", expected=subtotal, found=money(sum(lines, ZERO))))
    currency = (inv.get("currency") or "").upper()
    if currency and currency not in currencies:
        out.append(issue("unsupported_currency", "block", f"{currency} is not a supported currency", expected=", ".join(sorted(currencies)), found=currency))
    if inv.get("vendor_name"):
        if vendor is None:
            out.append(issue("unknown_vendor", "exception", "The vendor is not in the approved vendor list", found=inv["vendor_name"]))
        else:
            if not vendor.approved:
                out.append(issue("vendor_not_approved", "exception", "The vendor is on record but not approved", found=inv["vendor_name"]))
            if currency and currency in currencies and currency != vendor.currency:
                out.append(issue("currency_mismatch", "exception", "The invoice currency differs from the vendor's contract currency", expected=vendor.currency, found=currency))
            if vendor.contract_amount is not None and total is not None and vendor.contract_amount > 0:
                if abs(total - vendor.contract_amount) / vendor.contract_amount > tolerance:
                    out.append(issue("contract_mismatch", "exception", "The total differs from the agreed contract amount by more than 10%", expected=vendor.contract_amount, found=total))
    return out


# ------------------------------------------------------------------ timesheets


def check_timesheet(entries: list[dict[str, Any]], period: str) -> tuple[Decimal, Decimal, list[str]]:
    """(regular hours, overtime hours, issues) for one month's entries [{"date", "hours", "overtime_hours"}]."""
    issues: list[str] = []
    seen: set[str] = set()
    regular = overtime = Decimal("0")
    for e in entries:
        day = to_date(e.get("date"))
        if day is None or f"{day:%Y-%m}" != period:
            issues.append(f"entry outside {period}: {e.get('date')}")
            continue
        if day.isoformat() in seen:
            issues.append(f"duplicate entry for {day}")
            continue
        seen.add(day.isoformat())
        try:
            hours, extra = Decimal(str(e.get("hours", 0))), Decimal(str(e.get("overtime_hours", 0) or 0))
        except InvalidOperation:
            issues.append(f"hours are not a number on {day}")
            continue
        if hours < 0 or extra < 0 or hours + extra > 24:
            issues.append(f"impossible hours on {day}: {hours}+{extra}")
            continue
        regular, overtime = regular + hours, overtime + extra
    end = period_end(period)
    weekdays = [date(end.year, end.month, d) for d in range(1, end.day + 1) if date(end.year, end.month, d).weekday() < 5]
    absent = [d.isoformat() for d in weekdays if d.isoformat() not in seen]
    if absent:
        issues.append(f"{len(absent)} working days have no entry (first: {absent[0]})")
    return money(regular), money(overtime), issues


# ------------------------------------------------------------------ commission


def commission(deals_total: Decimal, tiers: list[dict[str, Any]]) -> Decimal:
    """Marginal tiers on the period's total: [{"up_to": "10000", "rate": "0.05"}, {"up_to": None, "rate": "0.08"}]."""
    earned, floor = Decimal("0"), Decimal("0")
    for tier in tiers:
        cap = Decimal(str(tier["up_to"])) if tier.get("up_to") is not None else None
        top = deals_total if cap is None else min(deals_total, cap)
        if top > floor:
            earned += (top - floor) * Decimal(str(tier["rate"]))
        if cap is None or deals_total <= cap:
            break
        floor = cap
    return money(earned)


# ------------------------------------------------------------------ payroll


def net_pay(base: Decimal, commission_: Decimal, overtime: Decimal, reimbursements: Decimal, deductions: Decimal) -> Decimal:
    return money(base + commission_ + overtime + reimbursements - deductions)


def payroll_item(
    base_salary: Decimal,
    overtime_rate: Decimal,
    deductions: Decimal,
    approved_commission: Decimal,
    timesheet: dict[str, Any] | None,
    approved_reimbursements: Decimal,
) -> dict[str, Any]:
    """One employee's pay for one period. timesheet: {"status", "overtime_hours", "overtime_approved"} or None.
    Unapproved overtime is never paid. No timesheet: the record waits. A negative amount goes to a person."""
    notes: list[str] = []
    status = "calculated"
    hours = Decimal("0")
    if timesheet is None:
        status = "pending"
        notes.append("No timesheet for this period: the record waits for one")
    elif timesheet["status"] != "approved":
        status = "pending"
        notes.append("The timesheet is not approved yet")
    elif timesheet["overtime_approved"]:
        hours = Decimal(str(timesheet["overtime_hours"]))
    elif Decimal(str(timesheet["overtime_hours"])) > 0:
        notes.append(f"{timesheet['overtime_hours']} overtime hours are not approved and are not paid")
    overtime = money(hours * overtime_rate)
    net = net_pay(base_salary, approved_commission, overtime, approved_reimbursements, deductions)
    if net < 0:
        status = "manual_review"
        notes.append("Net payable is negative")
    return {
        "base_salary": money(base_salary), "commission": money(approved_commission), "overtime": overtime,
        "reimbursements": money(approved_reimbursements), "deductions": money(deductions), "net_payable": net,
        "status": status, "notes": notes,
        "inputs": {"overtime_hours_paid": str(hours), "overtime_rate": str(overtime_rate), "timesheet_status": timesheet["status"] if timesheet else None},
    }
