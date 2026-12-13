"""Module 3, feature 4: Budget Optimiser with What-If Scenarios.

A scenario is a hypothetical budget: a total and an amount for each category. The couple can
compare it with the real budget, save it, apply it to the wedding project or discard it.
Nothing in the real budget changes until a scenario is applied.
"""
from .extensions import db
from .models import utcnow

DRAFT = "draft"
APPLIED = "applied"


class BudgetScenario(db.Model):
    __tablename__ = "budget_scenarios"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("wedding_projects.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    total_budget = db.Column(db.Numeric(14, 2), nullable=False)
    status = db.Column(db.String(10), nullable=False, default=DRAFT, server_default=DRAFT)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    applied_at = db.Column(db.DateTime, nullable=True)

    project = db.relationship("WeddingProject")
    items = db.relationship("BudgetScenarioItem", back_populates="scenario", cascade="all, delete-orphan",
                            passive_deletes=True, order_by="BudgetScenarioItem.id")

    @property
    def allocated(self):
        return sum((item.amount for item in self.items), 0)


class BudgetScenarioItem(db.Model):
    """How much one category gets in a scenario."""
    __tablename__ = "budget_scenario_items"
    __table_args__ = (db.UniqueConstraint("scenario_id", "category_id"),)

    id = db.Column(db.Integer, primary_key=True)
    scenario_id = db.Column(db.Integer, db.ForeignKey("budget_scenarios.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey("service_categories.id", ondelete="CASCADE"),
                            nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)

    scenario = db.relationship("BudgetScenario", back_populates="items")
    category = db.relationship("ServiceCategory")
