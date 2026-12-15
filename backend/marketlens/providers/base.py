"""Provider adapter interfaces.

Every external data source sits behind one of these protocols, so a paid vendor or a
read-only broker data API can be added later without touching ingestion or the UI.
A capability with no configured provider is simply switched off in the app (for example
consensus estimates): nothing is ever fabricated to fill the gap.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol, runtime_checkable

import pandas as pd

# Columns of a normalised daily-bar frame (one row per ISIN per exchange per day).
BAR_COLUMNS = [
    "isin", "exchange", "date", "symbol", "series", "open", "high", "low", "close", "last",
    "prev_close", "volume", "turnover", "trades", "deliv_qty", "deliv_pct",
]

# Columns of a normalised fundamentals frame (long format).
FACT_COLUMNS = [
    "isin", "basis", "period_type", "period_end", "line_item", "value", "unit", "months",
    "source", "source_ref", "filed_at", "filed_at_basis", "status",
]


@dataclass
class ProviderInfo:
    key: str
    name: str
    licence: str            # e.g. "official exchange archive", "unofficial aggregator"
    freshness: str          # live | delayed | end-of-day
    capabilities: list[str] = field(default_factory=list)


@runtime_checkable
class PriceProvider(Protocol):
    info: ProviderInfo

    def daily_bars(self, day: date) -> pd.DataFrame | None:
        """All bars for one trading day (BAR_COLUMNS), or None when nothing was published."""


@runtime_checkable
class FundamentalsProvider(Protocol):
    info: ProviderInfo

    def statements(self, isin: str, symbol: str) -> pd.DataFrame:
        """Long-format facts (FACT_COLUMNS) for one company."""


@runtime_checkable
class CorporateEventsProvider(Protocol):
    info: ProviderInfo

    def corporate_actions(self, day: date) -> pd.DataFrame | None: ...


@runtime_checkable
class FlowsProvider(Protocol):
    info: ProviderInfo

    def fii_dii_cash(self, day: date) -> pd.DataFrame | None: ...


@runtime_checkable
class NewsProvider(Protocol):
    info: ProviderInfo

    def headlines(self, query: str) -> list[dict]: ...


@runtime_checkable
class EstimatesProvider(Protocol):
    """Consensus estimates. No default implementation: licensed providers only."""

    info: ProviderInfo

    def consensus(self, isin: str) -> pd.DataFrame: ...


@dataclass
class Registry:
    price: list[PriceProvider] = field(default_factory=list)
    fundamentals: list[FundamentalsProvider] = field(default_factory=list)
    corporate_events: list[CorporateEventsProvider] = field(default_factory=list)
    flows: list[FlowsProvider] = field(default_factory=list)
    news: list[NewsProvider] = field(default_factory=list)
    estimates: EstimatesProvider | None = None   # stays None unless I configure a licensed one

    def describe(self) -> list[dict]:
        out = []
        for capability in ("price", "fundamentals", "corporate_events", "flows", "news"):
            for p in getattr(self, capability):
                out.append({"capability": capability, **p.info.__dict__})
        out.append({
            "capability": "estimates",
            "key": self.estimates.info.key if self.estimates else None,
            "name": self.estimates.info.name if self.estimates else "Not configured",
            "licence": self.estimates.info.licence if self.estimates else "licensed providers only",
            "freshness": "n/a",
            "capabilities": [],
        })
        return out
