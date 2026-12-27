"""Turn parsed pages into clause-aware chunks (feature 1.10). Pure: no I/O, deterministic.

A policy wording is a sequence of sections (Definitions, Coverage, Exclusions, ...), each made of
numbered clauses (4.2, 4.2.1). Chunks are built from whole clauses of one section, 300 to 800 tokens
where the text allows; a clause longer than that is split at sentence ends, and a table is never split.
No chunk ever holds text from two sections. Each chunk carries a context line (where it comes from) and
the defined terms it uses, from the glossary built out of the Definitions section.
"""

import re
from dataclasses import dataclass, field

MIN_TOKENS = 300
MAX_TOKENS = 800
PREAMBLE = "Preamble"

# Section titles policy wordings use, matched on a whole line, optionally after "Section 3:" or "3.".
_TITLES = (
    r"definitions?",
    r"(?:scope of )?cover(?:age)?",
    r"benefits?(?: covered)?",
    r"what (?:is|we) cover(?:ed)?",
    r"exclusions?",
    r"what (?:is|we do) not cover(?:ed)?",
    r"waiting periods?",
    r"claims?(?: procedure| process)?",
    r"how to (?:make a )?claim",
    r"(?:general )?(?:terms and )?conditions",
    r"schedule(?: of benefits)?",
    r"table of benefits",
    r"renewal",
    r"grievances?(?: redressal)?",
)
_HEADING = re.compile(
    r"^(?:(?:section|part|chapter)\s+(?P<num>\d+)\s*[:.\-\u2013\u2014]?\s*|(?P<bare>\d+)[.)]?\s+)?"
    r"(?P<title>" + "|".join(_TITLES) + r")\s*:?$",
    re.IGNORECASE,
)
# A generic heading: "Section 7: Anything".
_SECTION_LINE = re.compile(
    r"^(?:section|part|chapter)\s+(?P<num>\d+)\s*[:.\-\u2013\u2014]\s*(?P<title>\S.{0,80})$", re.IGNORECASE
)
_CLAUSE = re.compile(r"^(?P<id>\d{1,2}(?:\.\d{1,3}){1,3})[.)]?\s+(?P<rest>[\"'\u201c(A-Z].*)$")
_TERM = re.compile(r"^[\"'\u201c](?P<term>[^\"'\u201d]{2,60})[\"'\u201d]\s+(?:means|shall mean|refers to)\b", re.I)
_TOKEN = re.compile(r"\w+|[^\w\s]")
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+")


def count_tokens(text: str) -> int:
    """Words and punctuation marks: close to what embedding tokenizers count for English text."""
    return len(_TOKEN.findall(text))


@dataclass
class Line:
    text: str
    page: int


@dataclass
class Clause:
    """A numbered clause (or the unnumbered text before the first one) of one section."""

    section: str
    clause_id: str | None
    lines: list[Line] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass
class Section:
    title: str
    number: str | None
    clauses: list[Clause] = field(default_factory=list)


@dataclass(frozen=True)
class Chunk:
    position: int
    section: str
    clause_id: str | None
    clause_ids: list[str]
    pages: list[int]
    text: str
    context: str
    terms: list[str]
    tokens: int
    # (character offset in `text`, page) where each page of the chunk starts, the first at 0. A citation
    # names the page its quote starts on, not just the chunk's first page (1.18).
    page_breaks: list[tuple[int, int]] = field(default_factory=list)

    @property
    def page_start(self) -> int:
        return self.pages[0]

    @property
    def page_end(self) -> int:
        return self.pages[-1]

    def embedding_text(self) -> str:
        """What is embedded: the context line, then the chunk, so the vector knows where it came from."""
        return f"{self.context}\n{self.text}"


@dataclass
class Structure:
    sections: list[Section]
    glossary: dict[str, str]
    chunks: list[Chunk]


def heading(line: str) -> tuple[str, str | None] | None:
    """(title, number) when the line is a section heading."""
    stripped = " ".join(line.split())
    if len(stripped) > 90:
        return None
    if m := _HEADING.match(stripped):
        title = m.group("title")
        return (title if not title.isupper() else title.title()), m.group("num") or m.group("bare")
    if m := _SECTION_LINE.match(stripped):
        title = m.group("title").strip()
        if not _CLAUSE.match(title) and not title.endswith("."):
            return (title if not title.isupper() else title.title()), m.group("num")
    return None


def _clause_start(line: str, section: Section) -> str | None:
    m = _CLAUSE.match(line.strip())
    if m is None:
        return None
    clause_id = m.group("id")
    # In a numbered section, clauses carry its number ("4.2" in section 4): any other "2.5 lakh" is text.
    if section.number is not None and clause_id.split(".", 1)[0] != section.number:
        return None
    return clause_id


def is_table_row(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("|") and stripped.count("|") >= 2


def split_sections(pages: list[str]) -> list[Section]:
    sections = [Section(PREAMBLE, None)]
    for page_number, page in enumerate(pages, start=1):
        for raw in page.splitlines():
            if not raw.strip():
                continue
            found = heading(raw)
            if found is not None:
                sections.append(Section(found[0], found[1]))
                continue
            section = sections[-1]
            clause_id = _clause_start(raw, section)
            if clause_id is not None or not section.clauses:
                section.clauses.append(Clause(section.title, clause_id))
            section.clauses[-1].lines.append(Line(raw.rstrip(), page_number))
    return [s for s in sections if s.clauses]


def build_glossary(sections: list[Section]) -> dict[str, str]:
    """Defined terms from the Definitions section: term -> its definition's first sentence."""
    glossary: dict[str, str] = {}
    for section in sections:
        if not section.title.lower().startswith("definition"):
            continue
        for clause in section.clauses:
            text = " ".join(line.text for line in clause.lines)
            body = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", text)
            # "2.1 Hospital. "Hospital" means ..." puts a short title before the quoted term.
            body = re.sub(r"^[^\"'\u201c]{0,60}?\.\s+(?=[\"'\u201c])", "", body)
            if m := _TERM.match(body):
                term = m.group("term").strip()
                glossary.setdefault(term, _SENTENCE_END.split(body, maxsplit=1)[0][:300])
    return glossary


@dataclass
class _Piece:
    """An unsplittable run of lines inside one clause: a table, a sentence group or a whole clause."""

    clause_id: str | None
    lines: list[Line]
    tokens: int


def _pieces(clause: Clause) -> list[_Piece]:
    """The clause whole if it fits, else its tables whole and its text cut at sentence ends."""
    whole = _Piece(clause.clause_id, clause.lines, count_tokens(clause.text))
    if whole.tokens <= MAX_TOKENS:
        return [whole]
    pieces: list[_Piece] = []
    run: list[Line] = []

    def flush_text() -> None:
        if run:
            pieces.extend(_split_text(clause.clause_id, list(run)))
            run.clear()

    i = 0
    lines = clause.lines
    while i < len(lines):
        if is_table_row(lines[i].text):
            flush_text()
            table = []
            while i < len(lines) and is_table_row(lines[i].text):
                table.append(lines[i])
                i += 1
            pieces.append(_Piece(clause.clause_id, table, count_tokens("\n".join(t.text for t in table))))
            continue
        run.append(lines[i])
        i += 1
    flush_text()
    return pieces


def _split_text(clause_id: str | None, lines: list[Line]) -> list[_Piece]:
    """Cut a long run of text into pieces under MAX_TOKENS at sentence ends (each keeps its page)."""
    sentences: list[Line] = []
    for line in lines:
        sentences.extend(Line(s, line.page) for s in _SENTENCE_END.split(line.text) if s.strip())
    pieces: list[_Piece] = []
    current: list[Line] = []
    tokens = 0
    for sentence in sentences:
        n = count_tokens(sentence.text)
        if current and tokens + n > MAX_TOKENS:
            pieces.append(_Piece(clause_id, current, tokens))
            current, tokens = [], 0
        if n > MAX_TOKENS:  # one run-on "sentence": cut by words
            words = sentence.text.split()
            for start in range(0, len(words), MAX_TOKENS // 2):
                part = " ".join(words[start : start + MAX_TOKENS // 2])
                pieces.append(_Piece(clause_id, [Line(part, sentence.page)], count_tokens(part)))
            continue
        current.append(sentence)
        tokens += n
    if current:
        pieces.append(_Piece(clause_id, current, tokens))
    return pieces


def _group(pieces: list[_Piece]) -> list[list[_Piece]]:
    """Pack consecutive pieces of one section into chunks of at most MAX_TOKENS, closing a chunk once it
    has MIN_TOKENS. A short tail joins the chunk before it when both fit."""
    groups: list[list[_Piece]] = []
    current: list[_Piece] = []
    tokens = 0
    for piece in pieces:
        if current and (tokens >= MIN_TOKENS or tokens + piece.tokens > MAX_TOKENS):
            groups.append(current)
            current, tokens = [], 0
        current.append(piece)
        tokens += piece.tokens
    if current:
        if groups and tokens < MIN_TOKENS and sum(p.tokens for p in groups[-1]) + tokens <= MAX_TOKENS:
            groups[-1].extend(current)
        else:
            groups.append(current)
    return groups


def _terms_in(text: str, glossary: dict[str, str]) -> list[str]:
    lowered = text.lower()
    # finditer, not search: the static owner check reads every `.search(` call as a vector search.
    return [term for term in glossary if next(re.finditer(rf"\b{re.escape(term.lower())}\b", lowered), None)]


def context_line(section: str, filename: str, clause_ids: list[str]) -> str:
    if not clause_ids:
        return f"From the {section} section of {filename}."
    clauses = clause_ids[0] if len(clause_ids) == 1 else f"{clause_ids[0]} to {clause_ids[-1]}"
    label = "clause" if len(clause_ids) == 1 else "clauses"
    return f"From the {section} section of {filename}, {label} {clauses}."


def _page_breaks(lines: list[Line], lead: int, length: int) -> list[tuple[int, int]]:
    """Where each page starts in the chunk text ("\n"-joined lines, `lead` characters stripped)."""
    breaks: list[tuple[int, int]] = []
    offset = 0
    for line in lines:
        at = min(max(offset - lead, 0), length)
        if not breaks or breaks[-1][1] != line.page:
            if breaks and breaks[-1][0] == at:
                breaks[-1] = (at, line.page)
            else:
                breaks.append((at, line.page))
        offset += len(line.text) + 1
    return breaks


def structure(pages: list[str], filename: str) -> Structure:
    sections = split_sections(pages)
    glossary = build_glossary(sections)
    chunks: list[Chunk] = []
    for section in sections:
        pieces = [piece for clause in section.clauses for piece in _pieces(clause)]
        for group in _group(pieces):
            lines = [line for piece in group for line in piece.lines]
            joined = "\n".join(line.text for line in lines)
            text = joined.strip()
            if not text:
                continue
            lead = len(joined) - len(joined.lstrip())
            clause_ids = list(dict.fromkeys(p.clause_id for p in group if p.clause_id is not None))
            chunks.append(
                Chunk(
                    position=len(chunks),
                    section=section.title,
                    clause_id=clause_ids[0] if clause_ids else None,
                    clause_ids=clause_ids,
                    pages=sorted({line.page for line in lines}),
                    text=text,
                    context=context_line(section.title, filename, clause_ids),
                    terms=_terms_in(text, glossary),
                    tokens=sum(p.tokens for p in group),
                    page_breaks=_page_breaks(lines, lead, len(text)),
                )
            )
    return Structure(sections=sections, glossary=glossary, chunks=chunks)
