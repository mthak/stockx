from __future__ import annotations

from .config import CANDIDATE_DTE, TOP_CANDIDATES
from .indicators import clamp
from .models import MarketSnapshot, OptionsSnapshot, Recommendation, StrategyScore, TechnicalSnapshot


def rank_puts(market: MarketSnapshot, technicals: TechnicalSnapshot, options: OptionsSnapshot, strategy: StrategyScore) -> tuple[Recommendation, ...]:
    today = market.timestamp.date()
    ranked: list[Recommendation] = []
    for contract in options.contracts:
        dte = (contract.expiration - today).days
        if not CANDIDATE_DTE[0] <= dte <= CANDIDATE_DTE[1]:
            continue
        if contract.open_interest < 100 or contract.spread_ratio > 0.2 or contract.bid <= 0:
            continue
        support_buffer = (technicals.support - contract.strike) / market.last_price
        downside_buffer = (market.last_price - contract.strike) / market.last_price
        safety = 25 * clamp(0.45 + downside_buffer * 5 + max(0, support_buffer) * 8)
        liquidity = 10 * clamp(contract.open_interest / 2000) * clamp(1 - contract.spread_ratio)
        return_on_cash = contract.midpoint / contract.strike
        return_score = 10 * clamp(return_on_cash / 0.018)
        contract_score = round(clamp((strategy.total_score * 0.55 + safety + liquidity + return_score) / 100) * 100, 2)
        estimated_pop = round((1 - abs(contract.delta)) * 100, 1)
        rationale = [
            f"Strike is {downside_buffer:.1%} below spot.",
            f"Open interest is {contract.open_interest:,} with a {contract.spread_ratio:.1%} spread.",
            f"Estimated probability of profit is 1 - |delta| ({estimated_pop:.1f}%).",
        ]
        if contract.strike < technicals.support:
            rationale.insert(1, f"Strike is below modeled support at ${technicals.support:.2f}.")
        ranked.append(
            Recommendation(
                expiration=contract.expiration,
                strike=contract.strike,
                premium=contract.midpoint,
                breakeven=round(contract.strike - contract.midpoint, 2),
                delta=contract.delta,
                estimated_probability_of_profit=estimated_pop,
                open_interest=contract.open_interest,
                bid=contract.bid,
                ask=contract.ask,
                score=contract_score,
                rationale=tuple(rationale),
            )
        )
    ranked.sort(key=lambda candidate: (candidate.score, candidate.open_interest), reverse=True)
    return tuple(ranked[:TOP_CANDIDATES])
