"""Policy summary extraction (feature 1.13). Pure: no I/O, deterministic.

The summary-card fields of PRD F3 are read from the structured policy (services/structure.py), clause
by clause. Every value keeps where it came from: the page, section, clause and the sentence it was read
from (the quote). A value found once in a plain statement is confident; a value stated in two different
ways, or only guessed from a heading, is below the threshold and marked "needs review". A field the
policy doesn't state has no value and needs review too.
"""

import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date

from policylens.domain.errors import NotFound
from policylens.domain.models import AnonymousSession, PolicySummary, SummaryCitation, SummaryField
from policylens.domain.ports import PolicyFieldStore
from policylens.domain.summary_fields import CONFIDENCE_THRESHOLD as CONFIDENCE_THRESHOLD
from policylens.domain.summary_fields import FIELD_KEYS as FIELD_KEYS
from policylens.domain.summary_fields import LABELS, UNITS
from policylens.services.policies import POLICY_NOT_FOUND
from policylens.services.structure import PREAMBLE, Structure

SURE = 0.9
GUESS = 0.6
CONFLICT = 0.5
TOP_EXCLUSIONS = 5
QUOTE_MAX = 300

Value = int | str | list[str]


@dataclass(frozen=True)
class Citation:
    page: int
    section: str
    clause_id: str | None
    quote: str


@dataclass(frozen=True)
class ExtractedField:
    key: str
    value: Value | None
    confidence: float
    citation: Citation | None

    @property
    def label(self) -> str:
        return LABELS[self.key]

    @property
    def unit(self) -> str | None:
        return UNITS.get(self.key)

    @property
    def needs_review(self) -> bool:
        return self.value is None or self.confidence < CONFIDENCE_THRESHOLD


@dataclass(frozen=True)
class Statement:
    """One sentence of a clause, with the page it starts on. `title` is the clause's own heading
    ("Co-payment" in "5.3 Co-payment. A co-payment of 10% applies.")."""

    section: str
    clause_id: str | None
    title: str
    text: str
    page: int

    def cite(self) -> Citation:
        return Citation(page=self.page, section=self.section, clause_id=self.clause_id, quote=self.text[:QUOTE_MAX])


_SENTENCE = re.compile(r"(?<=[.;!?])\s+(?=[A-Z\"'\u201c(])")
_CLAUSE_HEAD = re.compile(r"^\d{1,2}(?:\.\d{1,3}){1,3}[.)]?\s+")
_TITLE = re.compile(r"^(?P<title>[A-Z][^.:]{1,60})\.\s+(?=\S)")


def statements(doc: Structure) -> Iterator[Statement]:
    """Every sentence of the policy in reading order. A sentence that runs onto the next page is quoted
    up to the page break, so its quote is always found on its page."""
    for section in doc.sections:
        for clause in section.clauses:
            title = ""
            first = True
            buffer: list[tuple[str, int]] = []
            for line in clause.lines:
                text = line.text.strip()
                if first:
                    text = _CLAUSE_HEAD.sub("", text) if clause.clause_id else text
                    if clause.clause_id and (m := _TITLE.match(text)):
                        title = m.group("title").strip()
                    first = False
                buffer.append((text, line.page))
            yield from _sentences(section.title, clause.clause_id, title, buffer)


def _sentences(section: str, clause_id: str | None, title: str, lines: list[tuple[str, int]]) -> Iterator[Statement]:
    if clause_id is None:
        # Unnumbered text (the preamble): each line is a statement of its own ("Insurer: X").
        for text, page in lines:
            if text:
                yield Statement(section, None, title, text, page)
        return
    joined = ""
    starts: list[tuple[int, int]] = []  # (offset in joined, page)
    for text, page in lines:
        if joined:
            joined += " "
        starts.append((len(joined), page))
        joined += text
    offset = 0
    for sentence in _SENTENCE.split(joined):
        begin = joined.index(sentence, offset)
        offset = begin + len(sentence)
        page = max(p for start, p in starts if start <= begin)
        # Cut the quote at the page break, if the sentence runs onto the next page.
        later = [start for start, p in starts if start > begin and p != page]
        quote = joined[begin : min(later)].strip() if later and min(later) < offset else sentence
        yield Statement(section, clause_id, title, quote if len(quote) >= 12 else sentence, page)


# Values ------------------------------------------------------------------------------------------

_AMOUNT = re.compile(
    r"(?:(?:rs\.?|inr|\u20b9)\s*(?P<a>\d[\d,]*(?:\.\d+)?)\s*(?P<au>lakhs?|crores?)?)"
    r"|(?:(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?P<bu>lakhs?|crores?)?\s*(?:rupees|inr))",
    re.IGNORECASE,
)
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
_DURATION = re.compile(r"(\d{1,3})\s*(days?|months?|years?)", re.IGNORECASE)
_MONTHS = {
    m: i
    for i, m in enumerate(
        ("january", "february", "march", "april", "may", "june", "july")
        + ("august", "september", "october", "november", "december"),
        start=1,
    )
}
_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})")
_NUMERIC_DATE = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})")


def amount(text: str) -> int | None:
    m = next(_AMOUNT.finditer(text), None)
    if m is None:
        return None
    digits, unit = (m.group("a"), m.group("au")) if m.group("a") else (m.group("b"), m.group("bu"))
    value = float(digits.replace(",", ""))
    if unit:
        value *= 10_000_000 if unit.lower().startswith("crore") else 100_000
    return round(value)


def percent(text: str) -> int | None:
    m = next(_PERCENT.finditer(text), None)
    return round(float(m.group(1))) if m else None


def months(text: str) -> int | None:
    m = next(_DURATION.finditer(text), None)
    if m is None:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    if unit.startswith("year"):
        return n * 12
    if unit.startswith("month"):
        return n
    return None


def days(text: str) -> int | None:
    m = next(_DURATION.finditer(text), None)
    if m is None:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    return n if unit.startswith("day") else n * 30 if unit.startswith("month") else None


def dates(text: str) -> list[date]:
    found: list[date] = []
    for d, month, y in _DATE.findall(text):
        if (number := _MONTHS.get(month.lower())) is not None:
            try:
                found.append(date(int(y), number, int(d)))
            except ValueError:
                continue
    for d, mo, y in _NUMERIC_DATE.findall(text):
        try:
            found.append(date(int(y), int(mo), int(d)))
        except ValueError:
            continue
    return found


def _after_label(text: str, *labels: str) -> str | None:
    for label in labels:
        m = re.match(rf"^\s*{label}\s*[:\-\u2013]\s*(?P<v>.+?)\s*\.?$", text, re.IGNORECASE)
        if m:
            return m.group("v").strip()
    return None


def _has(text: str, pattern: str) -> bool:
    return next(re.finditer(pattern, text, re.IGNORECASE), None) is not None


_NONE = r"\b(?:no|not|nil|without|none)\b"


# Fields ------------------------------------------------------------------------------------------

Finder = Callable[[Statement], Value | None]


def _insurer(s: Statement) -> Value | None:
    if (v := _after_label(s.text, "insurer", "insurance company", "issued by")) is not None:
        return v
    m = next(re.finditer(r"\bissued by (?P<v>[A-Z][\w&.,' -]{2,80}?)\.?$", s.text), None)
    return m.group("v").strip() if m else None


def _plan_name(s: Statement) -> Value | None:
    return _after_label(s.text, "plan name", "plan", "product name", "product")


def _plan_from_title(s: Statement) -> Value | None:
    if s.section != PREAMBLE:
        return None
    m = re.match(r"^(?P<v>[A-Z][\w&' ]{2,60}?)\s+[-\u2013\u2014]\s+policy wording$", s.text, re.IGNORECASE)
    return m.group("v").strip() if m else None


def _policy_period(s: Statement) -> Value | None:
    if not _has(s.text, r"policy period|period of (?:insurance|cover)"):
        return None
    found = dates(s.text)
    return f"{found[0].isoformat()}/{found[1].isoformat()}" if len(found) >= 2 else None


def _sum_insured(s: Statement) -> Value | None:
    if s.section != PREAMBLE and not _has(s.title, r"sum insured"):
        return None
    if (v := _after_label(s.text, "sum insured", "sum assured")) is not None:
        return amount(v)
    return None


def _deductible(s: Statement) -> Value | None:
    if not _has(s.text, r"deductible"):
        return None
    if _has(s.text, rf"{_NONE}[^.]*deductible|deductible[^.]*{_NONE}"):
        return 0
    return amount(s.text)


def _co_pay(s: Statement) -> Value | None:
    if not _has(s.text, r"co-?pay"):
        return None
    if _has(s.text, rf"{_NONE}[^.%]*co-?pay"):
        return 0
    return percent(s.text)


def _room_rent(s: Statement) -> Value | None:
    if not _has(s.text, r"room rent"):
        return None
    if (p := percent(s.text)) is not None and _has(s.text, r"sum insured"):
        return f"{p}% of sum insured per day"
    if _has(s.text, rf"{_NONE}[^.]*(?:limit|cap)|not capped|any room"):
        return "No limit"
    if _has(s.text, r"single private"):
        return "Single private room"
    return None


def _initial_waiting(s: Statement) -> Value | None:
    if s.section != PREAMBLE and _has(s.section, r"definition"):
        return None
    if _has(s.title + " " + s.text, r"initial waiting|first \d+ days|waiting period of \d+ days"):
        return days(s.text)
    return None


def _ped_waiting(s: Statement) -> Value | None:
    if _has(s.section, r"definition") or not _has(s.title + " " + s.text, r"pre-?existing"):
        return None
    return months(s.text) if _has(s.text, r"waiting|after|covered") else None


def _specific_waiting(s: Statement) -> Value | None:
    if _has(s.section, r"definition") or _has(s.title + " " + s.text, r"pre-?existing"):
        return None
    if _has(s.title + " " + s.text, r"(?:specified|specific|listed|named) (?:illness|disease|condition)"):
        return months(s.text)
    return None


def _restoration(s: Statement) -> Value | None:
    if not _has(s.title + " " + s.text, r"restor"):
        return None
    if _has(s.text, rf"{_NONE}\b[^.]*(?:available|covered|offered)|{_NONE} restoration"):
        return "Not covered"
    p = percent(s.text)
    return f"{p}% of sum insured" if p is not None else None


def _no_claim_bonus(s: Statement) -> Value | None:
    if not _has(s.title + " " + s.text, r"no[- ]claim bonus|claim-free|cumulative bonus"):
        return None
    found = _PERCENT.findall(s.text)
    if len(found) >= 2:
        return f"{round(float(found[0]))}% per claim-free year, up to {round(float(found[1]))}%"
    return None


SINGLE: dict[str, tuple[Finder, ...]] = {
    "insurer": (_insurer,),
    "plan_name": (_plan_name, _plan_from_title),
    "policy_period": (_policy_period,),
    "sum_insured": (_sum_insured,),
    "deductible": (_deductible,),
    "co_pay": (_co_pay,),
    "room_rent_limit": (_room_rent,),
    "initial_waiting_period": (_initial_waiting,),
    "ped_waiting_period": (_ped_waiting,),
    "specific_disease_waiting_period": (_specific_waiting,),
    "restoration_benefit": (_restoration,),
    "no_claim_bonus": (_no_claim_bonus,),
}


def _single(key: str, found: list[Statement]) -> ExtractedField:
    """The first value a finder reads; a later finder in the list is a weaker guess. Two different values
    from the strongest finder make the field uncertain."""
    for rank, finder in enumerate(SINGLE[key]):
        hits = [(v, s) for s in found if (v := finder(s)) is not None]
        if not hits:
            continue
        value, source = hits[0]
        distinct = {str(v) for v, _ in hits}
        confidence = CONFLICT if len(distinct) > 1 else SURE if rank == 0 else GUESS
        return ExtractedField(key, value, confidence, source.cite())
    return ExtractedField(key, None, 0.0, None)


def _sub_limits(found: list[Statement]) -> ExtractedField:
    items: dict[str, int] = {}
    first: Statement | None = None
    for s in found:
        if not _has(s.title, r"sub-?limit") and not _has(s.text, r"\blimited to\b|\bsub-?limit of\b"):
            continue
        if _has(s.title + " " + s.text, r"room rent|co-?pay|deductible|sum insured"):
            continue
        value = amount(s.text)
        name = re.sub(r"\s*sub-?limit\s*$", "", s.title, flags=re.IGNORECASE).strip()
        if value is None or not name:
            continue
        items.setdefault(name, value)
        first = first or s
    if not items or first is None:
        return ExtractedField("key_sub_limits", None, 0.0, None)
    listed = sorted(f"{name}: {limit}" for name, limit in items.items())
    return ExtractedField("key_sub_limits", listed, SURE, first.cite())


def _exclusions(found: list[Statement]) -> ExtractedField:
    titles: list[str] = []
    first: Statement | None = None
    for s in found:
        if not _has(s.section, r"exclusion|not covered") or s.clause_id is None or not s.title:
            continue
        if s.title not in titles:
            titles.append(s.title)
            first = first or s
    if not titles or first is None:
        return ExtractedField("top_exclusions", None, 0.0, None)
    return ExtractedField("top_exclusions", titles[:TOP_EXCLUSIONS], SURE, first.cite())


def summarize(doc: Structure) -> list[ExtractedField]:
    """Every summary-card field, in card order."""
    found = list(statements(doc))
    fields = {key: _single(key, found) for key in SINGLE}
    fields["key_sub_limits"] = _sub_limits(found)
    fields["top_exclusions"] = _exclusions(found)
    return [fields[key] for key in FIELD_KEYS]


def stored(fields: list[ExtractedField], document_id: uuid.UUID) -> list[SummaryField]:
    """The extracted fields as they are stored and shown, each citing the document it was read from."""
    return [
        SummaryField(
            key=f.key,
            label=f.label,
            value=f.value,
            unit=f.unit,
            confidence=round(f.confidence, 3),
            needs_review=f.needs_review,
            citation=None
            if f.citation is None
            else SummaryCitation(
                document_id=document_id,
                page=f.citation.page,
                section=f.citation.section,
                clause_id=f.citation.clause_id,
                quote=f.citation.quote,
            ),
        )
        for f in fields
    ]


class SummaryService:
    def __init__(self, fields: PolicyFieldStore) -> None:
        self._fields = fields

    async def summary(self, session: AnonymousSession, policy_id: uuid.UUID) -> PolicySummary:
        """The policy's summary card; empty until its document has been read. Another session's policy is
        not found, the same as one that doesn't exist."""
        found = await self._fields.current(session.user_id, policy_id)
        if found is None:
            raise NotFound(POLICY_NOT_FOUND)
        return PolicySummary(
            policy_id=policy_id,
            confidence_threshold=CONFIDENCE_THRESHOLD,
            fields=found,
        )
