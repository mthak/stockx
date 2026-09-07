# Project Context

Goal:
Perform a forensic reconciliation of Charles Schwab brokerage statements.

Requirements:
- Parse every transaction from all monthly PDF statements.
- Ignore internal trading cash flows (stock/option buys and sells).
- Identify only true external deposits and withdrawals.
- Separately classify:
  * Dividends
  * Interest
  * Margin interest
  * Fees
  * Assignments/exercises
  * Internal transfers
- Produce:
  * Master transaction ledger (CSV/XLSX)
  * Cash-flow reconciliation
  * Monthly summary
  * True investment gain excluding deposits/withdrawals
  * Auditable report tying beginning and ending balances.

Desired architecture:
- parser.py: extract structured rows from PDFs.
- classify.py: categorize transactions.
- reconcile.py: compute cash flows and investment performance.
- report.py: generate Excel and PDF summaries.

Future improvements:
- Table extraction instead of raw text.
- Symbol-level realized/unrealized P&L.
- Dashboard and monthly update workflow.
