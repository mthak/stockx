from decimal import Decimal
import unittest

from portfolio_tax.parser import StatementSummary, money
from portfolio_tax.tax import TaxScenario, build_tax_snapshot
from portfolio_tax.aggregate import aggregate_documents
from portfolio_tax.audit import audit_return
from portfolio_tax.local_ai import canonicalize_return_fields


class PortfolioTaxTests(unittest.TestCase):
    def test_money_parentheses_are_negative(self):
        self.assertEqual(money("($1,234.56)"), Decimal("-1234.56"))
        self.assertEqual(money("$1,234.56"), Decimal("1234.56"))

    def test_tax_scenario_rejects_percent_style_rate(self):
        with self.assertRaises(ValueError):
            TaxScenario.from_mapping({
                "federal_ordinary_rate": 37,
                "federal_long_term_rate": .2,
                "net_investment_income_rate": .038,
                "state_rate": .093,
            })

    def test_estimate_does_not_deduct_margin_interest_automatically(self):
        zero = Decimal("0")
        summary = StatementSummary(
            statement="sample.pdf", period_start="2026-01-01", period_end="2026-01-31",
            beginning_value=zero, ending_value=zero, deposits=zero, withdrawals=zero,
            dividends_interest=zero, market_change=zero, expenses=zero,
            short_term_gain=zero, short_term_loss=zero, short_term_net=zero,
            long_term_gain=zero, long_term_loss=zero, long_term_net=zero,
            ytd_short_term_net=Decimal("1000"), ytd_long_term_net=Decimal("2000"),
            unrealized_net=Decimal("-500"), taxable_income=Decimal("10"), tax_exempt_income=zero,
            ytd_taxable_income=Decimal("10"), ytd_tax_exempt_income=zero,
            margin_interest=Decimal("-100"), ytd_margin_interest=Decimal("-100"),
            reconciliation_difference=zero,
        )
        scenario = TaxScenario(Decimal(".30"), Decimal(".15"), zero, zero)
        result = build_tax_snapshot(summary, scenario)
        self.assertEqual(result["estimated_tax"]["total_realized_gain_scenario"], Decimal("600.00"))

    def test_document_amounts_are_aggregated_and_low_confidence_is_flagged(self):
        result = aggregate_documents([{
            "document_type": "W-2", "tax_year": 2025, "issuer": "Employer",
            "recipient_id_last4": "1234", "corrected": False, "source_file": "w2.pdf",
            "fields": [
                {"field_id": "w2_wages", "label": "Wages", "amount": 100000, "page": 1, "confidence": .99},
                {"field_id": "federal_withholding", "label": "Federal tax", "amount": 25000, "page": 1, "confidence": .8},
            ],
        }])
        self.assertEqual(result["income_inputs"]["w2_wages"], Decimal("100000"))
        self.assertEqual(len(result["review_required"]), 1)

    def test_return_audit_compares_source_to_return(self):
        source = [{"fields": [{"field_id": "w2_wages", "amount": 100000}]}]
        prepared = [{"fields": [{"field_id": "return_wages", "amount": 100000}]}]
        result = audit_return(source, prepared)
        wages = next(item for item in result["checks"] if item["check"] == "W-2 wages")
        self.assertEqual(wages["status"], "PASS")
        self.assertEqual(wages["difference"], Decimal("0"))

    def test_1040_line_number_overrides_model_field_guess(self):
        record = {"document_type": "1040", "fields": [{
            "field_id": "return_total_income", "box": "1a", "amount": 100000,
        }]}
        self.assertEqual(
            canonicalize_return_fields(record)["fields"][0]["field_id"], "return_wages"
        )


if __name__ == "__main__":
    unittest.main()
