"""Risk-gated paper trading coordinator with paper-only component checks."""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite
from typing import Mapping, Sequence

from trading_system.config import RiskConfig
from trading_system.domain import ExecutionResult, OrderRequest, Side, Signal
from trading_system.execution.base import ExecutionAdapter
from trading_system.execution.fill_manager import Fill, OrderState, OrderStatus
from trading_system.journal import TradeJournal
from trading_system.portfolio import PaperPortfolio
from trading_system.portfolio_exposure import ExposurePosition, PortfolioExposureGuard
from trading_system.protections import ProtectionConfig, stoploss_cooldown
from trading_system.risk import RiskGate, RiskSnapshot
from trading_system.risk_sizing import risk_to_quantity


@dataclass(frozen=True)
class CandidateResult:
    signal: Signal
    approved: bool
    reason: str
    order: OrderRequest | None = None
    execution: ExecutionResult | None = None
    order_state: OrderState | None = None


class PaperTradingCoordinator:
    """Coordinates signal -> risk gate -> exposure gate -> simulated fill -> journal."""

    def __init__(
        self,
        executor: ExecutionAdapter,
        journal: TradeJournal | None = None,
        risk_config: RiskConfig | None = None,
        risk_gate: RiskGate | None = None,
        portfolio: PaperPortfolio | None = None,
        exposure_guard: PortfolioExposureGuard | None = None,
        protection_config: ProtectionConfig | None = None,
    ) -> None:
        self.executor = executor
        self.journal = journal
        self.risk_config = risk_config or RiskConfig()
        self.risk_gate = risk_gate or RiskGate(self.risk_config)
        self.portfolio = portfolio
        self.exposure_guard = exposure_guard or PortfolioExposureGuard(max_fraction=0.30)
        self.protection_config = protection_config or ProtectionConfig()

    def process(
        self,
        signals: Sequence[Signal],
        reference_prices: dict[str, float],
        snapshot: RiskSnapshot,
        correlations: Mapping[tuple[str, str], float] | None = None,
    ) -> list[CandidateResult]:
        """Process candidates; unknown asset correlations are conservatively clustered."""
        results: list[CandidateResult] = []
        current_snapshot = snapshot

        for signal in signals:
            reference_price = reference_prices.get(signal.symbol)
            if reference_price is None or not isfinite(reference_price) or reference_price <= 0:
                results.append(CandidateResult(signal, False, "missing or invalid reference price"))
                continue

            if signal.side is Side.BUY:
                valid_levels = signal.stop_loss < reference_price < signal.take_profit
            else:
                valid_levels = signal.take_profit < reference_price < signal.stop_loss
            if not valid_levels:
                results.append(CandidateResult(
                    signal, False, "stop-loss and take-profit must bracket price in trade direction"
                ))
                continue

            if self.portfolio is not None:
                cooldown = stoploss_cooldown(
                    self.portfolio.closed_trades(),
                    signal.created_at,
                    self.protection_config,
                    symbol=signal.symbol,
                )
                if cooldown.blocked:
                    results.append(CandidateResult(
                        signal, False,
                        f"stop-loss cooldown active until {cooldown.locked_until}: {cooldown.reason}",
                    ))
                    continue

            decision = self.risk_gate.evaluate(signal, current_snapshot)
            if not decision.approved:
                results.append(CandidateResult(signal, False, decision.reason))
                continue

            sized = risk_to_quantity(
                equity=current_snapshot.equity,
                risk_fraction=min(self.risk_config.risk_per_trade, self.risk_config.hard_risk_cap),
                entry_price=reference_price,
                stop_price=signal.stop_loss,
                side=signal.side,
                fee_rate=0.001,
                available_capital=current_snapshot.equity * self.risk_config.max_leverage,
            )
            quantity = sized.quantity
            if not isfinite(quantity) or quantity <= 0:
                results.append(CandidateResult(signal, False, "calculated order quantity is invalid"))
                continue

            order = OrderRequest(signal.symbol, signal.side, quantity, reference_price)

            # If historical correlations are unavailable, assume all open assets
            # are correlated. This is deliberately conservative, not a claim that
            # their true correlation is 1.0.
            positions = []
            corr_map = dict(correlations or {})
            if self.portfolio is not None:
                for position in self.portfolio.open_positions():
                    positions.append(ExposurePosition(
                        position.symbol,
                        position.quantity * position.entry_price *
                        (1.0 if position.side is Side.BUY else -1.0),
                    ))
                    if position.symbol != signal.symbol and (
                        (signal.symbol, position.symbol) not in corr_map and
                        (position.symbol, signal.symbol) not in corr_map
                    ):
                        corr_map[(signal.symbol, position.symbol)] = 1.0
            exposure = self.exposure_guard.evaluate(
                equity=current_snapshot.equity,
                candidate=ExposurePosition(
                    signal.symbol,
                    quantity * reference_price * (1.0 if signal.side is Side.BUY else -1.0),
                ),
                positions=positions,
                correlations=corr_map,
            )
            if not exposure.accepted:
                results.append(CandidateResult(
                    signal, False,
                    f"portfolio exposure blocked: {exposure.reason} "
                    f"({exposure.projected_fraction:.1%} of equity)",
                    order=order,
                ))
                continue

            execution = self.executor.execute(order)
            if not execution.simulated:
                raise RuntimeError("paper coordinator rejected a non-simulated execution result")

            # Track every simulated order through the extracted lifecycle manager.
            order_state = OrderState(execution.order_id, order.quantity)
            if execution.filled_quantity > 0:
                order_state = order_state.apply_fill(Fill(
                    execution.filled_quantity, execution.average_price, execution.fee_paid
                ))
            elif execution.status == "rejected":
                order_state = order_state.reject()

            if execution.status != "filled" or execution.filled_quantity <= 0:
                results.append(CandidateResult(
                    signal, False, f"paper execution did not fill: {execution.status}",
                    order=order, execution=execution, order_state=order_state,
                ))
                continue
            if order_state.status is not OrderStatus.FILLED:
                results.append(CandidateResult(
                    signal, False, "fill lifecycle did not confirm a complete fill",
                    order=order, execution=execution, order_state=order_state,
                ))
                continue

            if self.portfolio is not None:
                self.portfolio.open_position(
                    order, execution, signal.created_at, signal.stop_loss, signal.take_profit
                )
            if self.journal is not None:
                self.journal.record(order, execution, entry_time=signal.created_at)

            results.append(CandidateResult(
                signal, True, "approved and filled in paper mode",
                order=order, execution=execution, order_state=order_state,
            ))
            current_snapshot = replace(
                current_snapshot, open_positions=current_snapshot.open_positions + 1
            )

        return results
