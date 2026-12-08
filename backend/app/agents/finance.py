"""Finance agents: read an invoice into fields, and explain a discrepancy in plain words.

The model extracts and explains. It never calculates and never changes a financial value: amounts are checked and
computed by modules.finance.engines.
"""

import re
from typing import Any

from pydantic import BaseModel

from app import integrations
from app.integrations.llm_api import UNTRUSTED_RULE, fake_answer, untrusted


class LineItem(BaseModel):
    description: str
    quantity: str | None
    unit_price: str | None
    amount: str | None


class InvoiceExtract(BaseModel):
    """Amounts are strings exactly as printed (e.g. "1100.00"), so no digit is lost to a float."""

    invoice_number: str | None
    vendor_name: str | None
    invoice_date: str | None  # YYYY-MM-DD
    due_date: str | None
    currency: str | None  # ISO code
    subtotal: str | None
    tax: str | None
    total: str | None
    line_items: list[LineItem]


class Explanation(BaseModel):
    explanation: str
    suggested_checks: list[str]


EXTRACT_SYSTEM = (
    "You read an invoice into fields. " + UNTRUSTED_RULE + " Copy amounts exactly as printed, as strings without "
    "currency symbols. Dates as YYYY-MM-DD. Do not add up, correct or infer any amount."
)
EXPLAIN_SYSTEM = (
    "You explain to a finance manager, in two or three plain sentences, what the validation engine found wrong with "
    "a financial record, and suggest what to check. Use only the issues and values given. Do not propose corrected "
    "amounts and do not decide whether to approve."
)


def extract_invoice(text: str) -> InvoiceExtract:
    return integrations.llm().structured(
        InvoiceExtract, EXTRACT_SYSTEM, "Invoice:\n" + untrusted(text), purpose="invoice_extraction", module="finance",
        context={"text": text},
    )


def explain(record: str, issues: list[dict[str, Any]]) -> Explanation:
    lines = "\n".join(f"- {i['rule']}: {i['message']} (expected {i['expected']}, found {i['found']})" for i in issues)
    return integrations.llm().structured(
        Explanation, EXPLAIN_SYSTEM, f"Record: {record}\nIssues found by the validation engine:\n{lines}",
        purpose="discrepancy_explanation", module="finance", context={"record": record, "issues": issues},
    )


# ------------------------------------------------------------------ fake answers (no network)


def _field(text: str, *labels: str) -> str | None:
    for label in labels:
        m = re.search(rf"^\s*{label}\s*[:#]\s*(.+?)\s*$", text, re.I | re.M)
        if m:
            return m.group(1).strip()
    return None


def _amount(value: str | None) -> str | None:
    m = re.search(r"-?[\d,]+(?:\.\d+)?", value or "")
    return m.group(0).replace(",", "") if m else None


@fake_answer(InvoiceExtract)
def _fake_invoice(ctx: dict[str, Any]) -> dict[str, Any]:
    text = ctx.get("text", "")
    items = [
        {"description": m.group(1).strip(), "quantity": m.group(2), "unit_price": m.group(3), "amount": m.group(4)}
        for m in re.finditer(r"^\s*(.+?)\s+(\d+(?:\.\d+)?)\s*x\s*([\d.,]+)\s*=\s*([\d.,]+)\s*$", text, re.M)
    ]
    total = _field(text, "Total due", "Total", "Amount due")
    currency = _field(text, "Currency") or (re.search(r"\b(USD|EUR|GBP|PKR|AED|JPY|INR|XBT)\b", total or text) or [None])[0]
    return {
        "invoice_number": _field(text, "Invoice Number", "Invoice No", "Invoice"),
        "vendor_name": _field(text, "Vendor", "From", "Supplier"),
        "invoice_date": _field(text, "Invoice Date", "Date"),
        "due_date": _field(text, "Due Date", "Due"),
        "currency": currency,
        "subtotal": _amount(_field(text, "Subtotal")),
        "tax": _amount(_field(text, "Tax", "VAT", "GST")),
        "total": _amount(total),
        "line_items": [{**i, "amount": _amount(i["amount"]), "unit_price": _amount(i["unit_price"])} for i in items],
    }


@fake_answer(Explanation)
def _fake_explain(ctx: dict[str, Any]) -> dict[str, Any]:
    issues = ctx.get("issues", [])
    parts = [f"{i['message']} (expected {i['expected']}, found {i['found']})" if i.get("expected") else i["message"] for i in issues]
    return {
        "explanation": f"{ctx.get('record', 'This record')} needs review: " + "; ".join(parts) + ".",
        "suggested_checks": [f"Check {i['rule'].replace('_', ' ')} against the original document" for i in issues],
    }
