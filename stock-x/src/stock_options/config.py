PUT_WEIGHTS = {
    "trend": 15,
    "rsi": 10,
    "support": 20,
    "iv_rank": 15,
    "atr_expected_move": 10,
    "bollinger": 5,
    "relative_volume": 5,
    "put_open_interest": 10,
    "macd": 5,
    "options_flow": 5,
}

SUPPORTED_SYMBOLS = ("AAPL", "QQQ", "NVDA", "MSFT", "SPY")
CANDIDATE_DTE = (20, 45)
TOP_CANDIDATES = 3


def rating_for(score: float) -> str:
    if score >= 85:
        return "EXCELLENT"
    if score >= 75:
        return "GOOD"
    if score >= 65:
        return "ACCEPTABLE"
    if score >= 50:
        return "WEAK"
    return "AVOID"

