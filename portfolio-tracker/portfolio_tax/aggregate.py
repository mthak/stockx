from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any


INCOME_FIELDS = {
    "w2_wages", "interest_income", "ordinary_dividends", "capital_gain_distributions",
    "nonemployee_compensation", "rents", "royalties", "other_income",
    "taxable_retirement_distribution", "taxable_social_security_benefits",
}
WITHHOLDING_FIELDS = {"federal_withholding", "state_withholding"}
DEDUCTION_INPUT_FIELDS = {
    "mortgage_interest", "mortgage_points", "student_loan_interest", "foreign_tax",
}


def aggregate_documents(records: list[dict[str, Any]]) -> dict[str, Any]:
    totals: defaultdict[str, Decimal] = defaultdict(Decimal)
    review: list[str] = []
    identities: defaultdict[tuple, list[str]] = defaultdict(list)
    for record in records:
        identity = (
            record.get("document_type"), record.get("tax_year"), record.get("issuer"),
            record.get("recipient_id_last4"), record.get("corrected"),
        )
        identities[identity].append(record.get("source_file", "unknown"))
        for field in record.get("fields", []):
            amount = field.get("amount")
            if amount is not None:
                totals[field.get("field_id", "unknown")] += Decimal(str(amount))
            if float(field.get("confidence", 0)) < 0.85:
                review.append(
                    f"Low-confidence field in {record.get('source_file')}, page {field.get('page')}: "
                    f"{field.get('label')} ({field.get('confidence')})"
                )
    for identity, files in identities.items():
        if len(files) > 1:
            review.append(f"Possible duplicate forms {files}; identity={identity}. Do not total until reviewed.")
    return {
        "document_count": len(records),
        "income_inputs": {key: totals[key] for key in sorted(INCOME_FIELDS) if key in totals},
        "withholding_inputs": {key: totals[key] for key in sorted(WITHHOLDING_FIELDS) if key in totals},
        "deduction_credit_inputs": {key: totals[key] for key in sorted(DEDUCTION_INPUT_FIELDS) if key in totals},
        "all_extracted_amounts": dict(sorted(totals.items())),
        "review_required": review,
        "calculation_boundary": (
            "These are cross-document totals, not a tax return or tax-liability calculation. "
            "Taxability, limits, phaseouts, filing status, carryovers, and corrected/duplicate forms require review."
        ),
    }

