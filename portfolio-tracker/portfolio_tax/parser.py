from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pdfplumber

MONEY = r"(?:\$?\([\d,]+\.\d{2}\)|\(?\$?[\d,]+\.\d{2}\)?)"
MONTHS = {name: number for number, name in enumerate((
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
), 1)}


class StatementParseError(ValueError):
    """Raised when a statement cannot be parsed safely."""


def money(value: str) -> Decimal:
    value = value.strip().replace("$", "").replace(",", "")
    negative = value.startswith("(") and value.endswith(")")
    result = Decimal(value.strip("()"))
    return -result if negative else result


@dataclass(frozen=True)
class StatementSummary:
    statement: str
    period_start: str
    period_end: str
    beginning_value: Decimal
    ending_value: Decimal
    deposits: Decimal
    withdrawals: Decimal
    dividends_interest: Decimal
    market_change: Decimal
    expenses: Decimal
    short_term_gain: Decimal
    short_term_loss: Decimal
    short_term_net: Decimal
    long_term_gain: Decimal
    long_term_loss: Decimal
    long_term_net: Decimal
    ytd_short_term_net: Decimal
    ytd_long_term_net: Decimal
    unrealized_net: Decimal | None
    taxable_income: Decimal | None
    tax_exempt_income: Decimal | None
    ytd_taxable_income: Decimal | None
    ytd_tax_exempt_income: Decimal | None
    margin_interest: Decimal | None
    ytd_margin_interest: Decimal | None
    reconciliation_difference: Decimal

    def serializable(self) -> dict[str, str | None]:
        return {key: str(value) if isinstance(value, Decimal) else value for key, value in asdict(self).items()}


def _labeled_pair(text: str, label: str) -> tuple[Decimal, Decimal]:
    # Schwab's left sidebar sometimes shares the same extracted line as this table.
    match = re.search(rf"(?m)\b{re.escape(label)}\s+({MONEY})\s+({MONEY})\s*$", text)
    if not match:
        raise StatementParseError(f"Missing '{label}' row")
    return money(match.group(1)), money(match.group(2))


def parse_statement_text(statement: str, summary_text: str, gains_text: str) -> StatementSummary:
    period = re.search(
        r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
        r"(\d{1,2})-(\d{1,2}),\s*(\d{4})", summary_text,
    )
    if not period:
        raise StatementParseError("Could not find statement period")
    month_name, start_day, end_day, year = period.groups()
    month = MONTHS[month_name]
    period_start = date(int(year), month, int(start_day)).isoformat()
    period_end = date(int(year), month, int(end_day)).isoformat()

    heading = re.search(
        rf"Ending Account Value\s*as of \d{{2}}/\d{{2}}\s+Beginning Account Value\s*as of \d{{2}}/\d{{2}}\s*\n"
        rf"({MONEY})\s+({MONEY})", summary_text,
    )
    if not heading:
        raise StatementParseError("Could not find beginning/ending account values")
    ending_value, beginning_value = map(money, heading.groups())
    deposits, _ = _labeled_pair(summary_text, "Deposits")
    withdrawals, _ = _labeled_pair(summary_text, "Withdrawals")
    dividends_interest, _ = _labeled_pair(summary_text, "Dividends and Interest")
    market_change, _ = _labeled_pair(summary_text, "Market Appreciation/(Depreciation)")
    expenses, _ = _labeled_pair(summary_text, "Expenses")

    realized = re.search(
        rf"This\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s*\nPeriod",
        gains_text,
    )
    if not realized:
        raise StatementParseError("Could not find this-period realized gain/loss summary")
    st_gain, st_loss, st_net, lt_gain, lt_loss, lt_net = map(money, realized.groups())
    ytd = re.search(rf"(?m)^YTD\s+({MONEY})\s+({MONEY})\s*$", gains_text)
    if not ytd:
        raise StatementParseError("Could not find YTD realized gain/loss summary")
    ytd_st, ytd_lt = map(money, ytd.groups())
    unrealized_match = re.search(rf"Unrealized\s+({MONEY})", gains_text)
    unrealized = money(unrealized_match.group(1)) if unrealized_match else None

    income = re.search(
        rf"(?m)^Total Income\s+({MONEY})\s+({MONEY})\s+({MONEY})\s+({MONEY})\s*$", gains_text,
    )
    current_exempt = current_taxable = ytd_exempt = ytd_taxable = None
    if income:
        current_exempt, current_taxable, ytd_exempt, ytd_taxable = map(money, income.groups())
    margin = re.search(rf"\d+\.\d+%\s+({MONEY})\s+({MONEY})", gains_text)
    margin_current = margin_ytd = None
    if margin:
        margin_current, margin_ytd = map(money, margin.groups())

    difference = ending_value - (
        beginning_value + deposits + withdrawals + dividends_interest + market_change + expenses
    )
    if abs(difference) > Decimal("0.02"):
        raise StatementParseError(f"Account summary does not reconcile (difference {difference})")
    return StatementSummary(
        statement, period_start, period_end, beginning_value, ending_value, deposits,
        withdrawals, dividends_interest, market_change, expenses, st_gain, st_loss,
        st_net, lt_gain, lt_loss, lt_net, ytd_st, ytd_lt, unrealized,
        current_taxable, current_exempt, ytd_taxable, ytd_exempt,
        margin_current, margin_ytd, difference,
    )


def parse_statement(path: Path) -> StatementSummary:
    with pdfplumber.open(path) as document:
        if len(document.pages) < 2:
            raise StatementParseError("Statement has fewer than two pages")
        summary_text = document.pages[0].extract_text(x_tolerance=2, y_tolerance=3) or ""
        gains_text = document.pages[1].extract_text(x_tolerance=2, y_tolerance=3) or ""
    return parse_statement_text(path.name, summary_text, gains_text)


def parse_directory(directory: Path) -> list[StatementSummary]:
    paths = sorted({*directory.glob("*.pdf"), *directory.glob("*.PDF")}, key=lambda path: path.name)
    summaries = [parse_statement(path) for path in paths]
    if not summaries:
        raise StatementParseError(f"No PDF statements found in {directory}")
    return sorted(summaries, key=lambda item: item.period_end)
