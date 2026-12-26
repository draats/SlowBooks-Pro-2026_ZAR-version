"""South African Payroll models (PAYE, UIF, SDL, EMP201/EMP501).

Kept separate from the upstream US payroll tables so US payroll tests and
schemas remain untouched.
"""

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import relationship

from app.database import Base


class SaPayrollRun(Base):
    __tablename__ = "sa_payroll_runs"

    id = Column(Integer, primary_key=True, index=True)
    pay_period = Column(String(7), nullable=False, index=True)  # "YYYY-MM"
    pay_date = Column(Date, nullable=False)
    include_sdl = Column(Boolean, nullable=False, default=False)
    status = Column(String(20), nullable=False, default="draft")  # "draft" | "posted"

    total_gross = Column(Numeric(15, 2), nullable=False, default=0)
    total_paye = Column(Numeric(15, 2), nullable=False, default=0)
    total_uif_employee = Column(Numeric(15, 2), nullable=False, default=0)
    total_uif_employer = Column(Numeric(15, 2), nullable=False, default=0)
    total_sdl = Column(Numeric(15, 2), nullable=False, default=0)
    total_net = Column(Numeric(15, 2), nullable=False, default=0)
    total_cost_to_company = Column(Numeric(15, 2), nullable=False, default=0)

    transaction_id = Column(Integer, ForeignKey("transactions.id"), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    lines = relationship(
        "SaPayrollLine", back_populates="run", cascade="all, delete-orphan"
    )


class SaPayrollLine(Base):
    __tablename__ = "sa_payroll_lines"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(
        Integer,
        ForeignKey("sa_payroll_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    employee_id = Column(Integer, ForeignKey("employees.id"), nullable=True)
    employee_name = Column(String(200), nullable=False)
    id_number = Column(String(40), nullable=True)
    tax_number = Column(String(40), nullable=True)
    age_band = Column(
        String(20), nullable=False, default="under_65"
    )  # under_65 | 65_to_74 | 75_plus
    medical_dependants = Column(Integer, nullable=False, default=0)

    gross_salary = Column(Numeric(15, 2), nullable=False, default=0)
    other_allowances = Column(Numeric(15, 2), nullable=False, default=0)
    paye = Column(Numeric(15, 2), nullable=False, default=0)
    uif_employee = Column(Numeric(15, 2), nullable=False, default=0)
    uif_employer = Column(Numeric(15, 2), nullable=False, default=0)
    sdl = Column(Numeric(15, 2), nullable=False, default=0)
    other_deductions = Column(Numeric(15, 2), nullable=False, default=0)
    net_pay = Column(Numeric(15, 2), nullable=False, default=0)
    notes = Column(String(250), nullable=True)

    run = relationship("SaPayrollRun", back_populates="lines")
