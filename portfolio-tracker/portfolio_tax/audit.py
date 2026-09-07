from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any


def _totals(records: list[dict[str, Any]]) -> dict[str, Decimal]:
    result: defaultdict[str, Decimal] = defaultdict(Decimal)
    for record in records:
        for field in record.get("fields", []):
            if field.get("amount") is not None:
                result[field["field_id"]] += Decimal(str(field["amount"]))
    return dict(result)


def audit_return(
    source_records: list[dict[str, Any]],
    return_records: list[dict[str, Any]],
    tolerance: Decimal = Decimal("1.00"),
) -> dict[str, Any]:
    source, returned = _totals(source_records), _totals(return_records)
    checks: list[dict[str, Any]] = []

    def check(name: str, source_fields: list[str], return_field: str, note: str = "") -> None:
        present = [key for key in source_fields if key in source]
        expected = sum((source[key] for key in present), Decimal()) if present else None
        actual = returned.get(return_field)
        difference = actual - expected if actual is not None and expected is not None else None
        if not present:
            status = "MISSING_SOURCE"
        elif actual is None:
            status = "MISSING_RETURN"
        else:
            status = "PASS" if abs(difference) <= tolerance else "REVIEW"
        checks.append({
            "check": name, "status": status, "source_fields": present,
            "return_field": return_field, "expected_from_documents": expected,
            "reported_on_return": actual, "difference": difference, "note": note,
        })

    check("W-2 wages", ["w2_wages"], "return_wages")
    check("Taxable interest", ["interest_income"], "return_taxable_interest")
    check("Tax-exempt interest", ["tax_exempt_interest"], "return_tax_exempt_interest")
    check("Ordinary dividends", ["ordinary_dividends"], "return_ordinary_dividends")
    check("Qualified dividends", ["qualified_dividends"], "return_qualified_dividends")
    check("Capital gain or loss", ["gain_loss_short_term", "gain_loss_long_term",
          "capital_gain_distributions", "k1_short_term_capital_gain", "k1_long_term_capital_gain"],
          "return_capital_gain_loss",
          "Schedule D can include adjustments and carryovers; review differences against Schedule D/Form 8949.")
    check("Total federal withholding", ["federal_withholding"], "return_total_federal_withholding")
    check("Mortgage interest considered on return", ["mortgage_interest", "mortgage_points"],
          "return_itemized_mortgage_interest",
          "Differences can be valid because deduction limits, ownership, loan use, and itemizing affect the allowable amount.")
    check("Student loan interest considered on return", ["student_loan_interest"],
          "return_student_loan_interest_deduction",
          "The allowable deduction can differ due to limits and income phaseouts.")
    check("K-1 income reflected on Schedule E", ["k1_ordinary_business_income",
          "k1_rental_real_estate_income", "k1_other_rental_income"], "return_schedule_e_k1_income",
          "K-1 amounts can be limited or flow to several forms; reconcile the detailed K-1 statements.")
    counts: defaultdict[str, int] = defaultdict(int)
    for item in checks:
        counts[item["status"]] += 1
    used_source = {field for item in checks for field in item["source_fields"]}
    used_return = {item["return_field"] for item in checks}
    return {
        "audit_type": "source-documents-to-prepared-return", "tolerance": tolerance,
        "summary": dict(counts), "checks": checks,
        "unmapped_source_fields": sorted(set(source) - used_source),
        "unmapped_return_fields": sorted(set(returned) - used_return),
        "limitations": [
            "PASS means compared amounts agree within tolerance; it does not prove tax treatment is correct.",
            "REVIEW can reflect a valid adjustment, rounding, carryover, limitation, election, or extraction issue.",
            "Low-confidence extraction, corrected forms, possible duplicates, and unmapped fields require human review.",
        ],
    }
