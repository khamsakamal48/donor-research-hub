"""Confirmed facts: the only input the engine accepts.

Claude extracts these from raw evidence; a researcher confirms or corrects each one. Every fact
carries `ref` (the facts.fact row id or evidence id it came from) so graph nodes can link back to
the quote. The JSON Schema of `Facts` is what the extraction step asks Claude to fill.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Route = Literal["salaried", "founder", "investor", "partner", "listed_exec", "academic"]
SourceState = Literal["queued", "running", "done", "empty", "needs_login", "failed", "manual", "not_applicable",
                      "waiting", "switched_off"]
LiquidityClass = Literal["LIQUID", "SEMI", "PAPER"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Money(_M):
    amount: Decimal
    currency: str = "INR"          # ISO code, absolute units (not crore): 4200000 USD, 25000000 INR
    ref: str | None = None


class FxRate(_M):
    inr_per_unit: Decimal          # today's rate (methodology: wealth abroad converts at today's FX)
    ref: str | None = None


class Role(_M):
    employer: str
    title: str
    start_year: int
    end_year: int | None = None    # None = current role
    country: str
    annual_comp: Money | None = None   # total annual compensation (base + bonus where known)
    comp_basis: Literal["disclosed", "era_published", "current_published"] = "current_published"
    gap_years: Decimal = Decimal(0)    # gaps / sabbaticals / layoffs inside this span: no accumulation
    partner_class: Literal["mbb_senior", "big4_senior", "ib_md"] | None = None
    base_only: bool = False            # IB MD: comp figure is base only, bonus unknown
    esop_realised: Money | None = None # realised ESOP / RSU value at a listed employer
    ref: str | None = None


class FounderStake(_M):
    company: str
    type: Literal["A", "B", "C", "D"]  # SOP §7.3: A listed, B unicorn, C early/growth, D post-exit
    # Type A
    shares_held: Decimal | None = None
    pledged_shares: Decimal = Decimal(0)
    share_price: Money | None = None
    # Types B / C
    valuation: Money | None = None
    valuation_date: date | None = None
    stake_pct: Decimal | None = None   # 0.12 = 12%
    n_cofounders: int | None = None
    vested_fraction: Decimal = Decimal(1)
    heavy_liquidation_preference: bool = False
    liquidity_event: bool = False      # IPO / acquisition / secondary has happened
    up_to_series_d: bool | None = None
    # Type D
    acquisition_amount: Money | None = None
    incorporated_year: int | None = None
    acquired_year: int | None = None
    valuation_rose_after_acquisition: bool | None = None
    # Common
    tenure_years: Decimal | None = None
    left_company: bool = False
    ref: str | None = None


class Fund(_M):
    name: str
    size: Money
    irr: Decimal                       # 0.262 = 26.2%
    vintage_year: int
    seniority_rank: int | None = None  # position in the fund's senior management (PitchBook Fund Team)
    carry_realised: bool | None = None # override the vintage-age rule when known
    ref: str | None = None


class Investor(_M):
    personal_capacity_later_stage: bool = False   # Annexure 1 indicators confirmed by researcher
    personal_capacity_indicators: list[str] = Field(default_factory=list)
    funds: list[Fund] = Field(default_factory=list)
    ref: str | None = None


class Partner(_M):
    firm_class: Literal["mbb", "big4", "ib", "other"]
    tenure_years: Decimal
    senior_partner_years: Decimal = Decimal(0)
    on_firm_website: bool = False
    ref: str | None = None


class Holding(_M):
    company: str
    shares: Decimal
    price: Money
    promoter: bool = False
    ref: str | None = None


class OtherAsset(_M):
    label: str                         # e.g. "Realised exit proceeds, Acme 2019"
    value: Money
    liquidity: LiquidityClass
    ref: str | None = None


class CrossCheck(_M):
    method: Literal["disclosure", "shareholding", "portfolio", "age_income"]
    label: str
    value: Money | None = None         # disclosure / portfolio
    holdings: list[Holding] = Field(default_factory=list)   # shareholding
    promoter: bool = False
    age: int | None = None             # age_income
    annual_income: Money | None = None
    ref: str | None = None


class Hurun(_M):
    list_name: str                     # "Hurun Global Rich List" / "Hurun India" / ...
    year: int
    net_worth: Money
    ref: str | None = None


class AssetSignal(_M):
    """Immovable property etc. Shown, never banded (SOP §7.1)."""
    label: str
    value: Money | None = None
    ref: str | None = None


class Facts(_M):
    as_of: date
    person_name: str
    routes: list[Route]                # confirmed by the researcher
    fx: dict[str, FxRate] = Field(default_factory=dict)
    roles: list[Role] = Field(default_factory=list)
    founder_stakes: list[FounderStake] = Field(default_factory=list)
    investor: Investor | None = None
    partner: Partner | None = None
    listed_holdings: list[Holding] = Field(default_factory=list)  # not already counted in a founder stake
    other_assets: list[OtherAsset] = Field(default_factory=list)
    hurun: Hurun | None = None
    cross_checks: list[CrossCheck] = Field(default_factory=list)
    source_status: dict[str, SourceState] = Field(default_factory=dict)
    required_sources: list[str] = Field(default_factory=list)
    trajectory_to_band: bool = False   # CoW: below ₹36 Cr but on a path to a band
    hni_signals: list[str] = Field(default_factory=list)  # qualitative signals with no figure
    red_flags: list[str] = Field(default_factory=list)    # researcher-noted SOP red flags
    asset_signals: list[AssetSignal] = Field(default_factory=list)
