import pandas as pd,re
df=pd.read_excel("output/classified.xlsx")
pat=re.compile(r"-?\$?[\d,]+\.\d{2}")
vals=[]
for t in df.text.astype(str):
    m=pat.findall(t)
    vals.append(float(m[-1].replace("$","").replace(",","")) if m else None)
df["amount"]=vals
print(df.groupby("category")["amount"].sum())
df.to_excel("output/ledger.xlsx",index=False)
