import pdfplumber
import pandas as pd
from pathlib import Path

rows=[]
for pdf in Path("statements").glob("*.pdf"):
    print("Reading",pdf.name)
    with pdfplumber.open(pdf) as doc:
        for pageno,page in enumerate(doc.pages,1):
            txt=page.extract_text() or ""
            for line in txt.splitlines():
                rows.append({"statement":pdf.name,"page":pageno,"text":line.strip()})
pd.DataFrame(rows).to_excel("output/raw_lines.xlsx",index=False)
print("Done")
