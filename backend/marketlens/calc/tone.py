"""Concall tone score: a transparent word count, not a model.

tone = (positive words − negative words) / (positive words + negative words), from −1 to +1.
A positive word within three words after a negation ("not", "no", "never"…) counts as negative; a
negated negative word is not counted. Hedging is reported apart as uncertain words per 100 words.
The word lists below are our own, short on purpose, and shown in the app. The score describes the
language used; it says nothing about the results and is kept out of every numeric model.
"""
from __future__ import annotations

import re

POSITIVE = frozenset("""
strong stronger strongest strength robust healthy improve improved improving improvement growth grew growing expand expanded
expanding expansion record highest best better gain gains gained momentum accelerate accelerated accelerating acceleration
confident confidence optimistic opportunity opportunities outperform outperformed exceeded exceed ahead resilient resilience
profitable profitability upgrade upgraded win wins won success successful successfully efficient efficiency positive
recovery recovered recovering rebound leadership leading sustainable progress achieved achievement milestone delighted pleased
benefit benefits benefited favourable favorable tailwind tailwinds upside traction encouraging excellent
""".split())

NEGATIVE = frozenset("""
weak weaker weakest weakness decline declined declining decrease decreased decreasing fall fell falling drop dropped loss losses
lost pressure pressures challenge challenges challenging challenged difficult difficulty difficulties slowdown slow slower
slowing sluggish muted soft softness subdued delay delayed delays headwind headwinds risk risks adverse adversely concern
concerns concerned deteriorate deteriorated deterioration stress stressed impairment impaired writeoff default defaults
shortfall miss missed disappointing disappointed downgrade downgraded volatile volatility uncertain weakening erosion eroded
contraction contracted disruption disrupted litigation penalty penalties negative worse worst problem problems
""".split())

UNCERTAIN = frozenset("""
may might could possibly perhaps maybe uncertain uncertainty unclear depends depending approximately roughly somewhat likely
unlikely expect expected hope hopefully believe assume assuming probably potential potentially tentative cautious cautiously
""".split())

NEGATORS = frozenset("not no never without lack lacks lacking hardly barely neither nor cannot isnt wasnt dont doesnt didnt wont".split())
MIN_TONE_WORDS = 20


def words(text: str) -> list[str]:
    return [w.replace("'", "").replace("’", "") for w in re.findall(r"[A-Za-z][A-Za-z'’]*", text.lower())]


def tone_score(text: str) -> dict:
    """Counts and the score for one body of text. `score` is None when there are too few tone words to mean anything."""
    toks = words(text)
    pos = neg = unc = flipped = 0
    hits: dict[str, int] = {}
    for i, w in enumerate(toks):
        if w in UNCERTAIN:
            unc += 1
        if w not in POSITIVE and w not in NEGATIVE:
            continue
        negated = any(t in NEGATORS for t in toks[max(0, i - 3):i])
        if w in POSITIVE:
            if negated:
                neg += 1
                flipped += 1
                hits[f"not {w}"] = hits.get(f"not {w}", 0) + 1
            else:
                pos += 1
                hits[w] = hits.get(w, 0) + 1
        elif not negated:
            neg += 1
            hits[w] = hits.get(w, 0) + 1
    total = len(toks)
    counted = pos + neg
    score = round((pos - neg) / counted, 3) if counted >= MIN_TONE_WORDS else None
    top = sorted(hits.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "score": score, "positive": pos, "negative": neg, "uncertain": unc, "words": total, "negated_positive": flipped,
        "uncertain_per_100": round(unc / total * 100, 2) if total else None,
        "top_positive": [(w, n) for w, n in top if w in POSITIVE][:8],
        "top_negative": [(w, n) for w, n in top if w in NEGATIVE or w.startswith("not ")][:8],
        "reason": None if score is not None else f"Fewer than {MIN_TONE_WORDS} tone words: too little to score.",
    }


def describe(score: float | None) -> str:
    if score is None:
        return "not scored"
    if score >= 0.5:
        return "clearly positive wording"
    if score >= 0.2:
        return "mostly positive wording"
    if score > -0.2:
        return "balanced wording"
    if score > -0.5:
        return "mostly negative wording"
    return "clearly negative wording"
