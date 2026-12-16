"""NSE corporate filings: listings (JSON) and the XBRL files they point to.

The listings say what each company filed, when it became public (the exchange broadcast
time, IST) and where the XBRL file is. Parsers take the decoded JSON and return plain rows,
so they are tested offline against the real responses in fixtures/nse/filings.

Use is polite and through the shared client: about one request a second per host, cached,
and a 403 is respected (the quote API on the same site refuses automated requests and is
not used).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urlparse

from .. import config
from .base import ProviderInfo
from .http import PoliteClient, client

INFO = ProviderInfo(
    key="nse_filings",
    name="NSE corporate filings (results XBRL, shareholding, pledge, announcements)",
    licence="official exchange filings",
    freshness="end-of-day",
    capabilities=["fundamentals", "segments", "shareholding", "pledge", "announcements", "filing_timestamps", "credit_ratings"],
)

SAFE_FILE = re.compile(r"^[A-Za-z0-9_.\-]{5,160}\.xml$")


def _ep() -> dict:
    return config.endpoints()["nse"]["filings"]


def url(key: str, **fields) -> str:
    safe = {k: quote(str(v), safe="") for k, v in fields.items()}
    return _ep()[key].format(api=_ep()["api"], archives=config.endpoints()["nse"]["archives"], **safe)


def parse_ts(text) -> datetime | None:
    """Exchange timestamps come as '16-Jan-2025 20:20:21', '21-OCT-2026 16:25:15' or without seconds. IST."""
    if not text or not isinstance(text, str):
        return None
    t = text.strip().title()
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def parse_day(text) -> date | None:
    ts = parse_ts(text)
    return ts.date() if ts else None


def _num(text) -> float | None:
    if text is None:
        return None
    try:
        v = float(str(text).replace(",", "").strip())
    except ValueError:
        return None
    return v if v == v else None


def xbrl_file_name(link) -> str | None:
    """The archive file name from a listing link ('-' means the exchange holds no XBRL for it)."""
    if not link or not isinstance(link, str):
        return None
    name = link.rsplit("/", 1)[-1].strip()
    return name if SAFE_FILE.match(name) else None


def safe_link(link) -> str | None:
    """A link we are willing to show: https, on one of the exchange's own hosts."""
    if not link or not isinstance(link, str):
        return None
    parsed = urlparse(link.strip())
    if parsed.scheme != "https" or parsed.netloc.lower() not in _ep()["link_hosts"]:
        return None
    return link.strip()


def _basis(text) -> str | None:
    t = (text or "").strip().lower()
    if t.startswith("consol"):
        return "C"
    if t.startswith("non") or t.startswith("stand"):
        return "S"
    return None


@dataclass
class FilingRef:
    symbol: str
    isin: str | None
    basis: str
    period_type: str                  # Q | A
    period_start: date | None
    period_end: date
    seq: str
    audited: str | None
    filed_at: datetime | None
    xbrl_file: str | None
    listing: str                      # nse_results | nse_integrated
    format_hint: str | None = None    # general | bank | nbfc (from the listing's flag)
    detail: dict = field(default_factory=dict)


_BANK_FLAG = {"N": "general", "B": "bank", "F": "nbfc"}


def parse_results_listing(payload) -> list[FilingRef]:
    out: list[FilingRef] = []
    for r in payload if isinstance(payload, list) else []:
        basis, end = _basis(r.get("consolidated")), parse_day(r.get("toDate"))
        period = (r.get("period") or "").lower()
        if basis is None or end is None or not r.get("symbol"):
            continue
        ptype = "A" if period.startswith("annual") else "Q" if period.startswith("quarter") else None
        if ptype is None:
            continue
        filed = parse_ts(r.get("broadCastDate")) or parse_ts(r.get("exchdisstime")) or parse_ts(r.get("filingDate"))
        out.append(FilingRef(
            symbol=r["symbol"], isin=r.get("isin"), basis=basis, period_type=ptype, period_start=parse_day(r.get("fromDate")),
            period_end=end, seq=str(r.get("seqNumber") or ""), audited=r.get("audited"), filed_at=filed,
            xbrl_file=xbrl_file_name(r.get("xbrl")), listing="nse_results", format_hint=_BANK_FLAG.get(r.get("bank") or ""),
            detail={"params": r.get("params"), "seq": r.get("seqNumber"), "industry": r.get("industry") or "-",
                    "flag": r.get("oldNewFlag") or "", "ind": r.get("reInd") or "-", "format": r.get("format") or ""},
        ))
    return out


def parse_integrated_listing(payload) -> list[FilingRef]:
    rows = payload.get("data") if isinstance(payload, dict) else None
    out: list[FilingRef] = []
    for r in rows or []:
        basis, end = _basis(r.get("consolidated")), parse_day(r.get("qe_Date"))
        if basis is None or end is None or not r.get("symbol"):
            continue
        out.append(FilingRef(
            symbol=r["symbol"], isin=None, basis=basis, period_type="Q", period_start=None, period_end=end,
            seq=str(r.get("seq_Id") or ""), audited=r.get("audited"),
            filed_at=parse_ts(r.get("broadcast_Date")) or parse_ts(r.get("creation_Date")),
            xbrl_file=xbrl_file_name(r.get("xbrl")), listing="nse_integrated",
        ))
    return out


def parse_shareholding_listing(payload) -> list[dict]:
    out = []
    for r in payload if isinstance(payload, list) else []:
        end = parse_day(r.get("date"))
        if end is None:
            continue
        out.append({"period_end": end, "promoter_pct": _num(r.get("pr_and_prgrp")), "public_pct": _num(r.get("public_val")),
                    "filed_at": parse_ts(r.get("broadcastDate")) or parse_ts(r.get("submissionDate")),
                    "xbrl_file": xbrl_file_name(r.get("xbrl")), "record_id": str(r.get("recordId") or "")})
    return out


def parse_pledge(payload) -> list[dict]:
    """The exchange's pledge disclosure. Two different things are reported and kept apart:
    promoter shares that are encumbered, and shares pledged in the depository by any holder."""
    out = []
    for r in (payload.get("data") if isinstance(payload, dict) else None) or []:
        as_of = parse_day(r.get("shp"))
        if as_of is None:
            continue
        total, promoter = _num(r.get("totIssuedShares")), _num(r.get("totPromoterHolding"))
        encumbered = _num(r.get("totPromoterShares"))
        pct_promoter, pct_total = _num(r.get("percPromoterShares")), _num(r.get("percTotShares"))
        if encumbered is not None and promoter:
            pct_promoter = encumbered / promoter * 100
        if encumbered is not None and total:
            pct_total = encumbered / total * 100
        out.append({
            "as_of": as_of, "promoter_pct": _num(r.get("percPromoterHolding")), "promoter_shares": promoter,
            "total_shares": total, "pledged_shares": encumbered, "pledged_pct_promoter": pct_promoter,
            "pledged_pct_total": pct_total, "demat_pledged_shares": _num(r.get("numSharesPledged")),
            "demat_pledged_pct": _num(r.get("percSharesPledged")), "broadcast_at": parse_ts(r.get("broadcastDt")),
        })
    return out


_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("results", ("financial result", "integrated filing", "outcome of board meeting")),
    ("board_meeting", ("board meeting",)),
    ("dividend", ("dividend",)),
    ("rating", ("credit rating",)),
    ("auditor", ("auditor",)),
    ("concall", ("analyst", "institutional investor", "con. call", "earnings call", "transcript", "investor meet")),
    ("presentation", ("investor presentation", "press release", "media release")),
    ("insider", ("insider trading", "takeover regulations", "sast", "trading plan")),
    ("capital", ("allotment", "buyback", "buy back", "bonus", "split", "sub-division", "rights issue", "qualified institutional",
                 "preferential", "esop", "fund raising", "alteration of capital")),
    ("management", ("change in management", "change in director", "appointment", "resignation", "cessation", "retirement")),
    ("orders", ("orders/contracts", "bagging", "receipt of order")),
    ("corporate_action", ("record date", "book closure", "scheme of arrangement", "amalgamation", "merger", "demerger", "acquisition")),
    ("surveillance", ("spurt in volume", "price movement", "clarification", "rumour", "news verification")),
]


def classify_announcement(subject: str | None) -> str:
    s = (subject or "").lower()
    for category, words in _CATEGORIES:
        if any(w in s for w in words):
            return category
    return "other"


def parse_announcements(payload) -> list[dict]:
    out = []
    for r in payload if isinstance(payload, list) else []:
        seq, when = r.get("seq_id"), parse_ts(r.get("an_dt")) or parse_ts(r.get("exchdisstime"))
        if not seq or when is None or not r.get("symbol"):
            continue
        subject = (r.get("desc") or "").strip()
        out.append({"id": f"nse:{seq}", "isin": r.get("sm_isin"), "symbol": r["symbol"], "company": r.get("sm_name"),
                    "subject": subject[:300], "text": (r.get("attchmntText") or "").strip()[:4000],
                    "category": classify_announcement(subject), "broadcast_at": when,
                    "attachment_url": safe_link(r.get("attchmntFile"))})
    return out


def parse_credit_ratings(payload) -> list[dict]:
    out = []
    for r in payload if isinstance(payload, list) else []:
        isin = (r.get("ISIN") or "").strip()
        app_id = r.get("AppID")
        if not app_id:
            continue
        out.append({"id": f"nse:{app_id}", "isin": isin if re.fullmatch(r"IN[A-Z0-9]{10}", isin) else None,
                    "symbol": r.get("Symbol"), "company": r.get("CompanyName"), "agency": r.get("NameOfCRAgency"),
                    "rating": r.get("CreditRating"), "action": (r.get("RatingAction") or "").strip() or None,
                    "outlook": r.get("Outlook"), "rated_on": parse_day(r.get("DateofCR")),
                    "broadcast_at": parse_ts(r.get("BroadcastDateTime"))})
    return out


class OldResultError(ValueError):
    """The filing's figures failed a check: it is quarantined."""


class OldResultUnsupported(OldResultError):
    """Nothing is wrong with the filing; this layout (or an empty record) is simply not something we read."""


# Bumped whenever the results-viewer reader below changes: every pre-XBRL year it handled is read again
# (from the raw cache) so all years come from the same rules; changed figures go to the revision log.
OLD_RESULT_PARSER_VERSION = 3


def _close(x: float, y: float) -> bool:
    return abs(x - y) <= max(1.0, 0.005 * abs(y))


def _verify_unit(items: dict, n, lakh) -> None:
    """Profit / shares must land near the reported EPS, otherwise the unit is wrong and nothing is stored."""
    eps = n("re_basic_eps") or n("re_bsc_eps_bfr_exi") or n("re_basic_eps_for_cont_dic_opr")
    capital, face = lakh("re_pdup"), n("re_face_val")
    pat = items.get("pat")
    if not (eps and capital and face) or pat is None:
        raise OldResultError("cannot verify the unit (EPS, paid-up capital or face value is missing)")
    shares = capital * 1e7 / face
    implied = pat * 1e7 / shares
    if not (0.5 <= implied / eps <= 2.0):
        raise OldResultError(f"unit check failed: profit / shares gives EPS {implied:.2f} but the filing reports {eps:.2f}")
    items.update({"eps_basic": eps, "eps_diluted": n("re_diluted_eps") or n("re_dil_eps_bfr_exi") or n("re_dilut_eps_for_cont_dic_opr"),
                  "equity_capital": capital, "face_value": face, "shares_outstanding": shares})


def _owners_profit(n, lakh) -> tuple[float | None, float | None]:
    """(profit attributable to the owners, profit for the period). Ind-AS consolidated filings state the owners'
    share apart (`re_pl_own_par`); older ones give it as the profit after minority interest."""
    owners, attributable, net = lakh("re_pl_own_par"), lakh("re_con_pro_loss"), lakh("re_net_profit")
    total = net if net not in (None, 0.0) else (attributable if attributable not in (None, 0.0) else lakh("re_proloss_ord_act"))
    if owners not in (None, 0.0):
        return owners, total
    return (attributable if attributable not in (None, 0.0) else total), total


def _old_bank(n, lakh, fmt: str) -> dict[str, float | None]:
    """A bank's results (the banking layout, used in format1 before 2017 and in format3): interest earned and
    expended, other income, operating expenses, provisions. Every subtotal the filing states is checked."""
    earned, expended, other = lakh("re_int_earned"), lakh("re_int_expd"), lakh("re_oth_inc")
    total_income, opex = lakh("re_tot_inc"), lakh("re_oper_exp")
    total_exp, op_profit = lakh("re_tot_exp_exc_pro_cont"), lakh("re_oper_exp_bef_pro_cont")
    provisions, exceptional = lakh("re_oth_pro_cont"), lakh("re_excepn_items") or 0.0
    pbt, tax = lakh("re_pro_loss_bef_tax"), lakh("re_tax")
    pat, total = _owners_profit(n, lakh)
    if earned is None or expended is None or pbt is None or pat is None:
        raise OldResultUnsupported("interest earned, interest expended, profit before tax or net profit is missing")
    problems = []
    if total_income is not None and other is not None and not _close(earned + other, total_income):
        problems.append("interest earned plus other income does not give the total income")
    if total_exp is not None and opex is not None and not _close(expended + opex, total_exp):
        problems.append("interest expended plus operating expenses does not give the total expenditure")
    if op_profit is not None and total_income is not None and total_exp is not None and not _close(total_income - total_exp, op_profit):
        problems.append("total income less expenditure does not give the operating profit before provisions")
    if op_profit is not None and provisions is not None and not any(
            _close(op_profit - provisions + sign * exceptional, pbt) for sign in (1, -1)):
        problems.append("operating profit less provisions does not give the profit before tax")
    after_tax = lakh("re_proloss_ord_act")
    if tax is not None and after_tax is not None and not _close(pbt - tax, after_tax):
        problems.append("profit before tax less tax does not give the profit after tax")
    if problems:
        raise OldResultError("the bank layout check failed: " + "; ".join(problems))
    items: dict[str, float | None] = {
        "interest_earned": earned, "interest_expended": expended, "other_income": other, "operating_expenses": opex,
        "employee_cost": lakh("re_prov_emp_pay"), "provisions": provisions, "pbt": pbt, "tax": tax, "pat": pat, "pat_total": total,
        "minority_pat": lakh("re_minority_int") or None,
    }
    if exceptional:
        items["exceptional_items"] = exceptional
    # Year-end ratios the filing states. A 0 means "not given" (consolidated filings leave them at 0), never a ratio of 0.
    for key, source_field in (("car_pct", "re_cap_ade_rat"), ("cet1_pct", "re_cet_1_ret")):
        v = n(source_field)
        if v is not None and 0 < v < 100:
            items[key] = v
    # NPAs only from the layout that labels gross and net apart (format3): in the older layout the field named
    # "gross NPA" holds the net figure for some banks, so it is not used at all.
    gross, net, gross_pct, net_pct = lakh("re_amt_grs_np_asst"), lakh("re_grs_npa"), n("re_per_grs_npa"), n("re_grs_npa_per")
    if fmt == "format3" and gross and net and gross_pct and net_pct and gross >= net > 0 and gross_pct >= net_pct > 0:
        items.update(gnpa=gross, nnpa=net, gnpa_pct=gross_pct, nnpa_pct=net_pct)
    return items


def _old_nbfc_indas(n, lakh) -> dict[str, float | None]:
    """An NBFC's Ind-AS results (format5): interest income, fees, fair-value gains; finance costs, impairment."""
    revenue, total_income, total = lakh("re_net_sale"), lakh("re_total_inc"), lakh("re_oth_tot_exp")
    pbt, interest_income = lakh("re_pro_loss_bef_tax"), lakh("re_interest_inc")
    finance, impairment, dep = lakh("re_int_new"), lakh("re_impair_fin_instr") or 0.0, lakh("re_depr_und_exp")
    exceptional = lakh("re_excepn_items_new") or 0.0
    if not revenue or total_income is None or total is None or pbt is None:
        raise OldResultUnsupported("revenue, total income, total expenses or profit before tax is missing")
    if not any(_close(total_income - total + sign * exceptional, pbt) for sign in (0, 1, -1)):
        raise OldResultError("the layout check failed: total income less total expenses does not give the profit before tax")
    pat, net = _owners_profit(n, lakh)
    opex = None if finance is None else total - finance - impairment
    return {
        "revenue": revenue, "interest_earned": interest_income, "interest_expended": finance, "interest": finance,
        "other_income": None if interest_income is None else total_income - interest_income, "operating_expenses": opex,
        "employee_cost": lakh("re_staff_cost"), "depreciation": dep, "provisions": impairment or None,
        "pbt": pbt, "tax": lakh("re_tax"), "pat": pat, "pat_total": net,
    }


def parse_old_result(detail: dict) -> dict[str, float]:
    """Annual P&L from the exchange's results viewer, for years filed before XBRL (figures in Rs lakh).

    Returns canonical line items in Rs crore (per-share items in Rs). The scale is verified, not
    assumed: profit divided by the share count must land near the reported EPS, otherwise the
    filing is refused rather than guessed at. Layouts read: the general pre-2016 layout (format1),
    the Ind-AS layouts (format2 and format4, and format3 when it carries those lines), the banking
    layout (in format1 and format3) and the NBFC Ind-AS layout (format5).
    """
    d = detail.get("resultsData2") or detail.get("resultsData")
    if not isinstance(d, dict):
        raise OldResultUnsupported("the exchange returned no figures for this filing")
    def n(key: str) -> float | None:
        return _num(d.get(key))

    def lakh(key: str) -> float | None:
        v = n(key)
        return None if v is None else v / 100.0

    fmt = detail.get("resultFormat")
    if fmt not in ("format1", "format2", "format3", "format4", "format5"):
        raise OldResultUnsupported(f"results layout '{fmt}' is not mapped (insurers and some older filings used other layouts)")
    items: dict[str, float | None]
    if n("re_int_earned") is not None and n("re_int_expd") is not None:
        items = _old_bank(n, lakh, fmt)
        items["depreciation"] = None
    elif fmt == "format5":
        items = _old_nbfc_indas(n, lakh)
    else:
        items = _old_general(n, lakh, "format1" if fmt == "format1" else "indas")
    _verify_unit(items, n, lakh)
    return {k: v for k, v in items.items() if v is not None}


def _old_general(n, lakh, layout: str) -> dict[str, float | None]:
    """A company's results in the general layouts: format1 (before Ind-AS) or the Ind-AS ones."""
    pbt, tax = lakh("re_pro_loss_bef_tax"), lakh("re_tax")
    total, dep = lakh("re_oth_tot_exp"), lakh("re_depr_und_exp")
    pat, net = _owners_profit(n, lakh)
    if pat is None or pbt is None or total is None or dep is None:
        raise OldResultUnsupported("profit before tax, net profit, total expenditure or depreciation is missing")
    items: dict[str, float | None] = {}
    if layout == "format1":
        # Pre-2016 layout: net sales + other operating income = total income from operations; total expenditure
        # includes depreciation and excludes interest; the filing states the resulting operating profit.
        sales, other_operating, stated = lakh("re_net_sale"), lakh("re_oth_opr_inc") or 0.0, lakh("re_pro_bef_inc_int_excep")
        revenue = lakh("re_gro_inc") or (None if sales is None else sales + other_operating)
        if not revenue or stated is None or not _close(revenue - total, stated):
            raise OldResultError("the layout check failed: income from operations less total expenditure does not give the "
                                 "operating profit the filing states")
        items.update(revenue=revenue, total_expenses=total - dep, interest=lakh("re_int_new"), other_income=lakh("re_oth_inc_new"))
    else:
        # Ind-AS layout (2016-2018): revenue from operations + other income = total income; total expenses include
        # finance costs and depreciation, so finance costs are what remains after the listed lines.
        revenue, total_income = lakh("re_net_sale"), lakh("re_total_inc") or lakh("re_gro_inc")
        exceptional = lakh("re_excepn_items_new") or 0.0
        if not revenue or total_income is None or not any(_close(total_income - total + sign * exceptional, pbt) for sign in (0, 1, -1)):
            raise OldResultError("the layout check failed: total income less total expenses does not give the profit before tax")
        parts = [lakh(k) for k in ("re_rawmat_consump", "re_pur_trd_goods", "re_inc_dre_sttr", "re_staff_cost", "re_oth_exp")]
        operating = sum(x for x in parts if x is not None)
        finance = total - operating - dep
        items.update(revenue=revenue, other_income=total_income - revenue)
        if all(x is not None for x in parts) and finance >= -0.5:
            items.update(total_expenses=operating, interest=max(finance, 0.0))
    items.update({"pbt": pbt, "tax": tax, "pat": pat, "pat_total": net, "depreciation": dep, "minority_pat": lakh("re_minority_int")})
    if "total_expenses" in items:
        items.update({"employee_cost": lakh("re_staff_cost"), "raw_material_cost": lakh("re_rawmat_consump"),
                      "purchases_stock_in_trade": lakh("re_pur_trd_goods"), "change_in_inventory": lakh("re_inc_dre_sttr"),
                      "other_expenses": lakh("re_oth_exp")})
    return items


SAFE_DOC = re.compile(r"^[A-Za-z0-9_.\-() ]{5,200}\.(pdf|zip)$", re.I)


def parse_annual_reports(payload) -> list[dict]:
    """Annual reports a company filed: financial year, when the exchange published it, and the file link.

    Only links on the exchange's own hosts are kept. Older years are ZIP files that hold the PDF.
    """
    rows = payload.get("data") if isinstance(payload, dict) else payload
    out: list[dict] = []
    for r in rows or []:
        link = safe_link(r.get("fileName"))
        name = link.rsplit("/", 1)[-1] if link else None
        try:
            to_year = int(str(r.get("toYr")).strip())
            from_year = int(str(r.get("fromYr")).strip())
        except (TypeError, ValueError):
            continue
        if not link or not name or not SAFE_DOC.match(name) or not 1990 < to_year < 2100:
            continue
        out.append({
            "from_year": from_year, "to_year": to_year, "period_end": date(to_year, 3, 31), "url": link, "file": name,
            "is_zip": name.lower().endswith(".zip"), "broadcast_at": parse_ts(r.get("broadcast_dttm")),
            "size_label": r.get("attFileSize") if isinstance(r.get("attFileSize"), str) else None,
            "company": r.get("companyName"),
        })
    out.sort(key=lambda x: (x["to_year"], x["broadcast_at"] or datetime.min), reverse=True)
    seen: set[int] = set()
    latest = []
    for row in out:                      # a revised report replaces the first one for the same year
        if row["to_year"] not in seen:
            seen.add(row["to_year"])
            latest.append(row)
    return latest


class NseFilings:
    """Fetches listings and XBRL files into the raw cache (`cache/raw/nse/filings`, `.../xbrl`)."""

    info = INFO

    def __init__(self, http: PoliteClient | None = None, listing_max_age: float | None = None):
        self.http = http or client()
        self.listing_max_age = listing_max_age       # on-demand refresh asks for fresher listings than the bulk job

    @staticmethod
    def _dir(kind: str) -> Path:
        return config.raw_cache_dir() / "nse" / kind

    def _json(self, target: str, cache: Path, max_age: float):
        """Fetch JSON with a short-lived disk cache (listings change, so they are not kept for ever)."""
        if self.listing_max_age is not None and max_age < 300 * 86400:
            max_age = min(max_age, self.listing_max_age)
        if cache.exists() and cache.stat().st_size > 0 and time.time() - cache.stat().st_mtime < max_age:
            try:
                return json.loads(cache.read_text())
            except ValueError:
                pass
        body = self.http.get(target, headers={"Accept": "application/json"})
        if body is None:
            return None
        try:
            payload = json.loads(body)
        except ValueError:
            return None                       # an error page instead of data: treated as "nothing published"
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(cache)
        return payload

    @staticmethod
    def _key(symbol: str) -> str:
        return re.sub(r"[^A-Za-z0-9]+", "_", symbol.upper())

    def results(self, symbol: str, period: str, max_age: float = 6 * 3600) -> list[FilingRef]:
        payload = self._json(url("results", symbol=symbol, period=period),
                             self._dir("filings") / "results" / f"{self._key(symbol)}_{period}.json", max_age)
        return parse_results_listing(payload)

    def integrated(self, symbol: str, max_age: float = 6 * 3600) -> list[FilingRef]:
        payload = self._json(url("integrated", symbol=symbol),
                             self._dir("filings") / "integrated" / f"{self._key(symbol)}.json", max_age)
        return parse_integrated_listing(payload)

    def result_detail(self, symbol: str, ref: FilingRef) -> dict | None:
        d = ref.detail
        if not d.get("params") or not d.get("seq"):
            return None
        target = url("results_detail", params=d["params"], seq=d["seq"], industry=d["industry"], flag=d["flag"],
                     ind=d["ind"], format=d["format"])
        return self._json(target, self._dir("filings") / "detail" / f"{self._key(symbol)}_{d['seq']}.json", 365 * 86400)

    def shareholding(self, symbol: str, max_age: float = 6 * 3600) -> list[dict]:
        payload = self._json(url("shareholding", symbol=symbol),
                             self._dir("filings") / "shareholding" / f"{self._key(symbol)}.json", max_age)
        return parse_shareholding_listing(payload)

    def pledge(self, symbol: str, max_age: float = 6 * 3600) -> list[dict]:
        payload = self._json(url("pledge", symbol=symbol), self._dir("filings") / "pledge" / f"{self._key(symbol)}.json", max_age)
        return parse_pledge(payload)

    def announcements(self, symbol: str, start: date, end: date, max_age: float = 1800) -> list[dict]:
        payload = self._json(
            url("announcements", symbol=symbol, from_date=start.strftime("%d-%m-%Y"), to_date=end.strftime("%d-%m-%Y")),
            self._dir("filings") / "announcements" / f"{self._key(symbol)}.json", max_age)
        return parse_announcements(payload)

    def announcements_for_day(self, day: date, max_age: float = 1800) -> list[dict]:
        settled = (date.today() - day).days > 2
        payload = self._json(
            url("announcements_range", from_date=day.strftime("%d-%m-%Y"), to_date=day.strftime("%d-%m-%Y")),
            self._dir("filings") / "announcements_daily" / f"{day.isoformat()}.json", 365 * 86400 if settled else max_age)
        return parse_announcements(payload)

    def credit_ratings(self, max_age: float = 12 * 3600) -> list[dict]:
        payload = self._json(url("credit_ratings"), self._dir("filings") / "credit_ratings.json", max_age)
        return parse_credit_ratings(payload)

    def annual_reports(self, symbol: str, max_age: float = 24 * 3600) -> list[dict]:
        payload = self._json(url("annual_reports", symbol=symbol), self._dir("filings") / "annual_reports" / f"{self._key(symbol)}.json", max_age)
        return parse_annual_reports(payload)

    def document(self, link: str) -> Path | None:
        """Download one filed PDF or ZIP from the exchange's archive host (once: filings do not change)."""
        safe = safe_link(link)
        name = safe.rsplit("/", 1)[-1] if safe else ""
        if not safe or not SAFE_DOC.match(name):
            return None
        return self.http.fetch_cached(safe, self._dir("documents") / name, remember_missing=True)

    def xbrl_path(self, file_name: str) -> Path | None:
        """Download one XBRL file (once; filings never change after they are published)."""
        if not SAFE_FILE.match(file_name):
            return None
        prefix = file_name.split("_", 1)[0].lower()
        return self.http.fetch_cached(url("xbrl_file", file=file_name), self._dir("xbrl") / prefix / file_name,
                                      remember_missing=True)
