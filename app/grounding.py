"""Typed span extraction and figure grounding for cited-answer turns.

The model writes prose; this module checks it. Every numeral in an answer
must be traceable to a typed span the source issued, or to a certified
formula result. A span carries an ID, a type (number, percentage, money,
date, duration, count, identifier) and the value it was parsed from, so a
claim can cite the exact span behind each figure. Quotations are checked
against the cited span text.

Nothing here rewrites the answer: a failed check is a named refusal
(``ungrounded_figure`` / ``quotation_not_in_source``), never a silent fix.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

AUTHORITY = "code-grounded"

_NUM = r"-?\d[\d,]*(?:\.\d+)?"
# Currency is whatever the SOURCE states (no tenant currency is assumed):
# an ISO-4217 style alphabetic code or a currency symbol next to the amount.
_CURRENCY_TOKEN_RE = re.compile(r"\b[A-Z]{3}\b")
_CURRENCY_SYMBOLS = ("$", "€", "£", "¥", "₹", "₪", "﷼")

_MONEY_RE = re.compile(
    r"(?:(?P<code>[A-Z]{3})\s*)?(?P<symbol>[" + "".join(_CURRENCY_SYMBOLS) + r"])?\s*"
    r"(?P<number>" + _NUM + r")\s*(?P<code2>[A-Z]{3})?"
)
_DATE_ISO_RE = re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b")
_DATE_TEXT_RE = re.compile(
    r"\b(?P<day>\d{1,2})\s+(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"[a-z]*\s+(?P<year>\d{4})\b",
    re.IGNORECASE,
)
_IDENTIFIER_RE = re.compile(
    r"\b(?P<kind>clause|section|article|order|page|row|line|schedule|annex|appendix)"
    r"\s+(?P<identifier>[A-Za-z]?\d+(?:[.\-]\d+)*)\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\b(?P<number>" + _NUM + r")\s*"
    r"(?P<unit>seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"(?P<number>" + _NUM + r")\s*%")
_NUMBER_RE = re.compile(r"(?<![\w.])" + _NUM + r"(?![\w])")
_QUOTED_RE = re.compile(r"[\"“”']([^\"“”']{2,300})[\"“”']")
_LIST_MARKER_RE = re.compile(r"^\s*(?:\d+[.)]|[a-zA-Z][.)])\s", re.MULTILINE)


@dataclass
class Span:
    """One typed value a source issued, with the ID the model may cite."""

    id: str
    kind: str
    value: Any
    text: str
    unit: str = ""
    start: int = 0
    end: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "value": self.value,
            "unit": self.unit,
            "text": self.text,
            "start": self.start,
            "end": self.end,
        }


def _decimal(raw: str) -> Optional[Decimal]:
    try:
        return Decimal(str(raw).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None


def _decimal_places(raw: str) -> int:
    body = str(raw).replace(",", "")
    return len(body.split(".", 1)[1]) if "." in body else 0


def _span_id(file: str, index: int) -> str:
    stem = (file or "turn").replace(" ", "_")
    return f"{stem}#s{index}"


def extract_spans(
    text: str, file: str = "", location: Optional[Dict[str, Any]] = None
) -> List[Span]:
    """Parse every typed value out of ``text`` and give it a stable span ID.

    Parsing order matters: money and percentages claim their numbers before
    the bare-number pass, so a coded amount is one money span rather than a
    currency token plus an unrelated count.
    """
    source = str(text or "")
    spans: List[Span] = []
    claimed: List[Tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return all(end <= a or start >= b for a, b in claimed)

    def add(kind: str, value: Any, raw: str, unit: str, start: int, end: int) -> None:
        spans.append(
            Span(
                id=_span_id(file, len(spans) + 1),
                kind=kind,
                value=value,
                text=raw,
                unit=unit,
                start=start,
                end=end,
            )
        )
        claimed.append((start, end))

    for match in _IDENTIFIER_RE.finditer(source):
        add(
            "identifier",
            match.group("identifier"),
            match.group(0),
            match.group("kind").lower(),
            match.start(),
            match.end(),
        )
    for match in _DATE_ISO_RE.finditer(source):
        add("date", match.group(0), match.group(0), "date", match.start(), match.end())
    for match in _DATE_TEXT_RE.finditer(source):
        add("date", match.group(0), match.group(0), "date", match.start(), match.end())
    for match in _PERCENT_RE.finditer(source):
        if not free(match.start(), match.end()):
            continue
        number = match.group("number")
        add("percentage", float(_decimal(number) or 0), match.group(0), "%", match.start(), match.end())
    for match in _MONEY_RE.finditer(source):
        if not free(match.start(), match.end()):
            continue
        symbol = match.group("symbol") or ""
        code = (match.group("code") or match.group("code2") or "").upper()
        if not symbol and not code:
            continue
        raw_number = match.group("number")
        unit = code or symbol
        add(
            "money",
            float(_decimal(raw_number) or 0),
            match.group(0).strip(),
            unit,
            match.start(),
            match.end(),
        )
    for match in _DURATION_RE.finditer(source):
        if not free(match.start(), match.end()):
            continue
        unit = match.group("unit").lower().rstrip("s")
        add(
            "duration",
            float(_decimal(match.group("number")) or 0),
            match.group(0),
            unit,
            match.start(),
            match.end(),
        )
    for match in _NUMBER_RE.finditer(source):
        if not free(match.start(), match.end()):
            continue
        add(
            "count",
            float(_decimal(match.group(0)) or 0),
            match.group(0),
            "",
            match.start(),
            match.end(),
        )
    spans.sort(key=lambda span: (span.start, span.end))
    # Re-issue IDs in source order after the sort, so span order is readable.
    for index, span in enumerate(spans, start=1):
        span.id = _span_id(file, index)
    return spans


def _token_unit(token: str) -> str:
    code = _CURRENCY_TOKEN_RE.search(token)
    if code:
        return code.group(0)
    for symbol in _CURRENCY_SYMBOLS:
        if symbol in token:
            return symbol
    if "%" in token:
        return "%"
    for unit in ("second", "minute", "hour", "day", "week", "month", "year"):
        if unit in token.lower():
            return unit
    return ""


def _token_number(token: str) -> Tuple[Optional[Decimal], int]:
    match = re.search(_NUM, token)
    if not match:
        return None, 0
    return _decimal(match.group(0)), _decimal_places(match.group(0))


def _equals(value: Decimal, target: Any, places: int) -> bool:
    try:
        target_dec = Decimal(str(target))
    except (InvalidOperation, ValueError):
        return False
    if places == 0:
        return target_dec == value.quantize(Decimal("1")) or target_dec == value
    tolerance = Decimal(1).scaleb(-places) / 2
    return abs(value - target_dec) <= tolerance


def _spans_text(spans: Sequence[Span]) -> str:
    return " \n ".join(span.text for span in spans)


def _token_unit_with_context(text: str, start: int, end: int) -> str:
    """The unit stated around a numeral, not only inside its match."""
    window = text[max(0, start - 10) : min(len(text), end + 4)]
    return _token_unit(window)


def ground_answer(
    answer_text: str,
    spans: Sequence[Span],
    formula_result: Optional[Dict[str, Any]] = None,
    formula_id: str = "",
) -> Dict[str, Any]:
    """Check every figure and quotation in ``answer_text``.

    Returns a record with the cited span IDs, one figure check per numeral,
    and a list of named violations. ``ok`` is False when any numeral is not
    inside a typed value or a cited formula result, when a unit contradicts
    its span, or when a quotation is absent from the cited source text.
    """
    text = str(answer_text or "")
    formula_value = None
    if isinstance(formula_result, dict) and formula_result.get("status") == "evaluated":
        try:
            formula_value = Decimal(str(formula_result.get("value")))
        except (InvalidOperation, ValueError):
            formula_value = None

    figure_checks: List[Dict[str, Any]] = []
    violations: List[Dict[str, Any]] = []
    cited_ids: List[str] = []
    formula_cited = False

    # Numbers that are part of a date, clause reference or list marker are
    # not free-standing figures: they are checked as typed values (or
    # skipped as formatting) rather than compared to a money/count span.
    typed_in_answer: List[Tuple[int, int, str, str]] = []
    for pattern, kind in (
        (_DATE_ISO_RE, "date"),
        (_DATE_TEXT_RE, "date"),
        (_IDENTIFIER_RE, "identifier"),
    ):
        for match in pattern.finditer(text):
            typed_in_answer.append((match.start(), match.end(), kind, match.group(0)))
    list_marker_ranges = [
        (match.start(), match.start() + 4) for match in _LIST_MARKER_RE.finditer(text)
    ]
    handled_typed: set = set()

    def enclosing_typed(start: int, end: int):
        for a, b, kind, raw in typed_in_answer:
            if start >= a and end <= b:
                return a, b, kind, raw
        return None

    def inside(ranges: Iterable[Tuple[int, int]], start: int, end: int) -> bool:
        return any(start >= a and end <= b for a, b in ranges)

    for match in _NUMBER_RE.finditer(text):
        token = match.group(0)
        number, places = _token_number(token)
        if number is None:
            continue
        enclosing = enclosing_typed(match.start(), match.end())
        if enclosing is not None:
            a, b, kind, raw = enclosing
            if (a, b) in handled_typed:
                continue
            handled_typed.add((a, b))
            typed_span = next(
                (
                    span
                    for span in spans
                    if span.kind == kind
                    and (span.text == raw or str(span.value) == raw)
                ),
                None,
            )
            if typed_span is None:
                violations.append({"kind": "ungrounded_figure", "token": raw})
            else:
                if typed_span.id not in cited_ids:
                    cited_ids.append(typed_span.id)
                figure_checks.append(
                    {"token": raw, "supported_by": "span", "span_id": typed_span.id}
                )
            continue
        if inside(list_marker_ranges, match.start(), match.end()):
            continue
        matched: Optional[Span] = None
        for span in spans:
            if span.kind in ("date", "identifier"):
                continue
            if not isinstance(span.value, (int, float)):
                continue
            if _equals(number, span.value, places):
                found_unit = _token_unit_with_context(text, match.start(), match.end())
                if found_unit and span.unit and found_unit != span.unit:
                    violations.append(
                        {
                            "kind": "unit_mismatch",
                            "token": token,
                            "span_id": span.id,
                            "expected_unit": span.unit,
                            "found_unit": found_unit,
                        }
                    )
                matched = span
                break
        if matched is not None:
            if matched.id not in cited_ids:
                cited_ids.append(matched.id)
            figure_checks.append(
                {"token": token, "supported_by": "span", "span_id": matched.id}
            )
            continue
        if formula_value is not None and _equals(number, formula_value, places):
            formula_cited = True
            figure_checks.append(
                {
                    "token": token,
                    "supported_by": "formula",
                    "formula_id": str(formula_id or formula_result.get("formula_id") or ""),
                }
            )
            continue
        # A date or clause identifier written in the answer must also match
        # a typed span of that kind, not a bare number.
        typed = next(
            (
                span
                for span in spans
                if span.kind in ("date", "identifier")
                and (span.text == token or str(span.value) == token)
            ),
            None,
        )
        if typed is not None:
            if typed.id not in cited_ids:
                cited_ids.append(typed.id)
            figure_checks.append(
                {"token": token, "supported_by": "span", "span_id": typed.id}
            )
            continue
        violations.append({"kind": "ungrounded_figure", "token": token})

    cited_spans = [span for span in spans if span.id in cited_ids]
    source_text = _spans_text(cited_spans) if cited_spans else ""
    for match in _QUOTED_RE.finditer(text):
        quote = match.group(1).strip()
        if not quote or not any(char.isalnum() for char in quote):
            continue
        if quote not in source_text and quote not in _spans_text(spans):
            violations.append({"kind": "quotation_not_in_source", "quote": quote})

    return {
        "ok": not violations,
        "authority": AUTHORITY,
        "cited_span_ids": cited_ids,
        "formula_cited": formula_cited,
        "figure_checks": figure_checks,
        "violations": violations,
        "spans": [span.to_dict() for span in spans],
    }
