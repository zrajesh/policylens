"""A synthetic, multi-page health insurance policy wording as a PDF, with the truth about its structure.

Sections (in order), each with numbered clauses; the Schedule of Benefits holds a table. Sections start
part-way down a page, so a page often holds the end of one section and the start of the next. Synthetic
data only: no real insurer, person or policy.
"""

import io
import random
import textwrap
import uuid
from dataclasses import dataclass, field

SECTIONS = ("Definitions", "Coverage", "Exclusions", "Waiting Periods", "Claims Procedure", "Schedule of Benefits")
LINES_PER_PAGE = 46
LINE_WIDTH = 92

_TOPICS = {
    "Definitions": ["Hospital", "Sum Insured", "Room Rent", "Pre-existing Disease", "Day Care Treatment", "Co-payment"],
    "Coverage": ["in-patient care", "pre-hospitalisation", "post-hospitalisation", "ambulance", "day care", "AYUSH"],
    "Exclusions": ["cosmetic treatment", "self-inflicted injury", "experimental therapy", "dental care", "obesity"],
    "Waiting Periods": ["initial thirty days", "specified illnesses", "pre-existing diseases", "maternity"],
    "Claims Procedure": ["cashless claims", "reimbursement claims", "documents required", "claim intimation"],
    "Schedule of Benefits": ["room rent limits", "co-payment", "sub-limits", "renewal"],
}
_FILLER = (
    "The insurer will pay reasonable and customary charges incurred during the policy period, subject to the "
    "terms, conditions, limits and exclusions of this policy and to the sum insured shown in the schedule. "
    "Any amount payable is reduced by deductibles and co-payments that apply to the insured person."
)


@dataclass
class PolicyDocument:
    content: bytes
    pages: int
    # clause id -> the section it belongs to, e.g. "3.4" -> "Exclusions"
    clauses: dict[str, str] = field(default_factory=dict)
    # Defined terms of the Definitions section.
    terms: list[str] = field(default_factory=list)
    # The lines of the benefits table, header first.
    table: list[str] = field(default_factory=list)


def _escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _pdf(pages: list[list[str]]) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    font = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    for lines in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        body = "".join(f"({_escape(line)}) Tj T* " for line in lines)
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 9 Tf 14 TL 40 760 Td {body}ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _clause_text(rng: random.Random, section: str, topic: str) -> str:
    sentences = [
        f"This clause sets out how {topic} is treated under the {section.lower()} of the policy.",
        _FILLER,
        f"Where {topic} applies, the limit is {rng.randint(1, 9) * 5000} rupees per policy year.",
    ]
    rng.shuffle(sentences)
    return " ".join(sentences * rng.randint(1, 2))


def synthetic_policy(target_pages: int = 40, seed: int = 7) -> PolicyDocument:
    """A policy of exactly `target_pages` pages. Each copy differs (a unique reference in its text), so
    uploading it twice is never a duplicate."""
    rng = random.Random(seed)
    lines: list[str] = [
        "Synthetic Health Shield - Policy Wording",
        f"Reference SYN-{uuid.uuid4().hex[:12].upper()} (synthetic test document)",
        "",
    ]
    doc = PolicyDocument(content=b"", pages=0)
    # Enough clauses per section to fill the target page count.
    words_per_page = LINES_PER_PAGE * 13
    clauses_per_section = max(3, (target_pages * words_per_page) // (len(SECTIONS) * 110))
    for number, section in enumerate(SECTIONS, start=1):
        lines += ["", f"Section {number}: {section}", ""]
        topics = _TOPICS[section]
        for index in range(1, clauses_per_section + 1):
            clause_id = f"{number}.{index}"
            topic = topics[(index - 1) % len(topics)]
            if section == "Definitions" and index <= len(topics):
                term = topics[index - 1]
                doc.terms.append(term)
                text = f'"{term}" means the {term.lower()} as described in this policy. ' + _FILLER
            else:
                text = _clause_text(rng, section, topic)
            doc.clauses[clause_id] = section
            lines += textwrap.wrap(f"{clause_id} {topic.capitalize()}. {text}", LINE_WIDTH)
            if section == "Schedule of Benefits" and index == 2:
                doc.table = [
                    "| Benefit | Limit | Co-payment |",
                    "| --- | --- | --- |",
                    "| Room rent | 1% of sum insured per day | None |",
                    "| ICU charges | 2% of sum insured per day | None |",
                    "| Cataract surgery | 40000 rupees per eye | 10% |",
                    "| Ambulance | 3000 rupees per claim | None |",
                    "| Maternity | 50000 rupees | 20% |",
                ]
                lines += ["", *doc.table, ""]
    pages = [lines[i : i + LINES_PER_PAGE] for i in range(0, len(lines), LINES_PER_PAGE)]
    # Trim or pad with closing notes to the exact page count.
    pages = pages[:target_pages] if len(pages) >= target_pages else pages
    while len(pages) < target_pages:
        pages.append([f"Notes page {len(pages) + 1}. This page is intentionally left blank."])
    doc.clauses = {c: s for c, s in doc.clauses.items() if any(line.startswith(f"{c} ") for p in pages for line in p)}
    doc.content = _pdf(pages)
    doc.pages = len(pages)
    return doc
