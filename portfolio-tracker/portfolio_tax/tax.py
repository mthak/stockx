from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .parser import StatementSummary


@dataclass(frozen=True)
class TaxScenario:
    federal_ordinary_rate: Decimal
    federal_long_term_rate: Decimal
    net_investment_income_rate: Decimal
    state_rate: Decimal

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "TaxScenario":
        def rate(name: str) -> Decimal:
            result = Decimal(str(value[name]))
            if result < 0 or result > 1:
                raise ValueError(f"{name} must be between 0 and 1")
            return result
        return cls(rate("federal_ordinary_rate"), rate("federal_long_term_rate"),
                   rate("net_investment_income_rate"), rate("state_rate"))


def build_tax_snapshot(latest: StatementSummary, scenario: TaxScenario | None = None) -> dict[str, Any]:
    short_term, long_term = latest.ytd_short_term_net, latest.ytd_long_term_net
    snapshot: dict[str, Any] = {
        "as_of": latest.period_end,
        "planning_only": True,
        "ytd_short_term_realized_net": short_term,
        "ytd_long_term_realized_net": long_term,
        "ytd_net_realized_total": short_term + long_term,
        "current_unrealized_net": latest.unrealized_net,
        "ytd_taxable_dividend_and_interest_income": latest.ytd_taxable_income,
        "ytd_tax_exempt_income": latest.ytd_tax_exempt_income,
        "ytd_margin_interest_expense": latest.ytd_margin_interest,
        "estimated_tax": None,
        "warnings": [
            "Monthly brokerage statements are planning inputs, not official tax documents.",
            "Reconcile against Forms 1099-B, 1099-DIV, and 1099-INT before filing.",
            "Wash-sale adjustments, option tax treatment, qualified dividends, prior-year carryovers, and missing cost basis are not determined here.",
            "Margin interest is shown but not automatically deducted; deductibility depends on tax-specific limitations and elections.",
        ],
    }
    if scenario:
        short_tax = max(short_term, Decimal("0")) * (
            scenario.federal_ordinary_rate + scenario.net_investment_income_rate + scenario.state_rate)
        long_tax = max(long_term, Decimal("0")) * (
            scenario.federal_long_term_rate + scenario.net_investment_income_rate + scenario.state_rate)
        snapshot["estimated_tax"] = {
            "short_term_realized": short_tax.quantize(Decimal("0.01")),
            "long_term_realized": long_tax.quantize(Decimal("0.01")),
            "total_realized_gain_scenario": (short_tax + long_tax).quantize(Decimal("0.01")),
            "method": "User-supplied marginal-rate scenario; excludes dividend/interest tax and all deductions/credits.",
        }
    return snapshot
