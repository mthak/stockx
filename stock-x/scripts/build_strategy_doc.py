from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

OUTPUT = Path(__file__).resolve().parents[1] / "docs" / "StockX_Daily_Options_Rotation_Strategy.docx"
BLUE = "2E74B5"
DARK_BLUE = "0B2545"
MUTED = "66758A"
TEAL = "0F8F83"
LIGHT_BLUE = "E8EEF5"
LIGHT_GRAY = "F4F6F9"
CAUTION = "7A5A00"
RISK = "9B1C1C"
USABLE_DXA = 9360
TABLE_INDENT_DXA = 120


def set_run(run, size=11, bold=False, color="000000", italic=False, font="Calibri"):
    run.font.name = font
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), font)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), font)
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor.from_string(color)
    return run


def set_spacing(paragraph, before=0, after=6, line=1.25, keep_next=False):
    paragraph.paragraph_format.space_before = Pt(before)
    paragraph.paragraph_format.space_after = Pt(after)
    paragraph.paragraph_format.line_spacing = line
    paragraph.paragraph_format.keep_with_next = keep_next


def style_document(doc: Document):
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Calibri")
    normal.font.size = Pt(11)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.25

    specs = {
        "Heading 1": (16, BLUE, 18, 10),
        "Heading 2": (13, BLUE, 14, 7),
        "Heading 3": (12, "1F4D78", 10, 5),
    }
    for name, (size, color, before, after) in specs.items():
        style = doc.styles[name]
        style.font.name = "Calibri"
        style._element.rPr.rFonts.set(qn("w:ascii"), "Calibri")
        style._element.rPr.rFonts.set(qn("w:hAnsi"), "Calibri")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.0
        style.paragraph_format.keep_with_next = True


def add_numbering(doc: Document):
    numbering = doc.part.numbering_part.element

    def definition(abstract_id: int, num_id: int, fmt: str, text: str):
        abstract = OxmlElement("w:abstractNum")
        abstract.set(qn("w:abstractNumId"), str(abstract_id))
        multi = OxmlElement("w:multiLevelType")
        multi.set(qn("w:val"), "singleLevel")
        abstract.append(multi)
        level = OxmlElement("w:lvl")
        level.set(qn("w:ilvl"), "0")
        start = OxmlElement("w:start")
        start.set(qn("w:val"), "1")
        level.append(start)
        num_fmt = OxmlElement("w:numFmt")
        num_fmt.set(qn("w:val"), fmt)
        level.append(num_fmt)
        lvl_text = OxmlElement("w:lvlText")
        lvl_text.set(qn("w:val"), text)
        level.append(lvl_text)
        ppr = OxmlElement("w:pPr")
        tabs = OxmlElement("w:tabs")
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), "num")
        tab.set(qn("w:pos"), "540")
        tabs.append(tab)
        ppr.append(tabs)
        ind = OxmlElement("w:ind")
        ind.set(qn("w:left"), "540")
        ind.set(qn("w:hanging"), "270")
        ppr.append(ind)
        spacing = OxmlElement("w:spacing")
        spacing.set(qn("w:after"), "80")
        spacing.set(qn("w:line"), "300")
        spacing.set(qn("w:lineRule"), "auto")
        ppr.append(spacing)
        level.append(ppr)
        abstract.append(level)
        numbering.append(abstract)
        num = OxmlElement("w:num")
        num.set(qn("w:numId"), str(num_id))
        ref = OxmlElement("w:abstractNumId")
        ref.set(qn("w:val"), str(abstract_id))
        num.append(ref)
        numbering.append(num)

    definition(40, 40, "bullet", "•")
    definition(41, 41, "decimal", "%1.")
    return 40, 41


def add_list_item(doc: Document, text: str, num_id: int):
    paragraph = doc.add_paragraph()
    ppr = paragraph._p.get_or_add_pPr()
    num_pr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), "0")
    num = OxmlElement("w:numId")
    num.set(qn("w:val"), str(num_id))
    num_pr.extend((ilvl, num))
    ppr.append(num_pr)
    set_spacing(paragraph, after=4, line=1.25)
    set_run(paragraph.add_run(text))
    return paragraph


def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=80, start=120, bottom=80, end=120):
    tc_pr = cell._tc.get_or_add_tcPr()
    margins = tc_pr.first_child_found_in("w:tcMar")
    if margins is None:
        margins = OxmlElement("w:tcMar")
        tc_pr.append(margins)
    for edge, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = margins.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            margins.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_table_geometry(table, widths):
    assert sum(widths) == USABLE_DXA
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.first_child_found_in("w:tblW")
    tbl_w.set(qn("w:w"), str(USABLE_DXA))
    tbl_w.set(qn("w:type"), "dxa")
    indent = OxmlElement("w:tblInd")
    indent.set(qn("w:w"), str(TABLE_INDENT_DXA))
    indent.set(qn("w:type"), "dxa")
    tbl_pr.append(indent)
    grid = table._tbl.tblGrid
    for child in list(grid):
        grid.remove(child)
    for width in widths:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)
    for row in table.rows:
        for cell, width in zip(row.cells, widths):
            cell.width = Inches(width / 1440)
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.first_child_found_in("w:tcW")
            tc_w.set(qn("w:w"), str(width))
            tc_w.set(qn("w:type"), "dxa")
            set_cell_margins(cell)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(doc: Document, headers, rows, widths, font_size=9.5):
    paragraph = doc.add_paragraph()
    set_spacing(paragraph, before=4, after=4, line=1.0)
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    header = table.rows[0]
    tr_pr = header._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)
    for index, value in enumerate(headers):
        shade(header.cells[index], LIGHT_BLUE)
        p = header.cells[index].paragraphs[0]
        set_spacing(p, after=0, line=1.0)
        set_run(p.add_run(value), size=9, bold=True, color=DARK_BLUE)
    for values in rows:
        cells = table.add_row().cells
        for index, value in enumerate(values):
            p = cells[index].paragraphs[0]
            set_spacing(p, after=0, line=1.1)
            set_run(p.add_run(str(value)), size=font_size)
    set_table_geometry(table, widths)
    after = doc.add_paragraph()
    set_spacing(after, before=4, after=4, line=1.0)
    return table


def add_callout(doc: Document, label: str, text: str, fill=LIGHT_GRAY, color=DARK_BLUE):
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    shade(cell, fill)
    p = cell.paragraphs[0]
    set_spacing(p, before=2, after=2, line=1.2)
    set_run(p.add_run(f"{label}: "), size=10.5, bold=True, color=color)
    set_run(p.add_run(text), size=10.5, color=color)
    set_table_geometry(table, [USABLE_DXA])
    spacer = doc.add_paragraph()
    set_spacing(spacer, after=4, line=1.0)


def add_heading(doc, text, level=1):
    return doc.add_paragraph(text, style=f"Heading {level}")


def add_body(doc, text, bold_lead=None):
    p = doc.add_paragraph()
    set_spacing(p)
    if bold_lead and text.startswith(bold_lead):
        set_run(p.add_run(bold_lead), bold=True, color=DARK_BLUE)
        set_run(p.add_run(text[len(bold_lead):]))
    else:
        set_run(p.add_run(text))
    return p


def add_footer(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    set_spacing(p, before=0, after=0, line=1.0)
    set_run(p.add_run("StockX Strategy Guide  •  "), size=8.5, color=MUTED)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    p._p.append(field)


def build():
    doc = Document()
    style_document(doc)
    bullet_id, number_id = add_numbering(doc)
    section = doc.sections[0]
    add_footer(section)

    # Editorial-cover opening.
    p = doc.add_paragraph()
    set_spacing(p, before=118, after=14, line=1.0)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run(p.add_run("STRATEGY & METHODOLOGY GUIDE"), size=10, bold=True, color=TEAL)
    p = doc.add_paragraph()
    set_spacing(p, after=9, line=1.0)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run(p.add_run("StockX Daily Options Rotation"), size=29, bold=True, color=DARK_BLUE)
    p = doc.add_paragraph()
    set_spacing(p, after=28, line=1.15)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run(p.add_run("Cash-Secured Put and Bullish Long-Call Scanners"), size=15, color=BLUE)
    add_callout(doc, "Core idea", "Use the market's top daily gainers as a discovery pool, then apply strategy-specific evidence and risk controls before selecting any option contract.", fill="EAF7F5", color=DARK_BLUE)
    p = doc.add_paragraph()
    set_spacing(p, before=56, after=4, line=1.0)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run(p.add_run("Version 1.0  |  August 2026"), size=10.5, bold=True, color=MUTED)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_spacing(p, after=0, line=1.0)
    set_run(p.add_run("Decision support only. Not financial advice."), size=9.5, italic=True, color=RISK)
    doc.add_page_break()

    add_heading(doc, "1. Executive summary")
    add_body(doc, "StockX produces a daily, deterministic rotation list for two bullish options strategies: cash-secured put selling and long calls. The system begins with the current S&P 500 and Nasdaq-100 universes, removes duplicate listings, measures each stock's daily performance, and retains the top 50 positive movers as the discovery pool.")
    add_body(doc, "A top-gainer label is not a recommendation. Every candidate must pass a second stage that evaluates trend, multi-period relative strength, entry quality, realized and implied volatility, option liquidity, contract fit, and event risk. The output is a ranked Top 10, Top 20, or Top 25 list with explicit explanations and warnings.")
    add_callout(doc, "Recommendation", "Use the top-gainer screen to find attention and momentum. Use the strategy score to decide whether the premium, price structure, and contract are actually suitable.", fill="EAF7F5")
    add_table(doc, ["Layer", "Purpose", "Output"], [
        ("Universe", "Current S&P 500 and Nasdaq-100 constituents", "Approximately 500–550 unique securities"),
        ("Discovery", "Rank positive one-day change", "Top 50 daily gainers"),
        ("Qualification", "Apply stock, volatility, liquidity, and event rules", "Option-qualified candidates"),
        ("Strategy ranking", "Score put selling and long calls differently", "Top 10/20/25 rotation lists"),
        ("Contract selection", "Choose expiration, strike, delta, and price", "One inspectable contract per stock"),
    ], [1650, 4100, 3610])

    add_heading(doc, "2. Design principles")
    principles = [
        "Discovery is separate from recommendation. A large price gain can reflect durable demand, short covering, earnings, takeover speculation, or a temporary gap.",
        "The strategy must match the payoff. Put selling is an acquisition-and-premium strategy; long calls are a leveraged continuation strategy.",
        "Options-specific evidence matters. Implied volatility, spread quality, open interest, expiration, strike, and delta can overturn an attractive stock chart.",
        "Risk filters are first-class outputs. Unknown earnings dates, overextended RSI, large gaps, and weak liquidity remain visible rather than being silently ignored.",
        "The system is deterministic. The same data and configuration produce the same score, ranking, rationale, and warning set.",
    ]
    for item in principles:
        add_list_item(doc, item, bullet_id)

    add_heading(doc, "3. Daily universe and discovery workflow")
    for item in [
        "Load and cache the current S&P 500 and Nasdaq-100 constituents; normalize ticker formats and deduplicate overlaps.",
        "Download one year of daily OHLCV history in a batch, including SPY and QQQ benchmarks.",
        "Require at least 200 usable trading days, a stock price of at least $10, positive daily performance, and at least $25 million average daily dollar volume.",
        "Calculate one-day, five-day, and 20-day returns; 20/50/200-day EMAs; RSI; support/resistance; ATR; realized volatility; opening gap; and relative strength versus the relevant benchmark.",
        "Rank by one-day percentage gain and retain the top 50 as the discovery pool.",
        "Retrieve option chains only for the discovery pool, reducing provider load while preserving the full top-50 list for review.",
    ]:
        add_list_item(doc, item, number_id)
    add_callout(doc, "Interpretation", "A stock can rank first in the discovery pool and still receive an AVOID score—or no option candidate at all—because the second stage is deliberately stricter.", fill="FFF7E6", color=CAUTION)

    doc.add_page_break()
    add_heading(doc, "4. Cash-secured put rotation")
    add_body(doc, "Objective: collect premium or acquire a fundamentally acceptable stock at an effective price below the current market. The outlook is neutral to moderately bullish, not an unconstrained bet on continued upside.")
    add_heading(doc, "Scoring model", level=2)
    add_table(doc, ["Component", "Weight", "What earns points"], [
        ("Trend and relative strength", "20", "Price/EMA alignment and 20-day strength versus SPY or QQQ"),
        ("Premium richness", "25", "IV-to-realized-volatility ratio plus IV Rank when sufficient history exists"),
        ("Support and entry", "20", "Support distance, strike below support, and balanced RSI"),
        ("Options liquidity", "15", "Tight spread, open interest, and contract volume"),
        ("Momentum quality", "10", "Positive five-day momentum without an extreme one-day extension"),
        ("Event and gap risk", "10", "No earnings near expiration and no excessive opening gap"),
    ], [2350, 900, 6110])
    add_heading(doc, "Contract rules", level=2)
    for item in [
        "Target 25–45 days to expiration, centered near 31 DTE.",
        "Prefer a delta near -0.20, generally within approximately -0.15 to -0.25.",
        "Prefer an out-of-the-money strike at or below modeled support.",
        "Require positive bid and ask, at least 100 open-interest contracts, and a bid/ask spread no wider than 20% of midpoint.",
        "Use midpoint as estimated credit; calculate break-even as strike minus credit and return on cash as credit divided by strike.",
    ]:
        add_list_item(doc, item, bullet_id)
    add_heading(doc, "Important exclusions and warnings", level=2)
    add_body(doc, "The scanner penalizes or warns on earnings before or near expiration, an opening gap above 7%, RSI above 72, missing earnings data, weak option liquidity, and strikes above support. A cash-secured put should only be considered when assignment is an acceptable outcome and sufficient cash is reserved.")

    add_heading(doc, "5. Bullish long-call rotation")
    add_body(doc, "Objective: participate in continued upside with a defined debit and leveraged exposure. This strategy is appropriate when the thesis is continuation—not merely collecting premium—and when implied volatility is not prohibitively expensive.")
    add_heading(doc, "Scoring model", level=2)
    add_table(doc, ["Component", "Weight", "What earns points"], [
        ("Trend and relative strength", "25", "Bullish EMA structure and leadership versus SPY or QQQ"),
        ("Entry quality", "20", "Constructive RSI, support context, and limited gap extension"),
        ("IV value", "20", "Reasonable IV versus realized volatility and lower IV Rank"),
        ("Options liquidity", "15", "Tight spread, open interest, and volume"),
        ("Contract fit", "15", "Delta near 0.625 and expiration near 60 DTE"),
        ("Event and gap risk", "5", "No earnings conflict and controlled opening gap"),
    ], [2350, 900, 6110])
    add_heading(doc, "Contract rules", level=2)
    for item in [
        "Target 45–90 days to expiration, centered near 60 DTE.",
        "Prefer a delta between approximately 0.55 and 0.70, centered near 0.625.",
        "Consider strikes from modestly in the money to moderately out of the money; reject contracts that derive most of their appeal from extreme leverage.",
        "Require positive bid and ask, at least 100 open-interest contracts, and a bid/ask spread no wider than 15% of midpoint.",
        "Use the ask as estimated debit and calculate expiration break-even as strike plus debit.",
    ]:
        add_list_item(doc, item, bullet_id)
    add_callout(doc, "Strategy routing", "When a top gainer is high-beta, overextended, or carrying expensive IV, a defined-risk bull call spread may be more appropriate than a naked long call. That spread is a planned extension, not part of the V1 scanner.", fill="FFF7E6", color=CAUTION)

    doc.add_page_break()
    add_heading(doc, "6. Shared hard filters and portfolio controls")
    add_table(doc, ["Control", "Default", "Reason"], [
        ("Minimum price", "$10", "Avoid low-priced names whose percentage moves and spreads can be unstable"),
        ("Average dollar volume", "$25 million", "Favor scalable, institutionally traded underlyings"),
        ("Stock history", "200 sessions", "Support EMA200 and stable risk estimates"),
        ("Open interest", "100 contracts", "Minimum contract-level liquidity"),
        ("Put spread", "≤20% of midpoint", "Limit execution drag for credits"),
        ("Call spread", "≤15% of midpoint", "Stricter execution requirement for debits"),
        ("Gap warning", ">7%", "Flag event-driven or reversal-prone price discovery"),
        ("RSI warning", ">72", "Flag overextension"),
        ("IV Rank readiness", "20 observations", "Do not fabricate rank from one chain"),
    ], [2200, 1900, 5260])
    add_heading(doc, "Portfolio-level rules", level=2)
    for item in [
        "Set a maximum cash allocation per cash-secured put and reserve the full assignment amount.",
        "Limit aggregate exposure by sector and correlated theme; the S&P 500 and Nasdaq-100 overlap substantially.",
        "Size long calls by maximum debit at risk, not by the notional value of 100 shares.",
        "Do not treat a high probability-of-profit estimate as a guarantee; delta-based estimates are model approximations.",
        "Review corporate actions, earnings, dividends, and news before order entry even when the scanner shows a clear risk status.",
        "Use limit orders. Scanner midpoint/ask values are decision-support estimates, not executable guarantees.",
    ]:
        add_list_item(doc, item, bullet_id)

    doc.add_page_break()
    add_heading(doc, "7. Daily operating procedure")
    add_table(doc, ["Step", "Action", "Evidence retained"], [
        ("1", "Run the combined-universe scan after reliable closing data is available", "Market date, generation timestamp, provider"),
        ("2", "Review the top-50 discovery list", "Daily/5D/20D returns, RSI, support, relative strength"),
        ("3", "Choose put or call rotation and Top 10/20/25 view", "Strategy-specific score and rating"),
        ("4", "Inspect the selected contract", "Expiration, strike, bid/ask, delta, IV, OI, volume, break-even"),
        ("5", "Resolve all warnings manually", "Earnings, gaps, liquidity, missing IV history"),
        ("6", "Apply portfolio limits and place a limit order if approved", "Position size, reserved cash/debit, rationale"),
        ("7", "Track outcome and feed results into validation", "Fill, assignment/exit, realized P&L, slippage"),
    ], [650, 4650, 4060])
    add_heading(doc, "Automation command", level=2)
    add_callout(doc, "Daily snapshot", "stock-options scan --strategy both --universe combined --top-movers 50 --limit 25", fill="EAF7F5")
    add_body(doc, "The command writes one cached JSON snapshot per strategy. The dashboard reads those snapshots, so Top 10/20/25 changes are immediate and do not repeat a 500-stock provider request.")

    doc.add_page_break()
    add_heading(doc, "8. Data, volatility, and transparency")
    add_heading(doc, "Market and options data", level=2)
    add_body(doc, "The daily scanner uses Yahoo Finance through yfinance for batched daily histories and current option chains. Yahoo data can be delayed and is not an exchange-certified real-time feed. Massive can supplement historical stock and option prices when the configured subscription permits the required endpoints.")
    add_heading(doc, "IV Rank", level=2)
    add_body(doc, "StockX defines the volatility observation as a near-at-the-money put with approximately 30 DTE. Historical observations can be reconstructed from Massive end-of-day option prices through Black–Scholes implied-volatility inversion, then stored locally. Current option-chain observations update the series prospectively.")
    add_callout(doc, "Formula", "IV Rank = 100 × (current IV − 52-week minimum IV) ÷ (52-week maximum IV − 52-week minimum IV). IV Percentile is the percentage of observations less than or equal to current IV.", fill=LIGHT_GRAY)
    add_body(doc, "At least 20 observations are required before IV Rank contributes to a score. Until then the dashboard shows N/A and the exact sample count. Realized volatility is not relabeled as IV Rank; it is used separately through the IV-to-realized-volatility ratio.")
    add_heading(doc, "Known limitations", level=2)
    for item in [
        "Constituent membership is current, not point-in-time, unless a historical-universe dataset is supplied.",
        "Earnings calendars may be missing or revised; missing dates create warnings rather than silent passes.",
        "Black–Scholes inversion approximates American-style equity options and uses configured rate/dividend assumptions.",
        "End-of-day prices can be stale for illiquid contracts; liquidity filters reduce but do not eliminate this risk.",
        "The current long-call scanner does not model multi-leg spreads, early exits, rolling, taxes, or portfolio margin.",
        "Rankings are decision support and require walk-forward validation before capital deployment.",
    ]:
        add_list_item(doc, item, bullet_id)

    add_heading(doc, "9. Validation and backtesting plan")
    add_body(doc, "Before using the rotation operationally, evaluate it with a point-in-time, walk-forward process. Avoid survivor bias by retaining historical index membership and avoid look-ahead bias by using only information available at each scan timestamp.")
    add_table(doc, ["Measure", "Put rotation", "Call rotation"], [
        ("Primary outcome", "Return on reserved cash; assignment-adjusted P&L", "Return on debit; maximum drawdown"),
        ("Risk", "Tail loss, assignment frequency, sector concentration", "Debit loss rate, IV crush, time decay"),
        ("Execution", "Midpoint-to-fill slippage and spread", "Ask-to-fill slippage and spread"),
        ("Benchmark", "Short-put index / stock acquisition alternative", "QQQ/SPY or stock/call-spread alternative"),
        ("Stability", "Score deciles, market regimes, IV regimes", "Score deciles, trend regimes, IV regimes"),
    ], [1750, 3805, 3805])
    add_heading(doc, "Release gate", level=2)
    for item in [
        "Run at least one year of paper-trading snapshots with immutable daily inputs.",
        "Measure transaction costs, missed fills, assignment, and early exits—not expiration-only theoretical P&L.",
        "Require stable behavior across bullish, sideways, and drawdown regimes.",
        "Document parameter changes and avoid optimizing repeatedly on the same history.",
        "Promote a strategy only after risk limits, monitoring, and rollback rules are defined.",
    ]:
        add_list_item(doc, item, bullet_id)

    doc.add_page_break()
    add_heading(doc, "10. How to explain StockX")
    add_callout(doc, "Thirty-second explanation", "StockX scans the S&P 500 and Nasdaq-100 each day, uses the top gainers to find momentum, and then asks a harder question: is the option actually attractive for the strategy? It ranks put-selling and call-buying candidates differently, chooses a liquid contract, and shows every score and warning so the user can verify the decision.", fill="EAF7F5")
    add_heading(doc, "What StockX is", level=2)
    for item in [
        "A deterministic market and options screening system.",
        "A daily research workflow that separates discovery, qualification, and contract selection.",
        "A transparent scorecard with provider, timestamp, inputs, rationale, and risk warnings.",
        "A foundation for paper trading, backtesting, and future spread strategies.",
    ]:
        add_list_item(doc, item, bullet_id)
    add_heading(doc, "What StockX is not", level=2)
    for item in [
        "A guarantee that top gainers will keep rising.",
        "A recommendation to sell puts on every high-IV stock.",
        "A substitute for earnings, news, portfolio, tax, or suitability review.",
        "A black-box prediction model or autonomous trade-execution system.",
    ]:
        add_list_item(doc, item, bullet_id)

    add_heading(doc, "11. Glossary")
    add_table(doc, ["Term", "Definition"], [
        ("ATM", "At the money; a strike near the current stock price."),
        ("DTE", "Calendar days remaining until option expiration."),
        ("Delta", "Model sensitivity to a $1 stock move; also used as a rough probability proxy."),
        ("Implied volatility", "The volatility consistent with an option's market price under a pricing model."),
        ("IV Rank", "Current IV's location between the minimum and maximum observed IV over the lookback."),
        ("IV Percentile", "Share of historical observations at or below current IV."),
        ("Realized volatility", "Annualized variability estimated from historical stock returns."),
        ("Open interest", "Outstanding contracts for an option series."),
        ("Return on cash", "Put credit divided by strike cash reserved, before costs and assignment effects."),
        ("Relative strength", "Stock return minus the relevant benchmark return over the same period."),
    ], [2050, 7310])

    add_heading(doc, "12. Sources and required reading")
    sources = [
        "Options Industry Council, Cash-Secured Put: https://www.optionseducation.org/strategies/all-strategies/cash-secured-put",
        "The Options Clearing Corporation, Characteristics and Risks of Standardized Options: https://www.theocc.com/company-information/documents-and-archives/publications",
        "S&P Dow Jones Indices, S&P U.S. Indices Methodology: https://www.spglobal.com/spdji/en/methodology/article/sp-us-indices-methodology/",
        "Nasdaq, Nasdaq-100 constituent data: https://api.nasdaq.com/api/quote/list-type/nasdaq100",
        "Massive, Top Market Movers: https://massive.com/docs/rest/stocks/snapshots/top-market-movers",
        "Massive, Options Contract Reference: https://massive.com/docs/rest/options/contracts/all-contracts",
        "Massive, Historical Option Aggregate Bars: https://massive.com/docs/rest/options/aggregates",
        "yfinance project documentation: https://ranaroussi.github.io/yfinance/",
    ]
    for source in sources:
        add_list_item(doc, source, bullet_id)
    add_body(doc, "Options involve risk and are not suitable for all investors. Before buying or selling an option, review the current Characteristics and Risks of Standardized Options and consult appropriately licensed financial, tax, and legal professionals as needed.")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    build()
