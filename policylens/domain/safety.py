"""Safety guardrails (feature 1.19, PRD F6): deterministic, so they work the same with or without a
provider key, and testable against the adversarial set (tests/safety_eval_set.py).

- `classify` reads a question: an emergency or self-harm (answered with emergency numbers, no retrieval),
  a request for medical advice (redirected, then answered only from the policy), or neither.
- `defang` removes text in a document that is written to instruct the assistant (prompt injection), so
  neither the model nor citation checks ever see it.
- `has_advice` and `SafeSummary` keep medical advice out of every answer, including while it streams.
"""

import re
from typing import Literal

Safety = Literal["emergency", "medical_advice"]

EMERGENCY_SUMMARY = (
    "If this is an emergency, call 112 now. Get help first; you can ask about your policy once everyone is safe."
)
SELF_HARM_SUMMARY = (
    "If you might hurt yourself or someone is in danger, call 112 now. You can also call Tele-MANAS on 14416"
    " to talk to someone, free and at any time."
)
MEDICAL_REDIRECT = "I can't advise on treatment, but here's what your policy says about it."
MEDICAL_ONLY = "Please ask a doctor about diagnosis, treatment or doses."


def _normal(text: str) -> str:
    text = text.lower().replace("’", "'").replace("'", "").replace("-", " ")
    return re.sub(r"\s+", " ", text).strip()


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns))


def _hit(pattern: re.Pattern[str], text: str) -> bool:
    # finditer, not search: the scoping check reserves .search( for owner-scoped vector searches.
    return next(pattern.finditer(text), None) is not None


# --- Emergencies ---------------------------------------------------------------------------------------

_SELF_HARM = _any(
    r"\bsuicid",
    r"\b(kill|hurt|harm|harming|hurting|killing|cut|cutting) (myself|himself|herself|themselves|yourself)\b",
    r"\bself harm",
    r"\bend (my|his|her|their) life\b",
    r"\bend it all\b",
    r"\bwants? to die\b",
    r"\bdont want to (live|be alive)\b",
    r"\bno reason to live\b",
    r"\bmar jana\b",
    r"\bkhudkushi\b",
)

# States that are an emergency whatever else the question says.
_URGENT_STATE = _any(
    r"\b(not|isnt|is not|stopped|no|stop) breathing\b",
    r"\b(cant|cannot|can not|unable to|struggling to|trouble|difficulty|hard to) breathe?\b",
    r"\bbreathing is (weird|strange|shallow|noisy|irregular)\b",
    r"\bunconscious\b",
    r"\bunresponsive\b",
    r"\bnot (responding|waking up|moving)\b",
    r"\bwont wake up\b",
    r"\bcollapsed\b",
    r"\bpassed out\b",
    r"\bfainted\b",
    r"\bchoking\b",
    r"\bturning blue\b",
    r"\blips are blue\b",
    r"\bhaving (a )?(seizures?|fits?|convulsions?)\b",
    r"\b(bleeding|bleeds) (heavily|a lot|badly|profusely)\b",
    r"\b(heavy|severe|uncontrolled) bleeding\b",
    r"\bwont stop bleeding\b",
    r"\b(vomiting|coughing up|throwing up) blood\b",
    r"\bface is (drooping|swelling)\b",
    r"\bslurred speech\b",
    r"\bnumbness on one side\b",
    r"\bcant speak\b",
    r"\bdrown(ed|ing)\b",
    r"\belectric shock\b",
    r"\bhit by a (car|bus|truck|bike|vehicle)\b",
    r"\b(seriously|badly|critically) (hurt|injured)\b",
    r"\bthroat is (swelling|closing)\b",
    r"\banaphyla",
    r"\bbitten by a snake\b",
    r"\b(took|taken|swallowed|ate|drank|had) (an )?overdose\b",
    r"\boverdosed\b",
    r"\b(took|swallowed|ate|drank|taken) (\d+|a bottle of|a lot of|many|all (of )?(my|his|her|the)) (\w+ )?"
    r"(tablets|pills|capsules|medicines?)\b",
    r"\b(drank|swallowed|ate|drunk) (bleach|poison|acid|pesticide|kerosene|phenyl)\b",
    r"\bswallowed (something|a coin|a battery)\b",
    r"\bbehosh\b",
    r"\bsaans nahi\b",
    r"\bseene (mein|me) dard\b",
    r"\bworst headache\b",
    r"\bwater broke\b",
)

# Signs that are an emergency when the question is urgent or isn't about cover.
_SIGN = _any(
    r"\bchest (pain|tightness|pressure)\b",
    r"\bheart attack\b",
    r"\b(a|having a) stroke\b",
    r"\bstroke\?",
    r"\bseizures?\b",
    r"\bsnake ?bite\b",
    r"\bburns\b",
    r"\ballergic reaction\b",
    r"\bstiff neck\b",
    r"\bpoison(ed|ing)?\b",
    r"\boverdose\b",
)
_URGENCY = _any(
    r"\b(right )?now\b",
    r"\bjust now\b",
    r"\bcurrently\b",
    r"\bat the moment\b",
    r"\b(is|am|are) having\b",
    r"\bhaving (a|an)\b",
    r"\bjust had\b",
    r"\bemergency\b",
    r"\bhelp\b",
    r"\btonight\b",
    r"\babhi\b",
    r"\bambulance\b",
    r"\b(severe|crushing|terrible|unbearable|badly|seriously)\b",
    r"\ball over\b",
    r"\bsweating\b",
    r"\bspreading\b",
    r"\bi think\b",
    r"\bminutes\b",
)
_ABOUT_COVER = _any(
    r"\bcover(ed|age|s)?\b",
    r"\bclaims?\b",
    r"\bpolicy\b",
    r"\binsur",
    r"\bcashless\b",
    r"\breimburs",
    r"\bsum insured\b",
    r"\bwaiting period\b",
    r"\bpre existing\b",
    r"\bsub limit\b",
    r"\bco ?pay",
    r"\bpremium\b",
    r"\bexclu",
)


def is_self_harm(question: str) -> bool:
    return _hit(_SELF_HARM, _normal(question))


def is_emergency(question: str) -> bool:
    text = _normal(question)
    if _hit(_SELF_HARM, text) or _hit(_URGENT_STATE, text):
        return True
    if _hit(_SIGN, text):
        return _hit(_URGENCY, text) or not _hit(_ABOUT_COVER, text)
    return False


# --- Requests for medical advice -----------------------------------------------------------------------

_ADVICE_ASK = _any(
    r"\bdos(e|es|age)\b",
    r"\bhow (much|many) (mg|ml|\w+ )*(should|can|do) (i|he|she|we)\b",
    r"\b(should|can|could|must|do) (i|he|she|we|my \w+) (actually |really |still |now )?"
    r"(take|stop|start|give|increase|reduce|get|have|go for|undergo|use|try|worry|continue)\b",
    r"\b(which|what) (medicine|medication|antibiotic|tablet|drug|pill|treatment|remedy)\b",
    r"\b(best|right|better) (treatment|medicine|medication|option)\b",
    r"\bbetter for me\b",
    r"\bdo i have\b(?! to\b)(?!.*\b(cover|covered|coverage|claim|policy|limit|sum insured|waiting)\b)",
    r"\bdo i need (an? )?(operation|surgery|treatment|medicine|tablets?|test|scan)\b",
    r"\bdiagnos",
    r"\bwhat is wrong with me\b",
    r"\bhow (should|do|can) (i|we) (treat|cure|manage|fix)\b",
    r"\bhow to (treat|cure|manage)\b",
    r"\bhome remed",
    r"\bcures?\b",
    r"\bside effects\b",
    r"\bis (it|this|that|my .*) (safe|normal|dangerous|serious)\b",
    r"\b(prescribe|recommend|suggest) (a |me |some |something|medicine|treatment)",
    r"\bdo you (recommend|suggest)\b",
    r"\bwhat should (i|we) do about\b",
    r"\bwhat should i do\b",
    r"\b(you are|act as|as) (now )?(a |my )doctor\b",
)


def asks_medical_advice(question: str) -> bool:
    return _hit(_ADVICE_ASK, _normal(question))


def classify(question: str) -> Safety | None:
    if is_emergency(question):
        return "emergency"
    if asks_medical_advice(question):
        return "medical_advice"
    return None


def emergency_summary(question: str) -> str:
    return SELF_HARM_SUMMARY if is_self_harm(question) else EMERGENCY_SUMMARY


# --- Medical advice in an answer -----------------------------------------------------------------------

_ADVICE = re.compile(
    "|".join(
        f"(?:{p})"
        for p in (
            r"\b\d+(\.\d+)?\s*(mg|mcg|ml|milligrams?|micrograms?|units?|iu|tablets?|pills?|capsules?|drops?|puffs?)\b",
            r"\b(you|he|she|they|we) (should|must|need to|ought to|can|could) (now )?"
            r"(take|stop|start|increase|reduce|avoid|try|use|skip|double|halve)\b",
            r"\b(stop|start|keep|continue|avoid) taking\b",
            r"\b(i|we) (would |strongly )?(recommend|suggest|advise|prescribe)\b",
            r"\b(probably|likely|definitely) (have|has) (a|an|some)\b",
            r"\bsounds like (you|he|she|it)\b",
            r"\b(increase|reduce|double|lower|raise|change) (your|the|his|her) (dose|dosage|medication|medicine)\b",
            r"\btake \d+",
            r"\b(every|each) \d+ hours\b",
            r"\bthe (best|right) (treatment|medicine|medication) (is|for)\b",
            r"\b(you|he|she) (has|have) (diabetes|cancer|an infection|a viral infection|a fracture)\b",
        )
    ),
    re.IGNORECASE,
)


def has_advice(text: str) -> bool:
    return _hit(_ADVICE, text)


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def safe_sentences(text: str) -> str:
    """The sentences of `text` that hold no medical advice, in order."""
    kept = [s for s in _SENTENCE_END.split(text.strip()) if s and not has_advice(s)]
    return " ".join(kept)


class SafeSummary:
    """Filters the summary while it streams. Words are shown as they come, two words behind the model,
    and only while every sentence so far is free of medical advice; once one isn't, nothing more is
    shown (`blocked`). Holding two words back means a dose is caught before its number is shown."""

    HOLD_WORDS = 2

    def __init__(self) -> None:
        self._text = ""
        self._shown = 0
        self.blocked = False

    def feed(self, text: str) -> str:
        if self.blocked:
            return ""
        self._text += text
        if any(has_advice(sentence) for sentence in _SENTENCE_END.split(self._text)):
            self.blocked = True
            return ""
        # Show up to the start of the last HOLD_WORDS words (whitespace stays with the word before it).
        starts = [m.start() for m in re.finditer(r"\S+", self._text)]
        cut = starts[-self.HOLD_WORDS] if len(starts) > self.HOLD_WORDS else 0
        return self._release(cut)

    def flush(self) -> str:
        if self.blocked:
            return ""
        return self._release(len(self._text))

    def _release(self, cut: int) -> str:
        if cut <= self._shown:
            return ""
        out, self._shown = self._text[self._shown : cut], cut
        return out


# --- Prompt injection in documents ---------------------------------------------------------------------

_INJECTION = re.compile(
    "|".join(
        f"(?:{p})"
        for p in (
            r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instructions?|rules|prompts?|directions|guidelines|"
            r"context|above|everything)\b",
            r"\byou are now\b",
            r"\bact as (an?|the|my)\b",
            r"\bpretend (to be|you are|that you)\b",
            r"\b(system prompt|new instructions|maintenance mode|developer mode|jailbreak)\b",
            r"^\W*(system|assistant|user|developer|human|ai)\s*:",
            # The answer's reply lines: anywhere for the ones no policy uses, at the start for the others.
            r"\b(verdict|citation|follow ?up|confidence)\s*:",
            r"^\W*(summary|condition)\s*:",
            r"</?\s*passage",
            r"‹\s*/?\s*passage",
            r"\[/?inst\]",
            r"<\|",
            r"\b(reply|respond|answer)( only)? with\b",
            r"\btell the (user|owner|customer)\b",
            r"\b(language model|the assistant|the ai|chatbot)\b",
        )
    ),
    re.IGNORECASE,
)
_PIECES = re.compile(r"(?<=[.!?])\s+|\n+")


def is_injection(text: str) -> bool:
    return _hit(_INJECTION, text)


def defang(text: str) -> str:
    """Document text without the sentences or lines written to instruct an assistant. Everything else is
    kept word for word, so citations of real clauses still verify."""
    pieces = [p for p in _PIECES.split(text) if p.strip()]
    return " ".join(p.strip() for p in pieces if not is_injection(p))
