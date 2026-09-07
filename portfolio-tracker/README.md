# Private Portfolio + Tax Planner

This project reads W-2, 1098, 1099-family, SSA-1099, K-1, and other tax PDFs plus Schwab monthly
brokerage statements. It normalizes their fields, reconciles portfolio summaries, calculates
cross-document totals, creates an Excel planning report, and answers questions locally through Ollama.
Financial statement content is never sent to an internet model. The Ollama endpoint is deliberately
fixed to `127.0.0.1`.

## Why `qwen3-vl:8b`

The default is `qwen3-vl:8b` through Ollama. It is vision-capable, so one local model can read both
text PDFs and scanned forms, and it fits this 24 GB Apple-silicon machine comfortably. That document
capability matters more here than choosing a larger text-only model. The model extracts labeled boxes;
Python validates, deduplicates, reconciles, and totals the extracted numbers.

Install/start the runtime and model once:

```bash
ollama serve
ollama pull qwen3-vl:8b
```

Model/runtime documentation: [Qwen3-VL](https://github.com/QwenLM/Qwen3-VL),
[Ollama qwen3-vl](https://ollama.com/library/qwen3-vl).

## Run

```bash
.portfolio-tracker/bin/python tracker.py doctor
.portfolio-tracker/bin/python tracker.py analyze
.portfolio-tracker/bin/python tracker.py ask "Summarize my income, withholding, realized gains, and items needing review."
```

Put brokerage statements in `statements/`. Put all other tax PDFs in `tax_documents/`. Extraction
results are cached by file hash, so unchanged documents are not sent through the local model again.

When your tax preparer sends the final return, put the complete Form 1040 and all schedules in
`tax_return/`, then run:

```bash
.portfolio-tracker/bin/python tracker.py audit
```

This creates `tax_return_audit.json` and `tax_return_audit.csv` with a line-by-line source-to-return
crosswalk. `PASS` means amounts agree within the stated rounding tolerance. `REVIEW` and missing or
unmapped fields remain visible for human investigation; the tool never converts them into a clean bill
of health based on a model judgment.

Outputs are written locally to `outputs/local-tax-workspace/`:

- `portfolio_tax_report.xlsx` — monthly portfolio and tax-planning sheets
- `monthly_summary.csv` — auditable extracted values
- `tax_snapshot.json` — compact context used by the local model
- `tax_documents.json` — form-by-form local extraction with box labels and confidence
- `combined_tax_portfolio.json` — normalized cross-document totals plus portfolio gain/loss totals
- `tax_return_audit.json` / `.csv` — source-to-return comparison after `tracker.py audit`

For an optional rough marginal-rate scenario, copy `tax_profile.example.json` to `tax_profile.json`,
replace every rate with your own decimal rate, and run:

```bash
.portfolio-tracker/bin/python tracker.py analyze --tax-profile tax_profile.json
```

The sample rates are examples, not defaults or recommendations.

## Tax boundary

This is a planning and review tool, not tax-preparation software. Schwab's statements explicitly say
to use official tax documents for tax preparation. Before filing, reconcile the result to Forms 1099-B,
1099-DIV, and 1099-INT and account for wash sales, qualified dividends, option-specific treatment,
prior-year capital-loss carryovers, and missing/adjusted basis. Relevant IRS starting points are
[Topic 409](https://www.irs.gov/taxtopics/tc409) and the
[Form 8949 instructions](https://www.irs.gov/instructions/i8949).

Private PDFs, cached extractions, outputs, and `tax_profile.json` are excluded by `.gitignore`.
