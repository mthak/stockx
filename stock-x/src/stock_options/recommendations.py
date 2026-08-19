from __future__ import annotations

from .config import CANDIDATE_DTE, TOP_CANDIDATES
from .indicators import clamp
from .models import MarketSnapshot, OptionsSnapshot, Recommendation, StrategyScore, TechnicalSnapshot

# Minimum raw return (premium / strike) required to surface a contract.
# Contracts below this threshold collect negligible premium relative to the
# capital committed; they are filtered before scoring.
_MIN_RETURN_ON_CASH = 0.003  # 0.3 % of strike (≈ 2.4 % annualised at 45 DTE)

# Annualised-return level that earns the full 10-point return component.
# Normalising by DTE lets weekly and monthly contracts compete on equal footing.
_TARGET_ANNUALISED_RETURN = 0.25  # 25 % annualised


def rank_puts(market: MarketSnapshot, technicals: TechnicalSnapshot, options: OptionsSnapshot, strategy: StrategyScore) -> tuple[Recommendation, ...]:
    today = market.timestamp.date()
    ranked: list[Recommendation] = []
    for contract in options.contracts:
        dte = (contract.expiration - today).days
        if not CANDIDATE_DTE[0] <= dte <= CANDIDATE_DTE[1]:
            continue
        if contract.open_interest < 100 or contract.spread_ratio > 0.2 or contract.bid <= 0:
            continue
        return_on_cash = contract.midpoint / contract.strike
        if return_on_cash < _MIN_RETURN_ON_CASH:
            continue
        support_buffer = (technicals.support - contract.strike) / market.last_price
        downside_buffer = (market.last_price - contract.strike) / market.last_price
        safety = 25 * clamp(0.45 + downside_buffer * 5 + max(0, support_buffer) * 8)
        liquidity = 10 * clamp(contract.open_interest / 2000) * clamp(1 - contract.spread_ratio)
        # Annualised return normalises the premium yield across DTE windows so that a
        # weekly and a monthly contract with the same raw premium/strike ratio are scored
        # the same rather than the weekly appearing identical despite being far superior
        # on a time-adjusted basis.
        annualised_return = return_on_cash * (365 / max(dte, 1))
        return_score = 10 * clamp(annualised_return / _TARGET_ANNUALISED_RETURN)
        contract_score = round(clamp((strategy.total_score * 0.55 + safety + liquidity + return_score) / 100) * 100, 2)
        estimated_pop = round((1 - abs(contract.delta)) * 100, 1)
        rationale = [
            f"Strike is {downside_buffer:.1%} below spot.",
            f"Open interest is {contract.open_interest:,} with a {contract.spread_ratio:.1%} spread.",
            f"Estimated probability of profit is 1 - |delta| ({estimated_pop:.1f}%).",
            f"Annualised return on cash is {annualised_return:.1%}.",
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
                annualized_return=round(annualised_return * 100, 2),
                theta=contract.theta,
            )
        )
    ranked.sort(key=lambda candidate: (candidate.score, candidate.open_interest), reverse=True)
    return tuple(ranked[:TOP_CANDIDATES])
