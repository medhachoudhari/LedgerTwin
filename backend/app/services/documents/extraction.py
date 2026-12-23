"""Deterministic extraction of loan terms from contract text, with page, position, clause and quote.

This is pattern matching, not interpretation. Every candidate is a PROPOSAL carrying the exact text it came
from; nothing reaches a calculation until a person accepts it, and nothing is inferred when no pattern matches.
It reads English documents using common Indian home-loan wording; unusual phrasing will simply not be found,
which the caller reports as "not found" so the user can enter the term manually.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.core.exceptions import ContractValidationError

AMT = r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d{1,2})?)"
PCT = r"(\d{1,2}(?:\.\d{1,4})?)\s*(?:%|per\s*cent|percent)"
NUMWORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "six": 6, "twelve": 12}
FREQ_WORDS = {"monthly": 1, "quarterly": 3, "half-yearly": 6, "half yearly": 6, "six-monthly": 6, "six monthly": 6,
              "annually": 12, "yearly": 12}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

RATE_TERMS = ("benchmark_name", "spread", "day_count", "reset_frequency_months", "first_reset_date", "reset_effect")
INFORMATIONAL = ("principal", "tenure_months", "emi", "interest_rate", "charge")
TERM_LABELS = {
    "benchmark_name": "Benchmark", "spread": "Spread over benchmark (%)", "day_count": "Day-count convention",
    "reset_frequency_months": "Reset frequency (months)", "first_reset_date": "Reset date", "reset_effect": "Effect of a reset",
    "principal": "Loan amount", "tenure_months": "Tenure (months)", "emi": "EMI", "interest_rate": "Interest rate (% p.a.)",
    "charge": "Applicable charge",
}


@dataclass(frozen=True)
class Candidate:
    term: str
    pattern_id: str
    raw_match: str
    value: str  # as it should be shown (percent for rates, decimal amount, ISO date, enum)
    normalized: str  # what the rate-terms API takes (fraction for spread)
    page: int  # 1-based
    char_start: int
    char_end: int
    clause: str | None
    context: str
    note: str | None = None

    @property
    def applies_to_rate_terms(self) -> bool:
        return self.term in RATE_TERMS


def _amount(s: str) -> str:
    return format(Decimal(s.replace(",", "")), "f")


def _percent_to_fraction(p: str) -> str:
    return format((Decimal(p) / Decimal(100)).normalize(), "f") if Decimal(p) != 0 else "0"


def normalize_user_value(term: str, text: str) -> tuple[str, str]:
    """Validate a person's edited value; returns (display value, API value). Raises on an invalid entry."""
    t = text.strip()

    def bad(msg: str) -> ContractValidationError:
        return ContractValidationError(msg, error_code="EXTRACTION_VALUE_INVALID", details={"term": term})

    if not t:
        raise bad("A value is required.")
    if term == "spread":
        if not re.fullmatch(r"-?\d+(\.\d+)?", t):
            raise bad("Spread must be a number in percent, for example 2.75.")
        if not Decimal("-50") <= Decimal(t) <= Decimal("50"):
            raise bad("Spread must be between -50 and 50 percent.")
        return t, _percent_to_fraction(t)
    if term == "reset_frequency_months":
        if not re.fullmatch(r"\d{1,2}", t) or not 1 <= int(t) <= 60:
            raise bad("Reset frequency must be a whole number of months from 1 to 60.")
        return t, str(int(t))
    if term == "first_reset_date":
        try:
            d = date.fromisoformat(t)
        except ValueError as exc:
            raise bad("Date must be YYYY-MM-DD.") from exc
        return d.isoformat(), d.isoformat()
    if term == "day_count":
        if t not in ("ACT_365", "ACT_360", "THIRTY_360", "EQUAL_MONTHLY"):
            raise bad("Day count must be ACT_365, ACT_360, THIRTY_360 or EQUAL_MONTHLY.")
        return t, t
    if term == "reset_effect":
        if t not in ("RECALC_EMI", "EXTEND_TENURE"):
            raise bad("Reset effect must be RECALC_EMI or EXTEND_TENURE.")
        return t, t
    if term == "benchmark_name":
        if len(t) > 64:
            raise bad("Benchmark name is too long.")
        return t, t
    try:  # informational numeric terms
        Decimal(t.replace(",", ""))
    except InvalidOperation as exc:
        if term in ("principal", "tenure_months", "emi", "interest_rate"):
            raise bad("Enter a number.") from exc
    return t, t.replace(",", "") if term in ("principal", "emi", "tenure_months", "interest_rate") else t


_HEADING = re.compile(r"^[ \t]*(?:(?:clause|article|section)[ \t]+)?(\d{1,2}(?:\.\d{1,2}){0,3})[.)]?[ \t]+(?=\S)", re.I | re.M)


def _clause_before(text: str, pos: int) -> str | None:
    last = None
    for m in _HEADING.finditer(text, 0, min(len(text), pos + 1)):
        last = m.group(1)
    return last


def _context(text: str, s: int, e: int) -> str:
    return re.sub(r"\s+", " ", text[max(0, s - 90): e + 90]).strip()


def _date_in(s: str) -> tuple[str, str] | None:
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", s)
    if m:
        dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(yy, mm, dd).isoformat(), "Read as DD/MM/YYYY (the usual Indian format); check the original."
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(\d{4})\b", s, re.I)
    if m:
        try:
            return date(int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1))).isoformat(), None
        except ValueError:
            return None
    return None


def extract_candidates(pages: list[str]) -> list[Candidate]:
    out: list[Candidate] = []
    seen: set[tuple[str, int, int, str]] = set()

    def add(term: str, pid: str, page_no: int, text: str, m: re.Match, value: str, normalized: str, note: str | None = None, span=None) -> None:
        s, e = span or (m.start(), m.end())
        key = (term, page_no, s, normalized)
        if key in seen:
            return
        seen.add(key)
        out.append(Candidate(term, pid, re.sub(r"\s+", " ", text[s:e]).strip(), value, normalized, page_no, s, e,
                             _clause_before(text, s), _context(text, s, e), note))

    for idx, text in enumerate(pages, 1):
        for m in re.finditer(r"(?:sanctioned|loan|facility)\s+amount[^.\d₹]{0,40}?" + AMT, text, re.I):
            v = _amount(m.group(1)); add("principal", "principal.amount", idx, text, m, v, v)
        for m in re.finditer(r"(?:tenure|repayment\s+period|loan\s+term)[^.\d]{0,40}?(\d{1,3})\s*(months?|years?|yrs?)", text, re.I):
            n = int(m.group(1)) * (12 if m.group(2).lower().startswith(("y")) else 1)
            add("tenure_months", "tenure.months", idx, text, m, str(n), str(n), "Converted from years." if m.group(2).lower().startswith("y") else None)
        for m in re.finditer(r"(?:\bEMI\b|equated\s+monthly\s+instal+ment)[^.\d₹]{0,50}?" + AMT, text, re.I):
            v = _amount(m.group(1)); add("emi", "emi.amount", idx, text, m, v, v)
        for m in re.finditer(r"(?:rate\s+of\s+interest|interest\s+rate|\bROI\b)(?:(?!spread|margin|plus|\+|linked|benchmark|repo)[^.\d]){0,60}?" + PCT, text, re.I):
            add("interest_rate", "rate.stated", idx, text, m, m.group(1), m.group(1))
        for pat, pid in ((r"(?:spread|margin)\s+(?:of\s+)?" + PCT, "spread.of"),
                         (r"(?:repo\s*rate|benchmark|RLLR|EBLR|T-?bill)[^.\n]{0,40}?(?:\+|plus)\s*" + PCT, "spread.plus")):
            for m in re.finditer(pat, text, re.I):
                add("spread", pid, idx, text, m, m.group(1), _percent_to_fraction(m.group(1)))
        for m in re.finditer(r"\b(?:RBI\s+)?(repo\s*rate|RLLR|EBLR|MCLR|T-?bill)\b", text, re.I):
            add("benchmark_name", "benchmark.named", idx, text, m, re.sub(r"\s+", " ", m.group(0)).strip(), re.sub(r"\s+", " ", m.group(0)).strip(),
                "Wording as found. Use the exact benchmark name of your loaded history.")
        for m in re.finditer(r"(?:reset|revis\w+|review)[^.]{0,80}?(?:every|each|at\s+intervals\s+of)\s+(\d{1,2}|one|two|three|four|six|twelve)\s*\(?\d{0,2}\)?\s*months?", text, re.I):
            tok = m.group(1).lower(); n = int(tok) if tok.isdigit() else NUMWORDS[tok]
            if 1 <= n <= 60:
                add("reset_frequency_months", "reset.every_n_months", idx, text, m, str(n), str(n))
        for m in re.finditer(r"\b(quarterly|half[- ]yearly|six[- ]monthly|annually|yearly)\b", text, re.I):
            window = text[max(0, m.start() - 70): m.end() + 70].lower()
            if re.search(r"reset|revis|review", window):
                n = FREQ_WORDS[re.sub(r"\s+", " ", m.group(1).lower()).replace(" ", "-") if "-" in m.group(1) else re.sub(r"\s+", " ", m.group(1).lower())]
                add("reset_frequency_months", "reset.frequency_word", idx, text, m, str(n), str(n))
        for m in re.finditer(r"reset", text, re.I):
            window_s = max(0, m.start() - 100); window = text[window_s: m.end() + 200]
            found = _date_in(window)
            if found:
                dm = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b|\b\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}\b", window)
                span = (window_s + dm.start(), window_s + dm.end())
                add("first_reset_date", "reset.date", idx, text, m, found[0], found[0], found[1], span=span)
        for pat, val, pid in ((r"(?:actual\s*/\s*365|act\s*/\s*365)", "ACT_365", "daycount.act365"),
                              (r"(?:actual\s*/\s*360|act\s*/\s*360)", "ACT_360", "daycount.act360"),
                              (r"30\s*/\s*360", "THIRTY_360", "daycount.30360"),
                              (r"(?:interest|calculated|computed)[^.]{0,80}?\b365\s+days", "ACT_365", "daycount.365days"),
                              (r"(?:interest|calculated|computed)[^.]{0,80}?\b360\s+days", "ACT_360", "daycount.360days")):
            for m in re.finditer(pat, text, re.I):
                add("day_count", pid, idx, text, m, val, val)
        for m in re.finditer(r"[^.]{0,120}\b(?:EMI|instal+ment)\b[^.]{0,80}?(?:revised|recalculated|re-?computed|will\s+change|will\s+increase|will\s+decrease)[^.]{0,60}", text, re.I):
            if re.search(r"reset|revis|benchmark|repo|rate", m.group(0), re.I):
                add("reset_effect", "effect.emi_revised", idx, text, m, "RECALC_EMI", "RECALC_EMI")
        for m in re.finditer(r"[^.]{0,120}\btenure\b[^.]{0,60}?(?:extended|increased|reduced|shortened|adjusted|vary|varied)[^.]{0,60}", text, re.I):
            if re.search(r"reset|revis|benchmark|repo|rate", m.group(0), re.I):
                add("reset_effect", "effect.tenure_changes", idx, text, m, "EXTEND_TENURE", "EXTEND_TENURE")
        for m in re.finditer(r"(processing\s+fee|administrative\s+(?:fee|charges)|prepayment\s+(?:charges|penalty|fee)|foreclosure\s+charges|penal\s+(?:interest|charges)|late\s+payment\s+(?:fee|charges)|cheque\s+bounce\s+charges)[^.\n]{0,80}?(?:" + AMT + "|" + PCT + ")", text, re.I):
            name = re.sub(r"\s+", " ", m.group(1)).strip().lower()
            amt = f"₹{_amount(m.group(2))}" if m.group(2) else f"{m.group(3)}%"
            add("charge", "charge.named", idx, text, m, f"{name}: {amt}", f"{name}: {amt}")
    out.sort(key=lambda c: (c.page, c.char_start))
    return out


def conflicting_terms(cands: list[Candidate]) -> dict[str, list[str]]:
    """Terms for which more than one distinct value was found, with those values (informational charges excluded)."""
    vals: dict[str, set[str]] = {}
    for c in cands:
        if c.term != "charge":
            vals.setdefault(c.term, set()).add(c.normalized)
    return {t: sorted(v) for t, v in vals.items() if len(v) > 1}
