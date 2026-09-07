import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const [csvPath, combinedPath, outputPath] = process.argv.slice(2);
const rows = (await fs.readFile(csvPath, "utf8")).trim().split(/\r?\n/).map((line) => line.split(","));
const combined = JSON.parse(await fs.readFile(combinedPath, "utf8"));
const headers = rows[0];
const data = rows.slice(1).map((row) => row.map((value, index) => {
  if (index === 1 || index === 2) return new Date(`${value}T00:00:00`);
  if (index >= 3) return value === "" ? null : Number(value.replaceAll('"', ""));
  return value.replaceAll('"', "");
}));
const lastRow = data.length + 3;
const portfolio = combined.portfolio_tax_planning;
const documents = combined.tax_document_totals;

const workbook = Workbook.create();
const summary = workbook.worksheets.add("Tax and portfolio");
const source = workbook.worksheets.add("Monthly data");
for (const sheet of [summary, source]) sheet.showGridLines = false;
summary.tabColor = "#1F4E78";
source.tabColor = "#D9E2F3";

summary.getRange("A2").values = [["Portfolio and tax planning"]];
summary.getRange("A2").format.font = { name: "Arial", size: 15, bold: true, color: "#17365D" };
summary.getRange("A3:F3").format.borders = { bottom: { style: "thin", color: "#9EADBA" } };
summary.getRange("A5:B5").values = [["Latest statement", portfolio.as_of]];
summary.getRange("A7:B13").values = [
  ["Ending portfolio value", null], ["YTD short-term realized net", null],
  ["YTD long-term realized net", null], ["YTD total realized net", null],
  ["Current unrealized net", null], ["YTD taxable dividend and interest income", null],
  ["YTD margin interest expense", null],
];
summary.getRange("B7:B13").formulas = [
  [`='Monthly data'!E${lastRow}`], [`='Monthly data'!Q${lastRow}`],
  [`='Monthly data'!R${lastRow}`], ["=B8+B9"], [`='Monthly data'!S${lastRow}`],
  [`='Monthly data'!V${lastRow}`], [`='Monthly data'!Y${lastRow}`],
];
summary.getRange("A15:B15").values = [["Other tax documents", "Extracted total"]];
const amountRows = Object.entries(documents.all_extracted_amounts || {});
if (amountRows.length) summary.getRange("A16").write(amountRows);
else summary.getRange("A16:B16").values = [["No tax documents loaded", null]];
const limitationsRow = 18 + Math.max(amountRows.length, 1);
summary.getRange(`A${limitationsRow}`).values = [["Important limitations"]];
const warnings = [...portfolio.warnings, documents.calculation_boundary];
summary.getRange(`A${limitationsRow + 1}`).write(warnings.map((warning) => [warning]));

summary.getRange("A5:B5").format = { fill: "#D9EAF7", font: { name: "Arial", size: 10, bold: true, color: "#17365D" } };
summary.getRange("A15:B15").format = { fill: "#1F4E78", font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" } };
summary.getRange(`A${limitationsRow}:B${limitationsRow}`).format = { fill: "#F4B183", font: { name: "Arial", size: 10, bold: true, color: "#7F2704" } };
summary.getRange("A7:A13").format.font = { name: "Arial", size: 10, color: "#333333" };
summary.getRange(`A2:B${limitationsRow + warnings.length}`).format.verticalAlignment = "center";
summary.getRange(`B7:B${15 + Math.max(amountRows.length, 1)}`).format.numberFormat = '$#,##0.00;[Red]($#,##0.00);-';
summary.getRange(`A${limitationsRow + 1}:A${limitationsRow + warnings.length}`).format = { font: { name: "Arial", size: 10, color: "#7F2704" }, wrapText: true, rowHeight: 30 };
summary.getRange(`A2:B${limitationsRow + warnings.length}`).format.font.name = "Arial";
summary.getRange(`A2:A${limitationsRow + warnings.length}`).format.columnWidth = 62;
summary.getRange(`B2:B${limitationsRow + warnings.length}`).format.columnWidth = 24;

source.getRange("A2").values = [["Source: Schwab monthly brokerage statements listed below. Values are extracted locally."]];
source.getRange("A2").format.font = { name: "Arial", size: 10, italic: true, color: "#666666" };
source.getRange("A3:Z3").values = [headers];
source.getRange(`A4:Z${lastRow}`).values = data;
source.getRange("A3:Z3").format = { fill: "#1F4E78", font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true };
source.getRange(`A4:Z${lastRow}`).format.font = { name: "Arial", size: 10, color: "#222222" };
source.getRange(`B4:C${lastRow}`).format.numberFormat = "mm/dd/yy";
source.getRange(`D4:Z${lastRow}`).format.numberFormat = '$#,##0.00;[Red]($#,##0.00);-';
source.getRange(`Z4:Z${lastRow}`).conditionalFormats.addCustom("=ABS($Z4)>0.02", { fill: "#FCE8E6", font: { color: "#9C0006", bold: true } });
source.freezePanes.freezeRows(3);
source.getRange("A3:Z3").format.rowHeight = 34;
source.getRange(`A2:A${lastRow}`).format.columnWidth = 38;
source.getRange(`B2:C${lastRow}`).format.columnWidth = 13;
source.getRange(`D2:Z${lastRow}`).format.columnWidth = 18;

workbook.recalculate();
console.log((await workbook.inspect({ kind: "table", range: `Tax and portfolio!A2:B${limitationsRow + warnings.length}`, include: "values,formulas", tableMaxRows: 30, tableMaxCols: 2 })).ndjson);
console.log((await workbook.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!", options: { useRegex: true, maxResults: 100 }, summary: "final formula error scan" })).ndjson);
const preview = await workbook.render({ sheetName: "Tax and portfolio", autoCrop: "all", scale: 1, format: "png" });
await fs.writeFile("/private/tmp/portfolio-tax-summary.png", new Uint8Array(await preview.arrayBuffer()));
const sourcePreview = await workbook.render({ sheetName: "Monthly data", autoCrop: "all", scale: 1, format: "png" });
await fs.writeFile("/private/tmp/portfolio-tax-monthly.png", new Uint8Array(await sourcePreview.arrayBuffer()));
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
