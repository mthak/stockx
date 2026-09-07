from __future__ import annotations

import csv
import json
import subprocess
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

from .parser import StatementSummary


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def write_reports(
    summaries: list[StatementSummary],
    snapshot: dict[str, Any],
    tax_documents: list[dict[str, Any]],
    document_totals: dict[str, Any],
    output: Path,
) -> None:
    output.mkdir(parents=True, exist_ok=True)
    rows = [summary.serializable() for summary in summaries]
    with (output / "monthly_summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    with (output / "tax_snapshot.json").open("w", encoding="utf-8") as handle:
        json.dump(_plain(snapshot), handle, indent=2)
        handle.write("\n")
    with (output / "tax_documents.json").open("w", encoding="utf-8") as handle:
        json.dump(_plain(tax_documents), handle, indent=2)
        handle.write("\n")
    combined = {
        "portfolio_tax_planning": snapshot,
        "tax_document_totals": document_totals,
    }
    with (output / "combined_tax_portfolio.json").open("w", encoding="utf-8") as handle:
        json.dump(_plain(combined), handle, indent=2)
        handle.write("\n")

    builder = Path(__file__).resolve().parent.parent / "build_workbook.mjs"
    bundled_node = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
    node = str(bundled_node) if bundled_node.exists() else shutil.which("node")
    if not node:
        raise RuntimeError("Node.js is required to build the Excel report")
    subprocess.run([
        node, str(builder), str(output / "monthly_summary.csv"),
        str(output / "combined_tax_portfolio.json"), str(output / "portfolio_tax_report.xlsx"),
    ], check=True)
    (output / "portfolio_tax_report.xlsx.inspect.ndjson").unlink(missing_ok=True)
