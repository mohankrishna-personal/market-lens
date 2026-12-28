"""Our own reader for the XBRL instance files Indian companies file with the exchanges.

Covers the results formats (general Ind-AS, banking, NBFC, and the "integrated filing" used
from 2025) and the shareholding pattern. It reads the instance document only: every fact is
an element with a context, so no taxonomy download is needed and nothing here touches the
network. Parsers take bytes and return plain data, so they are tested offline against the
real files in fixtures/nse/xbrl.

Things the real files taught us (each is covered by a test):
* the taxonomy namespace changes by year, so elements are matched by local name;
* the dates inside a <context> can be wrong (the year-to-date context sometimes carries the
  quarter's dates): the period is taken from the DateOfStartOfReportingPeriod /
  DateOfEndOfReportingPeriod facts of that context instead;
* amounts are in rupees whatever the "level of rounding" says; they are stored in Rs crore;
* template rows a company does not use are filed as 0, so a statement is only accepted when
  its total is present (a balance sheet needs total assets, a cash flow needs some movement);
* the lines for the owners' and the minority's share of profit sometimes hold the split of comprehensive income:
  they are checked against the total profit and the EPS of the same filing (calc/consistency.py).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date

from ..calc.consistency import ProfitLines, owners_profit

PARSER_VERSION = 3
# Files read by this version or a later one need no second reading. Version 3 only added the check of the owners' share
# of profit; the few files it concerns are read again by ingest/profit_check.py.
STILL_GOOD = 2

XI = "{http://www.xbrl.org/2003/instance}"
XDI = "{http://xbrl.org/2006/xbrldi}"
CRORE = 1e7


class XbrlError(ValueError):
    """The file cannot be used; the message says why (shown in the quarantine list)."""


class XbrlUnsupported(XbrlError):
    """Nothing is wrong with the file; it is a format we do not read yet (recorded, not quarantined)."""


# ----------------------------------------------------------------------------- reading

@dataclass
class Context:
    id: str
    start: date | None
    end: date | None
    instant: date | None
    dims: list[tuple[str, str]]


@dataclass
class Instance:
    contexts: dict[str, Context]
    facts: dict[str, dict[str, list[str]]]        # context id -> element local name -> values (document order)

    def text(self, ctx: str, name: str) -> str | None:
        vals = self.facts.get(ctx, {}).get(name)
        return vals[0] if vals else None

    def number(self, ctx: str, name: str, which: int = 0) -> float | None:
        vals = self.facts.get(ctx, {}).get(name)
        if not vals:
            return None
        return _to_float(vals[which] if abs(which) < len(vals) or which < 0 and len(vals) >= -which else vals[0])

    def any_text(self, name: str) -> str | None:
        for facts in self.facts.values():
            if name in facts and facts[name][0]:
                return facts[name][0]
        return None


def _first(facts: dict[str, list[str]], *names: str) -> str | None:
    """The first value filed under any of `names` in one context."""
    for name in names:
        vals = facts.get(name)
        if vals:
            return vals[0]
    return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _to_float(text: str | None) -> float | None:
    if text is None:
        return None
    t = text.strip().replace(",", "")
    if not t or t in ("-", "NA", "N.A.", "nil", "Nil"):
        return None
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v == v and abs(v) != float("inf") else None


def _to_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


def read_instance(data: bytes) -> Instance:
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise XbrlError("the file declares a DTD or entities, which filings never need; refused")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise XbrlError(f"not well-formed XML: {exc}") from exc
    if _local(root.tag) != "xbrl":
        raise XbrlError("not an XBRL instance document")
    contexts: dict[str, Context] = {}
    for c in root.iter(XI + "context"):
        per = c.find(XI + "period")
        if per is None:
            continue
        dims = [((m.get("dimension") or "").split(":")[-1], (m.text or "").strip().split(":")[-1])
                for m in c.iter(XDI + "explicitMember")]
        dims += [((m.get("dimension") or "").split(":")[-1], "".join(m.itertext()).strip())
                 for m in c.iter(XDI + "typedMember")]
        cid = c.get("id") or ""
        contexts[cid] = Context(cid, _to_date(per.findtext(XI + "startDate")), _to_date(per.findtext(XI + "endDate")),
                                _to_date(per.findtext(XI + "instant")), dims)
    facts: dict[str, dict[str, list[str]]] = {}
    for el in root:
        if el.tag.startswith(XI) or "linkbase" in el.tag:
            continue
        ctx = el.get("contextRef")
        if not ctx:
            continue
        facts.setdefault(ctx, {}).setdefault(_local(el.tag), []).append((el.text or "").strip())
    if not facts:
        raise XbrlError("the document holds no facts")
    return Instance(contexts, facts)


# ----------------------------------------------------------------------------- results

@dataclass
class Period:
    period_type: str                 # Q | A
    start: date
    end: date
    months: int
    items: dict[str, float] = field(default_factory=dict)       # canonical line item -> value (Rs crore unless per-share/%)
    details: list[tuple[str, str, float]] = field(default_factory=list)   # (dimension, member, value in Rs crore)
    worked_out: set[str] = field(default_factory=set)            # items not on their own line: worked out from the filing's others


@dataclass
class ResultsFiling:
    kind: str                        # general | bank | nbfc
    basis: str                       # C | S
    symbol: str | None
    isin: str | None
    name: str | None
    audited: str | None
    rounding: str | None
    periods: list[Period] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)            # what was left out by design (half-year columns...)
    problems: list[str] = field(default_factory=list)           # what was held back or corrected because it looks wrong
    board_meeting: date | None = None

    def period(self, period_type: str, end: date | None = None) -> Period | None:
        for p in self.periods:
            if p.period_type == period_type and (end is None or p.end == end):
                return p
        return None


UNITS = {"eps_basic": "INR", "eps_diluted": "INR", "face_value": "INR", "shares_outstanding": "COUNT",
         "gnpa_pct": "PCT", "nnpa_pct": "PCT", "car_pct": "PCT", "cet1_pct": "PCT", "casa_pct": "PCT"}


def unit_of(item: str) -> str:
    return UNITS.get(item, "INR_CR")


def months_between(start: date, end: date) -> int:
    return round(((end - start).days + 1) / 30.4375)


def detect_kind(inst: Instance, hint: str | None = None) -> str:
    names: set[str] = set()
    for facts in inst.facts.values():
        names.update(facts)
    if "InterestExpended" in names or "NameOfBank" in names or (inst.any_text("ResultType") or "").lower().startswith("bank"):
        return "bank"
    if names & {"ImpairmentOnFinancialInstruments", "FinanicalAssets", "FinancialAssets", "NetGainOnFairValueChanges",
                "FeesAndCommissionIncome", "DebtSecurities"}:
        return "nbfc"
    if names & {"PremiumEarnedNet", "GrossPremiumsWritten", "NetPremiumIncome", "IncomeFromInvestmentsNet"} and "RevenueFromOperations" not in names:
        return "insurance"
    up = (hint or "").upper()
    if "BANK" in up:
        return "bank"
    if "NBFC" in up:
        return "nbfc"
    return "general"


def _sum(*values: float | None) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def _cr(v: float | None) -> float | None:
    return None if v is None else v / CRORE


def _pct(v: float | None, check: float | None = None) -> float | None:
    """Ratios are filed as fractions (0.0124 for 1.24%). When an amount lets us check, the
    scale closest to it wins, so a figure typed as a percentage is not multiplied again."""
    if v is None:
        return None
    as_fraction = v * 100.0
    if check is not None and check > 0:
        return as_fraction if abs(as_fraction - check) <= abs(v - check) else v
    return as_fraction if abs(v) <= 1.0 else v


def _either(g, *names: str) -> float | None:
    for name in names:
        v = g(name)
        if v is not None:
            return v
    return None


def _pl_general(g) -> dict[str, float | None]:
    expenses, finance = g("Expenses"), g("FinanceCosts")
    dep = _either(g, "DepreciationDepletionAndAmortisationExpense", "DepreciationAndAmortisationExpense")
    revenue = g("RevenueFromOperations")
    operating = None
    if expenses is not None and revenue is not None:
        operating = expenses - (finance or 0.0) - (dep or 0.0)
    owners = _either(g, "ProfitOrLossAttributableToOwnersOfParent",
                     "NetProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates",
                     "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates")
    total = _either(g, "ProfitLossForPeriod", "ProfitLossForThePeriod")
    pat = owners if owners not in (None, 0.0) or total in (None, 0.0) else total
    if pat is None:
        pat = total
    return {
        "revenue": revenue, "other_income": g("OtherIncome"),
        "raw_material_cost": g("CostOfMaterialsConsumed"), "purchases_stock_in_trade": g("PurchasesOfStockInTrade"),
        "change_in_inventory": g("ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade"),
        "employee_cost": g("EmployeeBenefitExpense"), "other_expenses": g("OtherExpenses"),
        "total_expenses": operating, "interest": finance, "depreciation": dep,
        "exceptional_items": _either(g, "ExceptionalItemsBeforeTax", "ExceptionalItems"), "pbt": g("ProfitBeforeTax"),
        "tax": g("TaxExpense"),
        "pat": pat, "pat_total": total, "minority_pat": g("ProfitOrLossAttributableToNonControllingInterests"),
        "associates_share": g("ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod"),
    }


def _pl_bank(g) -> dict[str, float | None]:
    after_minority = g("ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates")
    total = g("ProfitLossForThePeriod")
    pat = after_minority if after_minority not in (None, 0.0) or total in (None, 0.0) else total
    return {
        "interest_earned": g("InterestEarned"), "interest_expended": g("InterestExpended"),
        "other_income": g("OtherIncome"), "operating_expenses": g("OperatingExpenses"),
        "employee_cost": g("EmployeesCost"), "provisions": g("ProvisionsOtherThanTaxAndContingencies"),
        "exceptional_items": g("ExceptionalItems"), "pbt": g("ProfitLossFromOrdinaryActivitiesBeforeTax"),
        "tax": g("TaxExpense"), "pat": pat if pat is not None else total, "pat_total": total,
        "minority_pat": g("ProfitLossOfMinorityInterest"),
        "associates_share": g("ShareOfProfitLossOfAssociates"),
    }


def _pl_nbfc(g) -> dict[str, float | None]:
    expenses, finance = g("Expenses"), g("FinanceCosts")
    impairment = g("ImpairmentOnFinancialInstruments")
    income, interest_income = g("Income"), g("InterestEarned")
    if interest_income is None:
        interest_income = g("InterestIncome")
    other = None if income is None or interest_income is None else income - interest_income
    opex = None if expenses is None or finance is None else expenses - finance - (impairment or 0.0)
    owners, total = g("ProfitOrLossAttributableToOwnersOfParent"), g("ProfitLossForPeriod")
    pat = owners if owners not in (None, 0.0) or total in (None, 0.0) else total
    return {
        "revenue": g("RevenueFromOperations"), "interest_earned": interest_income, "interest_expended": finance,
        "interest": finance, "other_income": other, "operating_expenses": opex,
        "employee_cost": g("EmployeeBenefitExpense"), "depreciation": g("DepreciationDepletionAndAmortisationExpense"),
        "provisions": impairment, "exceptional_items": g("ExceptionalItemsBeforeTax"), "pbt": g("ProfitBeforeTax"),
        "tax": g("TaxExpense"), "pat": pat if pat is not None else total, "pat_total": total,
        "minority_pat": g("ProfitOrLossAttributableToNonControllingInterests"),
        "associates_share": g("ShareOfProfitLossOfAssociatesAndJointVenturesAccountedForUsingEquityMethod"),
    }


def _bs_general(g) -> dict[str, float | None]:
    assets, total = g("Assets"), g("EquityAndLiabilities")
    if not assets or not total:
        return {}
    owners = g("EquityAttributableToOwnersOfParent")
    capital, other_equity = g("EquityShareCapital"), g("OtherEquity")
    equity = owners if owners not in (None, 0.0) else _sum(capital, other_equity)
    minority = g("NonControllingInterest")
    borrowings = _sum(g("BorrowingsNoncurrent"), g("BorrowingsCurrent"))
    net_block = _sum(g("PropertyPlantAndEquipment"), g("InvestmentProperty"), g("Goodwill"), g("OtherIntangibleAssets"))
    cwip = _sum(g("CapitalWorkInProgress"), g("IntangibleAssetsUnderDevelopment"))
    investments = _sum(g("NoncurrentInvestments"), g("CurrentInvestments"), g("InvestmentsAccountedForUsingEquityMethod"))
    other_liabilities = None
    if equity is not None:
        other_liabilities = total - equity - (minority or 0.0) - (borrowings or 0.0)
    other_assets = assets - (net_block or 0.0) - (cwip or 0.0) - (investments or 0.0)
    return {
        "equity_capital": capital, "reserves": other_equity, "equity": equity, "minority_interest": minority,
        "borrowings": borrowings, "other_liabilities": other_liabilities,
        "payables": _sum(g("TradePayablesCurrent"), g("TradePayablesNoncurrent")),
        "current_liabilities": g("CurrentLiabilities"), "total_liabilities": total,
        "net_block": net_block, "cwip": cwip, "investments": investments, "other_assets": other_assets,
        "receivables": _sum(g("TradeReceivablesCurrent"), g("TradeReceivablesNoncurrent")),
        "inventory": g("Inventories"),
        "cash": _sum(g("CashAndCashEquivalents"), g("BankBalanceOtherThanCashAndCashEquivalents")),
        "current_assets": g("CurrentAssets"), "total_assets": assets,
    }


def _bs_bank(g) -> dict[str, float | None]:
    assets, total = g("Assets"), g("CapitalAndLiabilities")
    if not assets or not total:
        return {}
    capital, reserves = g("Capital"), g("ReservesAndSurplus")
    return {
        "equity_capital": capital, "reserves": reserves, "equity": _sum(capital, reserves),
        "minority_interest": g("MinorityInterest"), "deposits": g("Deposits"), "borrowings": g("Borrowings"),
        "other_liabilities": g("OtherLiabilitiesAndProvisions"), "total_liabilities": total,
        "cash": _sum(g("CashAndBalancesWithReserveBankOfIndia"), g("BalancesWithBanksAndMoneyAtCallAndShortNotice")),
        "investments": g("Investments"), "advances": g("Advances"), "net_block": g("FixedAssets"),
        "other_assets": g("OtherAssets"), "total_assets": assets,
    }


def _bs_nbfc(g) -> dict[str, float | None]:
    assets, total = g("Assets"), g("EquityAndLiabilities")
    if not assets or not total:
        return {}
    capital, other_equity = g("EquityShareCapital"), g("OtherEquity")
    owners = g("EquityAttributableToOwnersOfParent")
    equity = owners if owners not in (None, 0.0) else _sum(capital, other_equity)
    minority = g("NonControllingInterest")
    borrowings = _sum(g("DebtSecurities"), g("Borrowings"), g("SubordinatedLiabilities"))
    deposits = g("Deposits")
    net_block = _sum(g("PropertyPlantAndEquipment"), g("InvestmentProperty"), g("Goodwill"), g("OtherIntangibleAssets"))
    cash = _sum(g("CashAndCashEquivalents"), g("BankBalanceOtherThanCashAndCashEquivalents"))
    investments, loans = g("Investments"), g("Loans")
    other_liabilities = None
    if equity is not None:
        other_liabilities = total - equity - (minority or 0.0) - (borrowings or 0.0) - (deposits or 0.0)
    other_assets = assets - (net_block or 0.0) - (cash or 0.0) - (investments or 0.0) - (loans or 0.0)
    return {
        "equity_capital": capital, "reserves": other_equity, "equity": equity, "minority_interest": minority,
        "deposits": deposits, "borrowings": borrowings, "other_liabilities": other_liabilities,
        "total_liabilities": total, "advances": loans, "investments": investments, "cash": cash,
        "net_block": net_block, "other_assets": other_assets, "receivables": g("TradeReceivables"),
        "total_assets": assets,
    }


def _cash_flow(g) -> dict[str, float | None]:
    cfo, cfi, cff = (g("CashFlowsFromUsedInOperatingActivities"), g("CashFlowsFromUsedInInvestingActivities"),
                     g("CashFlowsFromUsedInFinancingActivities"))
    if not any(v not in (None, 0.0) for v in (cfo, cfi, cff)):
        return {}
    capex = _sum(g("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
                 g("PurchaseOfTangibleAssetsClassifiedAsInvestingActivities"),
                 g("PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities"),
                 g("PurchaseOfIntangibleAssetsUnderDevelopment"),
                 g("PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities"))
    if not capex:
        capex = None                 # an unused template row, not a statement that nothing was spent
    return {"cfo": cfo, "cfi": cfi, "cff": cff, "net_cash_flow": g("IncreaseDecreaseInCashAndCashEquivalents"),
            "capex": capex, "dividends_paid": g("DividendsPaidClassifiedAsFinancingActivities")}


DETAIL_VALUES = {
    "SegmentRevenue": "segment_revenue", "SegmentProfitLossBeforeTaxAndFinanceCosts": "segment_result",
    "SegmentAssets": "segment_assets", "SegmentLiabilities": "segment_liabilities",
    "OtherExpenses": "other_expenses", "OtherOperatingExpenses": "other_expenses",
    "OtherRevenueFromOperations": "other_operating_revenue",
}
_PER_SHARE = [("eps_basic", ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
                             "BasicEarningsPerShareAfterExtraordinaryItems", "BasicEarningsLossPerShareFromContinuingOperations")),
              ("eps_diluted", ("DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations",
                               "DilutedEarningsPerShareAfterExtraordinaryItems", "DilutedEarningsLossPerShareFromContinuingOperations"))]


def parse_results(data: bytes, hint: str | None = None) -> ResultsFiling:
    """Read one results filing. `hint` is the file name (its prefix names the format)."""
    inst = read_instance(data)
    kind = detect_kind(inst, hint)
    if kind == "insurance":
        raise XbrlUnsupported("insurance-format results are not mapped yet")
    nature = (inst.any_text("NatureOfReportStandaloneConsolidated") or "").strip().lower()
    if nature.startswith("consol"):
        basis = "C"
    elif nature.startswith("stand") or nature.startswith("non"):
        basis = "S"
    else:
        raise XbrlError("the filing does not say whether it is standalone or consolidated")
    filing = ResultsFiling(
        kind=kind, basis=basis, symbol=inst.any_text("Symbol"), isin=inst.any_text("ISIN"),
        name=inst.any_text("NameOfTheCompany") or inst.any_text("NameOfBank"),
        audited=inst.any_text("WhetherResultsAreAuditedOrUnaudited"),
        rounding=inst.any_text("LevelOfRoundingUsedInFinancialStatements") or inst.any_text("LevelOfRounding"),
        board_meeting=_to_date(inst.any_text("DateOfBoardMeetingWhenFinancialResultsWereApproved")),
    )
    pl_map = {"general": _pl_general, "bank": _pl_bank, "nbfc": _pl_nbfc}[kind]
    bs_map = {"general": _bs_general, "bank": _bs_bank, "nbfc": _bs_nbfc}[kind]
    # Results filed under the old accounting standards use a different balance-sheet layout: only their
    # profit and loss statement is read.
    old_gaap = kind == "general" and ((hint or "").upper().startswith("NONINDAS") or any(
        "ProfitBeforeExtraordinaryItemsAndTax" in f for f in inst.facts.values()))

    # Plain (no-dimension) duration contexts that carry a P&L: the quarter and the year to date.
    # (Older files reference these contexts without always defining them, so the facts are the guide.)
    fy_start = _to_date(inst.any_text("DateOfStartOfFinancialYear"))
    fy_end = _to_date(inst.any_text("DateOfEndOfFinancialYear"))
    yearly = (inst.any_text("ReportingQuarter") or "").strip().lower() in ("yearly", "annual", "fourth quarter")

    def sibling_dates(prefix: str) -> tuple[date | None, date | None]:
        """Dates from a defined dimensional context of the same column (older files define only those)."""
        for other, c in inst.contexts.items():
            if c.dims and other.startswith(prefix) and c.start and c.end and other in inst.facts:
                return c.start, c.end
        return None, None

    plain: list[tuple[str, date, date]] = []
    for cid, facts in inst.facts.items():
        ctx = inst.contexts.get(cid)
        if ctx is not None and (ctx.dims or ctx.instant is not None):
            continue
        if ctx is None and not cid.endswith("D"):
            continue
        prefix = cid[:-1] if cid.endswith("D") else cid
        sib_start, sib_end = sibling_dates("One")            # the quarter column's contexts carry reliable dates
        start = _to_date(_first(facts, "DateOfStartOfReportingPeriod"))
        end = _to_date(_first(facts, "DateOfEndOfReportingPeriod")) or (ctx.end if ctx else None) or sib_end
        if end is None and yearly:
            end = fy_end
        if start is None:
            # "Four" is the year-to-date column: it starts with the financial year. Its own context dates
            # are not trusted (real files repeat the quarter's dates there).
            start = fy_start if prefix == "Four" else ((ctx.start if ctx else None) or (sib_start if prefix == "One" else None))
        if start is None or end is None or end <= start:
            continue
        has_pl = any(k in facts for k in ("RevenueFromOperations", "InterestEarned", "Income", "ProfitBeforeTax",
                                          "ProfitLossFromOrdinaryActivitiesBeforeTax"))
        if has_pl:
            plain.append((cid, start, end))
    if not plain:
        raise XbrlError("no reporting period with a profit and loss statement was found")

    balance_names = ("Assets", "EquityAndLiabilities", "CapitalAndLiabilities")

    def balance_context(prefix: str, end: date) -> str | None:
        """The no-dimension instant context holding the balance sheet at `end`."""
        for bid, facts in inst.facts.items():
            if not any(k in facts for k in balance_names):
                continue
            ctx = inst.contexts.get(bid)
            if ctx is None:
                if bid == prefix + "I":
                    return bid
            elif not ctx.dims and ctx.instant == end:
                return bid
        return None

    seen: set[tuple[str, date]] = set()
    for cid, start, end in plain:
        months = months_between(start, end)
        if months == 3:
            ptype = "Q"
        elif months == 12:
            ptype = "A"
        else:
            filing.skipped.append(f"{months}-month period {start} to {end} (only quarters and full years are stored)")
            continue
        if (ptype, end) in seen:
            continue
        seen.add((ptype, end))
        prefix = cid[:-1] if cid.endswith("D") else cid
        if kind == "general" and old_gaap:
            pass                                   # profit and loss only: see below

        def g(name: str, _cid: str = cid) -> float | None:
            return inst.number(_cid, name)

        raw: dict[str, float | None] = dict(pl_map(g))
        items: dict[str, float] = {k: v / CRORE for k, v in raw.items() if v is not None}

        capital, face = g("PaidUpValueOfEquityShareCapital"), g("FaceValueOfEquityShareCapital")
        if capital and face and face > 0:
            shares = capital / face
            if shares < 1000:
                raise XbrlError("amounts look unscaled (paid-up capital divided by face value gives fewer than "
                                "1,000 shares); the filing is held for review rather than guessed at")
            items["equity_capital"] = capital / CRORE
            items["face_value"] = face
            items["shares_outstanding"] = shares
        for key, names in _PER_SHARE:
            for nm in names:
                v = g(nm)
                if v is not None:
                    items[key] = v
                    break

        # Balance sheet: the instant context at this period's end date.
        bs_ctx = None if old_gaap else (balance_context(prefix, end) or balance_context("One", end))
        if bs_ctx is not None:
            def b(name: str, _cid: str = bs_ctx) -> float | None:
                return inst.number(_cid, name)

            items.update({k: v / CRORE for k, v in bs_map(b).items() if v is not None})
        if kind == "bank":
            gnpa, nnpa, adv = g("GrossNonPerformingAssets"), g("NonPerformingAssets"), items.get("advances")
            if gnpa is not None:
                items["gnpa"] = gnpa / CRORE
            if nnpa is not None:
                items["nnpa"] = nnpa / CRORE
            check_g = gnpa / CRORE / adv * 100 if gnpa and adv else None
            check_n = nnpa / CRORE / adv * 100 if nnpa and adv else None
            for key, name, check in (("gnpa_pct", "PercentageOfGrossNpa", check_g), ("nnpa_pct", "PercentageOfNpa", check_n),
                                     ("cet1_pct", "CET1Ratio", None), ("car_pct", "CapitalAdequacyRatio", None)):
                v = _pct(g(name), check)
                if v is not None and v > 0:
                    items[key] = v
        # Cash flow is filed for the year to date; only a full year is a usable annual statement.
        if ptype == "A":
            items.update({k: v / CRORE for k, v in _cash_flow(g).items() if v is not None})

        worked_out = set() if kind == "bank" else _check_owners_profit(
            g, items, period_name(ptype, end), filing.problems)
        pat_cr, eps, n_shares = items.get("pat"), items.get("eps_basic"), items.get("shares_outstanding")
        if pat_cr is not None and eps and n_shares and abs(eps) >= 0.01 and abs(pat_cr) > 0:
            implied = pat_cr * CRORE / n_shares
            ratio = implied / eps
            if not (0.05 <= ratio <= 20):
                filing.problems.append(
                    f"{period_name(ptype, end)}: net profit of Rs {pat_cr:,.4f} crore does not agree with "
                    f"the EPS of {eps} reported in the same filing (profit / shares gives {implied:,.2f}); the period is held back")
                continue
        period = Period(ptype, start, end, months, items, worked_out=worked_out)
        period.details = _details(inst, prefix)
        filing.periods.append(period)

    if not filing.periods:
        if not filing.problems:
            # A separate half-year (or nine-month) report: nothing is wrong with it, it just holds no period we store.
            raise XbrlUnsupported("the filing covers no full quarter or full year: " + "; ".join(filing.skipped))
        raise XbrlError("the filing has no usable full quarter or full year: " + "; ".join(filing.problems + filing.skipped))
    # A year-end filing reports the balance sheet once; the quarter ending that day shares it (already attached
    # above through the instant context), and segment assets filed against the quarter also describe the year end.
    return filing


def period_name(period_type: str, end: date) -> str:
    """How `problems` names a period."""
    return f"{'year' if period_type == 'A' else 'quarter'} to {end}"


def _check_owners_profit(g, items: dict[str, float], period: str, problems: list[str]) -> set[str]:
    """Correct `items` when the line for the owners' share of profit holds something else, and say so in `problems`.
    Returns the items that were worked out. Banks file other lines (and their total leaves out associates)."""
    owners, total, shares = _cr(g("ProfitOrLossAttributableToOwnersOfParent")), items.get("pat_total"), items.get("shares_outstanding")
    if not owners or not total:
        return set()
    minority = items.get("minority_pat")
    profit, why = owners_profit(
        ProfitLines(owners=owners, total=total, minority=minority, oci=_cr(g("OtherComprehensiveIncomeNetOfTaxes")),
                    income=_cr(g("ComprehensiveIncomeForThePeriod")),
                    owners_income=_cr(g("ComprehensiveIncomeForThePeriodAttributableToOwnersOfParent")),
                    minority_income=_cr(g("ComprehensiveIncomeForThePeriodAttributableToOwnersOfParentNonControllingInterests"))),
        items.get("eps_basic"), shares / CRORE if shares else None)
    if why is None:
        return set()
    problems.append(f"{period}: {why}")
    items["pat"] = profit
    if not minority:                                      # nothing was filed for the minority: the whole profit is the owners'
        return {"pat"}
    del items["minority_pat"]                             # filed beside the wrong line, so it belongs to that one
    if profit == total:                                   # the total stands in: the minority's share is not known
        return {"pat"}
    items["minority_pat"] = total - profit
    return {"pat", "minority_pat"}


def _details(inst: Instance, prefix: str) -> list[tuple[str, str, float]]:
    """Segment and schedule lines for the period whose context ids start with `prefix`."""
    groups: dict[str, dict[str, list[str]]] = {}
    for cid, ctx in inst.contexts.items():
        if not ctx.dims or not cid.startswith(prefix) or cid not in inst.facts:
            continue
        rest = cid[len(prefix):]
        if not rest or not rest[0].isupper():
            continue                                       # e.g. prefix "One" must not swallow "OneHundred..."
        base = cid[:-1] if cid[-1] in "DI" else cid
        merged = groups.setdefault(base, {})
        for name, vals in inst.facts[cid].items():
            merged.setdefault(name, []).extend(vals)
    out: list[tuple[str, str, float]] = []
    seen: set[tuple[str, str]] = set()
    for facts in groups.values():
        label = next((vals[0] for name, vals in facts.items() if name.startswith("Description") and vals and vals[0]), None)
        if not label:
            continue
        label = re.sub(r"\s+", " ", label).strip()[:120]
        for name, dimension in DETAIL_VALUES.items():
            v = _to_float(_first(facts, name))
            if v is None or v == 0.0 or (dimension, label) in seen:
                continue
            seen.add((dimension, label))
            out.append((dimension, label, v / CRORE))
    return out


# ----------------------------------------------------------------------------- shareholding pattern

# category key -> (label, the XBRL category members that make it up)
SHP_CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "promoter": ("Promoters and promoter group", ("ShareholdingOfPromoterAndPromoterGroup",)),
    "promoter_indian": ("Promoters: Indian", ("Indian",)),
    "promoter_foreign": ("Promoters: foreign", ("Foreign",)),
    "public": ("Public", ("PublicShareholding",)),
    "fii": ("Foreign institutions (FPI/FII)", ("InstitutionsForeign",)),
    "dii": ("Domestic institutions", ("InstitutionsDomestic",)),
    "mutual_funds": ("Mutual funds", ("MutualFundsOrUTI", "MutualFunds")),
    "insurance": ("Insurance companies", ("InsuranceCompanies",)),
    "government": ("Government", ("Governments", "CentralGovernmentOrStateGovernmentsOrPresidentOfIndia")),
    "retail": ("Individuals holding up to Rs 2 lakh", ("ResidentIndividualShareholdersHoldingNominalShareCapitalUpToRsTwoLakh",
                                                       "IndividualShareholdersHoldingNominalShareCapitalUpToRsTwoLakh")),
    "hni": ("Individuals holding above Rs 2 lakh", ("ResidentIndividualShareholdersHoldingNominalShareCapitalInExcessOfRsTwoLakh",
                                                   "IndividualShareholdersHoldingNominalShareCapitalInExcessOfRsTwoLakh")),
    "bodies_corporate": ("Bodies corporate", ("BodiesCorporate",)),
    "nri": ("Non-resident Indians", ("NonResidentIndians",)),
    "non_institutions": ("Non-institutions", ("NonInstitutions",)),
    "non_promoter_non_public": ("Shares behind depository receipts and employee trusts", ("SharesHeldByNonPromoterNonPublicShareholders",)),
    "total": ("Total", ("ShareholdingPattern",)),
}
_SHP_MEMBER_TO_KEY = {m: key for key, (_, members) in SHP_CATEGORIES.items() for m in members}


@dataclass
class ShareholdingFiling:
    symbol: str | None
    isin: str | None
    as_of: date
    categories: dict[str, dict[str, float | None]]              # key -> {holders, shares, pct, pledged_shares, pledged_pct}
    named: list[dict]                                           # {group, name, shares, pct}
    pledged_shares: float | None = None                         # promoter shares pledged or otherwise encumbered
    pledged_pct_promoter: float | None = None


_PLEDGE_NAME = re.compile(r"(Pledged|Encumbered).*Number|Number.*(Pledged|Encumbered)")
_PLEDGE_FLAGS = ("WhetherAnySharesHeldByPromotersAreEncumberedUnderPledged",
                 "WhetherAnySharesHeldByPromotersAreEncumberedUnderNonDisposalUndertaking",
                 "WhetherAnySharesHeldByPromotersAreEncumberedOtherThanByWayOfPledgeOrNDU",
                 "WhetherAnySharesHeldByPromotersArePledgeOrOtherwiseEncumbered")


def parse_shareholding(data: bytes) -> ShareholdingFiling:
    inst = read_instance(data)
    as_of = _to_date(inst.any_text("DateOfReport"))
    cats: dict[str, dict[str, float | None]] = {}
    # A named holder's name sits in a duration context ("D_<id>") and the numbers in the matching instant one.
    holders: dict[str, dict[str, list[str]]] = {}
    for cid, ctx in inst.contexts.items():
        if cid not in inst.facts or len(ctx.dims) != 1:
            continue
        axis, member = ctx.dims[0]
        facts = inst.facts[cid]
        if axis == "CategoryOfShareholdersAxis":
            key = _SHP_MEMBER_TO_KEY.get(member.removesuffix("Member"))
            shares = _to_float(_first(facts, "NumberOfShares"))
            if key is None or shares is None:
                continue
            pct = _to_float(_first(facts, "ShareholdingAsAPercentageOfTotalNumberOfShares"))
            as_of = as_of or ctx.instant or ctx.end
            pledged = next((_to_float(vals[0]) for name, vals in facts.items() if _PLEDGE_NAME.search(name) and vals), None)
            cats[key] = {"holders": _to_float(_first(facts, "NumberOfShareholders")), "shares": shares,
                         "pct": None if pct is None else pct * 100.0, "pledged_shares": pledged}
        else:
            merged = holders.setdefault(cid.removeprefix("D_"), {})
            for name, vals in facts.items():
                merged.setdefault(name, []).extend(vals)
    named: list[dict] = []
    for facts in holders.values():
        name = re.sub(r"\s+", " ", _first(facts, "NameOfTheShareholder") or "").strip()
        shares = _to_float(_first(facts, "NumberOfShares"))
        if not name or not shares:
            continue
        pct = _to_float(_first(facts, "ShareholdingAsAPercentageOfTotalNumberOfShares"))
        group = "promoter" if "TypeOfPromoterShareholding" in facts else "public"
        named.append({"group": group, "name": name[:160], "shares": shares, "pct": None if pct is None else pct * 100.0})
    if as_of is None or not ({"total", "promoter", "public"} & set(cats)):
        raise XbrlError("no shareholding table was found in the file")
    # Percentages are filed as fractions of 1; a file that used whole percentages is left as it is.
    total_pct = (cats.get("total") or {}).get("pct")
    if total_pct is not None and total_pct > 150:
        for row in cats.values():
            if row["pct"] is not None:
                row["pct"] = row["pct"] / 100.0
        for n in named:
            if n["pct"] is not None:
                n["pct"] = n["pct"] / 100.0
    promoter = cats.get("promoter") or {}
    pledged = promoter.get("pledged_shares")
    flags = [inst.any_text(f) for f in _PLEDGE_FLAGS]
    if pledged is None and any(f is not None for f in flags) and all((f or "false").lower() == "false" for f in flags):
        pledged = 0.0                    # the filing states that no promoter shares are pledged or encumbered
    pledged_pct = None
    if pledged is not None and promoter.get("shares"):
        pledged_pct = pledged / promoter["shares"] * 100.0           # type: ignore[operator]
    # One holder can be listed in more than one table: keep the largest entry per group and name.
    best: dict[tuple[str, str], dict] = {}
    for n in named:
        k = (n["group"], n["name"].upper())
        if k not in best or (n["shares"] or 0) > (best[k]["shares"] or 0):
            best[k] = n
    return ShareholdingFiling(symbol=inst.any_text("Symbol"), isin=inst.any_text("ISIN"), as_of=as_of, categories=cats,
                              named=sorted(best.values(), key=lambda n: -(n["shares"] or 0)),
                              pledged_shares=pledged, pledged_pct_promoter=pledged_pct)
