import pandas as pd
df=pd.read_excel("output/raw_lines.xlsx")
def c(s):
    s=str(s).upper()
    if "MARGIN INTEREST" in s: return "Margin Interest"
    if "DIVIDEND" in s: return "Dividend"
    if "INTEREST" in s: return "Interest"
    if "WITHDRAW" in s or "TRANSFER TO" in s: return "Withdrawal"
    if "ACH" in s or "WIRE" in s or "TRANSFER FROM" in s: return "Deposit"
    if "BUY" in s: return "Buy"
    if "SELL" in s: return "Sell"
    if "ASSIGN" in s: return "Assignment"
    if "EXERCISE" in s: return "Exercise"
    return "Other"
df["category"]=df.text.map(c)
df.to_excel("output/classified.xlsx",index=False)
