#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from portfolio_tax.local_ai import DEFAULT_MODEL, LocalModelError, ask_local, available_models
from portfolio_tax.aggregate import aggregate_documents
from portfolio_tax.audit import audit_return
from portfolio_tax.documents import extract_documents
from portfolio_tax.parser import StatementParseError, parse_directory
from portfolio_tax.report import write_reports
from portfolio_tax.tax import TaxScenario, build_tax_snapshot


def _analyze(args: argparse.Namespace) -> tuple[list, dict, list, dict]:
    summaries = parse_directory(args.statements)
    scenario = None
    if args.tax_profile:
        with args.tax_profile.open(encoding="utf-8") as handle:
            scenario = TaxScenario.from_mapping(json.load(handle))
    snapshot = build_tax_snapshot(summaries[-1], scenario)
    records = extract_documents(args.tax_documents, args.output / "extractions", args.model)
    document_totals = aggregate_documents(records)
    write_reports(summaries, snapshot, records, document_totals, args.output)
    return summaries, snapshot, records, document_totals


def main() -> int:
    parser = argparse.ArgumentParser(description="Private, local-first portfolio and tax planner")
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze_parser = subparsers.add_parser("analyze", help="Create CSV, JSON, and Excel reports")
    ask_parser = subparsers.add_parser("ask", help="Ask a local model about aggregate report data")
    doctor_parser = subparsers.add_parser("doctor", help="Verify local Ollama and model availability")
    audit_parser = subparsers.add_parser("audit", help="Compare a prepared tax return against source documents")
    for item in (analyze_parser, ask_parser, audit_parser):
        item.add_argument("--statements", type=Path, default=Path("statements"))
        item.add_argument("--output", type=Path, default=Path("outputs/local-tax-workspace"))
        item.add_argument("--tax-profile", type=Path)
        item.add_argument("--tax-documents", type=Path, default=Path("tax_documents"))
        item.add_argument("--model", default=DEFAULT_MODEL)
    audit_parser.add_argument("--return-documents", type=Path, default=Path("tax_return"))
    ask_parser.add_argument("question")
    doctor_parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            models = available_models()
            print("Ollama: reachable at http://127.0.0.1:11434")
            print(f"Required model: {args.model}")
            print("Status:", "ready" if args.model in models else "not installed")
            if args.model not in models:
                print(f"Install with: ollama pull {args.model}")
                return 1
            return 0

        if args.command == "audit" and not (
            args.return_documents.exists()
            and any(path.suffix.lower() == ".pdf" for path in args.return_documents.iterdir())
        ):
            raise ValueError(f"No prepared tax-return PDFs found in {args.return_documents}")

        summaries, snapshot, records, document_totals = _analyze(args)
        if args.command == "audit":
            return_records = extract_documents(
                args.return_documents, args.output / "return_extractions", args.model, purpose="return"
            )
            if not return_records:
                raise ValueError(f"No prepared tax-return PDFs found in {args.return_documents}")
            result = audit_return(records, return_records)
            audit_json = args.output / "tax_return_audit.json"
            audit_json.write_text(json.dumps(result, default=str, indent=2) + "\n", encoding="utf-8")
            with (args.output / "tax_return_audit.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=[
                    "check", "status", "expected_from_documents", "reported_on_return",
                    "difference", "source_fields", "return_field", "note",
                ])
                writer.writeheader()
                for row in result["checks"]:
                    writer.writerow({**row, "source_fields": ", ".join(row["source_fields"])})
            print(f"Audited {len(return_records)} return PDF(s) against {len(records)} source document(s).")
            print("Results:", ", ".join(f"{key}={value}" for key, value in sorted(result["summary"].items())))
            print(f"Audit report: {audit_json.resolve()}")
            return 1 if result["summary"].get("REVIEW") or result["summary"].get("MISSING_RETURN") else 0
        if args.command == "analyze":
            latest = summaries[-1]
            print(f"Parsed {len(summaries)} statements through {latest.period_end}.")
            print(f"YTD realized: ST ${latest.ytd_short_term_net:,.2f}; LT ${latest.ytd_long_term_net:,.2f}")
            print(
                f"Current unrealized: ${latest.unrealized_net:,.2f}"
                if latest.unrealized_net is not None else "Current unrealized: unavailable"
            )
            print(f"Reports: {args.output.resolve()}")
            print(f"Tax documents extracted locally: {len(records)}")
            if document_totals["review_required"]:
                print(f"Fields/forms requiring review: {len(document_totals['review_required'])}")
            print("Planning only—reconcile to official year-end tax forms before filing.")
            return 0

        context = {
            "monthly_portfolio": [item.serializable() for item in summaries],
            "tax_planning_snapshot": snapshot,
            "tax_document_totals": document_totals,
        }
        audit_path = args.output / "tax_return_audit.json"
        if audit_path.exists():
            context["prepared_return_audit"] = json.loads(audit_path.read_text(encoding="utf-8"))
        print(ask_local(args.question, context, args.model))
        return 0
    except (StatementParseError, LocalModelError, ValueError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
