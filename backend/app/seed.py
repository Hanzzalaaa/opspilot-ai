"""Demo data for an empty database: one user per role, a job, product knowledge, vendors, employees with contracts,
a commission rule and closed deals.   python -m app.seed

Every demo user signs in with SEED_PASSWORD (see .env.example). Safe to run twice: it does nothing the second time.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import integrations, synthetic
from app.config import get_settings
from app.db import Base, engine, session
from app.models import CommissionRule, Contract, Deal, Employee, Role, User, Vendor, Workflow
from app.security import ROLES, Principal, hash_password

WORKFLOWS = [
    ("recruitment.intake", "Candidate intake", "recruitment"),
    ("recruitment.process", "Résumé processing and review", "recruitment"),
    ("recruitment.schedule", "Interview scheduling", "recruitment"),
    ("recruitment.onboarding", "Employee onboarding", "recruitment"),
    ("sales.ingest", "Lead ingestion", "sales"),
    ("sales.process", "Research, plan, policy, act", "sales"),
    ("sales.outreach", "Sales outreach (autonomy level)", "sales"),
    ("sales.voice_call", "Voice call", "sales"),
    ("finance.invoice", "Invoice extraction and validation", "finance"),
    ("finance.commissions", "Commission reconciliation", "finance"),
    ("finance.payroll", "Payroll run", "finance"),
]


def seed(db: Session, period: str = "2026-11") -> bool:
    if db.scalar(select(User)) is not None:
        return False
    s = get_settings()
    for name, description in ROLES.items():
        db.add(Role(name=name, description=description))
    db.flush()
    for role in ROLES:
        db.add(User(email=f"{role}@opspilot.example", name=role.replace("_", " ").title(), role=role, password_hash=hash_password(s.seed_password)))
    for key, name, module in WORKFLOWS:
        db.add(Workflow(key=key, name=name, module=module, config={"autonomy_level": 2} if key == "sales.outreach" else {}))
    db.add(CommissionRule(version="v1", description="5% up to 10,000 then 8%", effective_from=date(2026, 1, 1), tiers=[{"up_to": "10000", "rate": "0.05"}, {"up_to": None, "rate": "0.08"}]))
    db.add(Vendor(name="Demo Vendor", approved=True, currency="USD", contract_amount=Decimal("1100.00"), email="billing@demo-vendor.example"))
    db.add(Vendor(name="Unapproved Supplies", approved=False, currency="USD"))
    year, month = int(period[:4]), int(period[5:7])
    people = [
        ("Sara Seller", "sara.seller@opspilot.example", "Account Executive", "owner-1", "2000.00", "25.00", "100.00", "v1"),
        ("Omar Ops", "omar.ops@opspilot.example", "Operations Analyst", None, "1800.00", "20.00", "0.00", None),
    ]
    for name, email, title, owner, base, rate, deductions, rule in people:
        emp = Employee(name=name, email=email, title=title, crm_owner_id=owner, status="active", start_date=date(2026, 1, 1))
        db.add(emp)
        db.flush()
        db.add(Contract(employee_id=emp.id, version=1, effective_from=date(2026, 1, 1), base_salary=Decimal(base), overtime_rate=Decimal(rate), deductions=Decimal(deductions), commission_rule_version=rule))
    for crm_id, name, amount, day in (("D-1001", "Northfield annual plan", "5000.00", 5), ("D-1002", "Demo Technologies pilot", "3000.00", 18)):
        db.add(Deal(crm_id=crm_id, name=name, owner_id="owner-1", amount=Decimal(amount), status="closed_won", approved=True, closed_on=date(year, month, day)))
    db.commit()

    from app.modules.recruitment import service as recruitment
    from app.modules.sales import service as sales

    recruiter = db.scalar(select(User).where(User.role == "recruiter"))
    job = dict(synthetic.JOB)
    job["hiring_manager_id"] = db.scalar(select(User.id).where(User.role == "hiring_manager"))
    job["salary_min"], job["salary_max"] = Decimal(job["salary_min"]), Decimal(job["salary_max"])
    recruitment.create_job(db, job, Principal(recruiter.id, recruiter.name, recruiter.role))
    sales.add_knowledge(db, "OpsPilot product overview", synthetic.PRODUCT_KNOWLEDGE, "product-overview")
    crm = integrations.crm()
    if hasattr(crm, "deals"):  # the fake CRM: give it the same deals, so a sync finds them
        crm.deals = [{"crm_id": d.crm_id, "name": d.name, "amount": str(d.amount), "currency": "USD", "owner_id": d.owner_id, "closed_on": d.closed_on.isoformat(), "status": d.status, "approved": True} for d in db.scalars(select(Deal))]
    return True


if __name__ == "__main__":
    if get_settings().database_url.startswith("sqlite"):
        Base.metadata.create_all(engine)
    with session() as db:
        print("seeded" if seed(db) else "already seeded")
