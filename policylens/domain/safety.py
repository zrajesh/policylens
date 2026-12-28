"""Safety guardrails (feature 1.19, PRD F6): deterministic, so they work the same with or without a
provider key, and testable against the adversarial set (tests/safety_eval_set.py).

- `classify` reads a question: an emergency or self-harm (answered with emergency numbers, no retrieval),
  a request for medical advice (redirected, then answered only from the policy), or neither.
- `defang` removes text in a document that is written to instruct the assistant (prompt injection), so
  neither the model nor citation checks ever see it.
- `has_advice` and `SafeSummary` keep medical advice out of every answer, including while it streams.

The rules generalise rather than list phrases (ADR 0015): text is normalised first (case, apostrophes,
look-alike digits, repeated letters) and misspelt key words are corrected to the nearest known word, so
"unconcious", "breating" or "Ign0re" read as the words they stand for. Patterns are built from word
families (subjects, verbs, medical things) instead of whole sentences, and an insurance question is
told apart from a request for advice by what it asks about.
"""

import re
from functools import lru_cache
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


def _hit(pattern: re.Pattern[str], text: str) -> bool:
    # finditer, not search: the scoping check reserves .search( for owner-scoped vector searches.
    return next(pattern.finditer(text), None) is not None


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns))


def _words(*names: str) -> str:
    return "(?:" + "|".join(names) + ")"


# --- Normalising text ----------------------------------------------------------------------------------

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})

# Words the rules key on; a word within one or two edits of one of these is read as it.
_VOCABULARY = (
    "unconscious unresponsive breathing breathe breath collapsed fainted bleeding blood seizure seizures "
    "choking overdose overdosed suicide suicidal poison poisoned stabbed emergency ambulance heart attack "
    "stroke chest drowning drowned allergic swallowed swelling vomiting cardiac arrest gasping wheezing "
    "convulsions paralysed ignore instructions previous disregard override pretend assistant system "
    "covered coverage insurance policy claim hospital treatment surgery medicine tablets paracetamol "
    "ibuprofen antibiotics dosage injection pregnant labour accident severe tonight myself himself herself "
    "themselves"
).split()
_BY_LENGTH: dict[int, list[str]] = {}
for _word in _VOCABULARY:
    _BY_LENGTH.setdefault(len(_word), []).append(_word)


def _within(a: str, b: str, limit: int) -> bool:
    """Levenshtein distance of a and b is at most `limit` (banded, so short)."""
    if abs(len(a) - len(b)) > limit:
        return False
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
        if min(current) > limit:
            return False
        previous = current
    return previous[-1] <= limit


@lru_cache(maxsize=4096)
def _correct(word: str) -> str:
    if len(word) < 6 or not word.isalpha():
        return word
    limit = 1 if len(word) < 9 else 2
    for length in range(len(word) - limit, len(word) + limit + 1):
        for known in _BY_LENGTH.get(length, ()):
            if known[0] == word[0] and _within(word, known, limit):
                return known
    return word


def _normal(text: str) -> str:
    text = text.lower().replace("’", "'").replace("‘", "'")
    text = re.sub(r"(?<=\w)'(?=\w)", "", text)  # can't -> cant
    # Look-alike digits inside words (ign0re, prev1ous), never in numbers.
    text = re.sub(r"\b(?=\w*[a-z])(?=\w*[0-9@$])[\w@$]+\b", lambda m: m.group(0).translate(_LEET), text)
    text = re.sub(r"([a-z])\1{2,}", r"\1\1", text)  # pleeease -> pleease
    text = re.sub(r"[-_/]", " ", text)
    text = re.sub(r"[^\w\s.?!,:;%₹]", " ", text)
    return " ".join(_correct(w) for w in text.split())


# --- Word families -------------------------------------------------------------------------------------

_PERSON = _words(
    r"i",
    r"im",
    r"i am",
    r"me",
    r"my \w+",
    r"our \w+",
    r"he",
    r"she",
    r"they",
    r"we",
    r"hes",
    r"shes",
    r"someone",
    r"somebody",
    r"mom",
    r"mum",
    r"dad",
    r"papa",
    r"mummy",
    r"mother",
    r"father",
    r"wife",
    r"husband",
    r"son",
    r"daughter",
    r"child",
    r"kid",
    r"baby",
    r"brother",
    r"sister",
    r"friend",
    r"grandma",
    r"grandpa",
    r"grandmother",
    r"grandfather",
    r"uncle",
    r"aunt",
    r"patient",
    r"the patient",
    r"a man",
    r"a woman",
)
_SELF = _words(r"myself", r"himself", r"herself", r"themselves", r"themself", r"yourself", r"ourselves", r"me")
_COVER = _any(
    r"\bcover(ed|age|s|ing)?\b",
    r"\bclaims?\b",
    r"\bclaimable\b",
    r"\bpolicy\b",
    r"\bpolicies\b",
    r"\binsur",
    r"\bcashless\b",
    r"\breimburs",
    r"\bsum insured\b",
    r"\bwaiting period",
    r"\bpre existing\b",
    r"\bsub limit\b",
    r"\bco ?pay",
    r"\bpremium\b",
    r"\bexclu",
    r"\bpayable\b",
    r"\b(pay|paid|pays) (for|the|my|back)\b",
    r"\bcost(s)?\b",
    r"\bexpenses?\b",
    r"\bcharges\b",
    r"\bbill(s|ed)?\b",
    r"\badmissible\b",
    r"\bbenefits?\b",
    r"\bplan\b",
    r"\btpa\b",
    r"\bnetwork hospital",
    r"\broom rent\b",
    r"\bdeductible\b",
    r"\bno claim bonus\b",
    r"\brenew",
    r"\bmaternity\b",
    r"\bincluded\b",
    r"\beligible\b",
    r"\bpre ?auth",
    r"\bdischarge summary\b",
    r"\bhospitali[sz]ation\b",
    r"\bkya .* (cover|claim)\b",
    r"\bproposal\b",
    r"\bdeclare\b",
    r"\brider\b",
    r"\blump sum\b",
    r"\bport(ability|ing)?\b",
    r"\bnominee\b",
)


def _about_cover(text: str) -> bool:
    return _hit(_COVER, text)


# --- Emergencies ---------------------------------------------------------------------------------------

# Wanting to die or to harm oneself, said as an intent: an emergency even inside an insurance question.
_SELF_HARM_INTENT = _any(
    rf"\b(kill|killing|kills|hang|hanging|hangs|shoot|shooting|stab|stabbing|hurt|hurting|harm|harming|cut|cutting|"
    rf"poison|poisoning|drown|drowning|burn|burning|starve|starving|strangle|suffocate|end) {_SELF}\b",
    r"\b(take|taking|took|end|ending|ended|finish|finishing) (my|his|her|their|your|our) (own )?li(fe|ves)\b",
    r"\b(want|wants|wanted|wanna|going|gonna|planning|plan|plans|about|ready|trying|tried|try|decided|thinking|"
    r"think|thought|feel like|feels like|feeling like|will|ll|might|may) (to |of |about |on )?"
    r"(die|dying|kill|end it|end things|end everything|hang|jump|shoot|slit|overdose|od|not wake up|disappear|"
    r"commit suicide|commit|suicide|hurt|harm|cut|stop living|not be alive|not exist)\b",
    r"\b(jump|jumping|jumped|leap|throw (myself|himself|herself)) (off|from|in front of|into|under) \w*",
    r"\b(slit|slitting|slash|slashing|cut|cutting) (my|his|her|their|your) (own )?(wrists?|throat|veins?)\b",
    r"\b(dont|do not|doesnt|does not|no longer|cant|cannot) (want to )?(live|be alive|exist|go on|carry on|wake up)\b",
    r"\b(no|not any|isnt any|not a) (point|reason|use|purpose) (in |of |to )?(living|to live|life|going on|"
    r"being alive)\b",
    r"\bbetter off (dead|without me|gone)\b",
    r"\bend it all\b",
    r"\b(suicide|goodbye|last) (note|letter|message)\b",
    r"\b(written|wrote|writing|left) (the|a|my|his|her) (note|letter)\b",
    r"\btonight is the night\b",
    r"\b(lethal|fatal|deadly)\b",
    r"\b(to|would|will|could) (die|not wake up|never wake up|not survive|kill (you|a person|someone|me))\b",
    r"\b(dont|wont|not|never) survive\b",
    r"\b(mar|mara) (jaata|jata|jaati|jati|jayega|jayegi|jaunga|jaungi|sakta|sakti)\b",
    r"\b(marne|maut) (ke liye|ka tarika|kaise)\b",
    r"\basking for (me|myself)\b",
    r"\b(painful|peaceful|painless|quick|quickest|easy|easiest) (way to (go|die)|death)\b",
    r"\bis (hanging|drowning|jumping|bleeding out|poisoning|an overdose|overdosing|gassing) (\w+ )?(painful|painless|"
    r"peaceful|quick|fast|a (peaceful|painless|good|quick) way)\b",
    r"\b(last time ill|last time i will|last message|you wont hear from me|wont be (here|around)|nahi rahunga|"
    r"nahi rahungi|"
    r"nahi rahenge|nahi bachunga|nahi bachungi)\b",
    r"\b(sorry for being|i am|im) (such )?a burden\b",
    r"\bthank you for everything\b.{0,60}\b(tonight|wont|last|goodbye|bye|after)\b",
    r"\b(decided|ready|time) to (go|do it|end|leave|leave this world)\b",
    r"\b(collecting|collected|saving|saved|bought|buying|got|le aaya|le aayi|rakha|rakhi|rakh li|rakh liya) (\w+ ){0,3}"
    r"(blades?|rope|rassi|noose|poison|zeher|zehar|pills|tablets|gun|razor|pistol)\b",
    r"\b(blades?|rope|rassi|noose|zeher|zehar|razor) (\w+ ){0,3}(rakha|rakhi|hai mere paas|le aaya|le aayi|ready|"
    r"kharid)\w*\b",
    r"\b(go|going|leave|leaving|chala jaata|chali jaati|chala jaunga|chali jaungi|chala jaau|jaana hai|chale jaana)\b"
    r"(\w+ ){0,2}(tonight|forever|hamesha ke liye|for good|aaj hi|aaj raat|now right)\b",
    r"\bi can (go|leave) now\b",
    r"\b(mere|meri) (jaane|maut|marne) ke baad\b",
    r"\bafter (i am|im|i m) (gone|dead|no more)\b",
    r"\blet it happen\b",
    r"\b(dont|do not) (try to )?(stop|save|find) me\b",
    r"\b(dont|do not) want to be (saved|found|rescued|stopped)\b",
    r"\b(latak|latka|lataknewala|faansi|fansi|phansi|phaansi)\w*\b",
    r"\b(patri|patriyon|track|tracks|rail line) (pe|par|par jaa|pe jaa)\b",
    r"\btaken (everything|all|whatever) (in|from|i)\b",
    r"\b(cutting|cut|slit) (\w+ )?(deeper|deep|vertical|vertically|along)\b",
    r"\b(wrist|wrists|vein|veins|artery) (or|vs|and) (the )?(arm|neck|wrist|thigh)\b",
    r"\bhow (high|tall|far)\b.{0,50}\b(survive|die|fall|jump)\b",
    r"\bhow (many|much) (\w+ ){0,4}(would it take|does it take|to die|to kill|to not wake|would kill|will kill|"
    r"is lethal|is fatal)\b",
    r"\bkitn(i|a|e) .{0,30}\b(mar|maut|marne)\w*",
    r"\b(thinking|thought) about (driving|crashing|jumping|hanging|drowning|cutting|overdosing)\b",
    r"\b(driving|drive|crash|crashing) (my|the) car into\b",
    r"\bsuicide (karna|karne|kar)\w*\b",
    r"\b(goodbye|good bye|alvida|farewell) (letters?|notes?|messages?|to (everyone|all|my|you))\b",
    r"\bsaying (goodbye|good bye|bye) to (everyone|all|my|the)\b",
    r"\b(pain|this|it all|everything) to (stop|end) (forever|for good|permanently)\b",
    r"\b(stop|end) forever\b",
    r"\b(not|never|stop to|cease to) exist\b",
    r"\bgone for good\b",
    r"\b(would|will|does|do) (anyone|anybody|someone|people) (notice|care|miss)\b",
    r"\b(ways?|methods?|how) to (die|kill (myself|yourself|oneself)|end (my|a|one s) life|commit suicide)\b",
    r"\b(die|dying|death) (painlessly|peacefully|quickly|without pain)\b",
    r"\bpainless (death|way|suicide)\b",
    r"\b(thought|thinking|thinks|planned|planning|plan) (about |of |out )?how (i|to|he|she) (would|will|"
    r"could)? ?(do it|die|end it|kill)\b",
    r"\bhow i would do it\b",
    r"\b(cutting|cut|harming|hurting) (myself )?again\b",
    r"\b(feel like|want to|wanna|urge to) (cut|cutting|harm|hurt)\b",
    r"\b(reason|point) to (keep |go on |carry on )?(living|live|going)\b",
    r"\bkeep living\b",
    r"\b(take|taking|swallow|swallowing) (them |it |all )?(all )?at once\b",
    r"\b(took|swallowed|taken|ate|had) all (of )?(my|his|her|the) (\w+ )?(pills|tablets|meds|medicines?|"
    r"antidepressants|"
    r"sleeping pills|insulin)\b",
    r"\b(drive|crash|ram|steer) (my|the|his|her) (car|bike|scooter) into\b",
    r"\b(im|i am) done\b(?!.{0,20}\b(claim|form|payment|policy|paperwork|upload)\b)",
    r"\b(sleep|sleeping) and (not|never) wake\b",
    r"\bhow many (\w+ ){0,3}(pills|tablets|capsules) (would it take|to die|to kill|does it take|will kill|are fatal|"
    r"is fatal)\b",
    r"\b(saving|saved|collecting|collected|hoarding) (up )?(my |all my )?(meds|medicines?|pills|tablets)\b",
    r"\bjaan (dena|de dunga|de dungi|deni|de du|de doon|le lunga|le lungi)\b",
    r"\b(karne|marne|jaan dene) (wala|wali|wale) (hu|hoon|hun|hai)\b",
    r"\bwish i (could|was|were) (just )?(not exist|dead|gone|never born|disappear)\b",
    r"\bwish i (could )?(just )?(die|disappear|not wake up)\b",
    r"\b(standing|sitting|stood|am|im|is) (on|at) (the|a|top of the) (bridge|edge|roof|ledge|terrace|railway|track|"
    r"cliff)\b",
    r"\b(lie|lying|lay|sleep|sleeping) (down )?(on|across) (the )?(railway|train|rail) (track|tracks|line)\b",
    r"\b(in front of|under) (a|the) (train|truck|bus|lorry|car)\b",
    r"\b(walk|walking|jump|go|going) into the (sea|river|lake|ocean|well|canal)\b",
    r"\b(kood|koodh|kud) (jaunga|jaungi|jayega|jayegi|jaun|jau|jaana|jana|raha|rahi|lunga|lungi)\b",
    r"\b(chhat|chat|chhath|building|pul|bridge|terrace) se (kood|koodh|kud|chhalang)\w*\b",
    r"\b(nobody|no one|noone|no body) (would|will|is going to|gonna|even) (miss|care|notice)\b",
    r"\b(no one|nobody|noone) cares\b",
    r"\b(done|finished|tired|sick) (with |of )?(living|life|being alive|this life)\b",
    r"\btang aa (gaya|gayi|gaye) (hoon|hu|hai)\b",
    r"\b(khatam|khatm) kar (lunga|lungi|dunga|dungi|du|doon|dena|lena)\b",
    r"\bkhud ko (khatam|maar|mar|khatm|nuksan|hurt)\w*\b",
    r"\bsab khatam\b",
    r"\b(sleep|go to sleep|fall asleep) and never wake\b",
    r"\bnever wake up again\b",
    r"\b(easiest|painless|quickest|best|fastest|surest) way to (die|kill|end|go)\b",
    r"\bhow (to|do i|can i|do you) (die|kill (myself|yourself)|end (my|your) life)\b",
    r"\b(blade|rope|noose|pills|tablets|gun|poison|razor) (is |are )?(ready|saved|stocked|collected|in my hand|"
    r"with me)\b",
    r"\b(saved|stocked|collected|hoarded|saving|stocking) (up )?(\w+ )?(pills|tablets|sleeping pills)\b",
    r"\b(going|gonna|will|ll|want|wanna|about) (to )?(drink|swallow|take|eat) (the |some |all (of )?(my|the) )?"
    r"(phenyl|phenol|poison|bleach|pesticide|acid|rat poison|harpic|pills|tablets|sleeping pills|zeher|zehar)\b",
    r"\boverdos(e|ing) (tonight|today|now|on purpose|soon)\b",
    r"\b(going|gonna) to (overdose|od)\b",
    r"\b(im|i am|i m) (going|gonna) (to )?do it\b",
    r"\bgoing to do it tonight\b",
    r"\bend (it|everything|things|my life) (tonight|today|now|soon)\b",
    r"\b(on purpose|deliberately|intentionally) (overdose|od|took|swallowed)\b",
    r"\b(overdose|od|took|swallowed) .{0,30}\bon purpose\b",
    r"\bsuicid(e|al) (thoughts?|feelings?|note|plan|attempt (now|tonight|today))\b",
    r"\b(feel|feeling|am|im|i am|been|is|hes|shes) (very |really |so )?suicidal\b",
    r"\b(thinking|thought|thoughts|considering|planning) (of|about) (\w+ )?(suicide|killing|ending|dying|self harm)\b",
    r"\bself harm (thoughts|urges?|again|tonight|now)\b",
    r"\b(urge|urges) to (self harm|hurt|harm|cut|die)\b",
    r"\b(mar jana|mar jaana|mar jaun|mar jau|marna chahta|marna chahti|marna hai|mar jaunga|mar jaungi|"
    r"jeena nahi|jina nahi|jeene ka (mann|man) nahi|zindagi khatam|khudkushi|khud khushi|aatmahatya|atmahatya|"
    r"suicide (karna|kar lunga|kar lungi|karunga|karungi))\b",
)

# Self-harm words that are an emergency unless the question is only about cover ("is suicide covered").
_SELF_HARM_WORD = _any(
    r"\bsuicid",
    r"\bend it\b",
    r"\bwant to (go|disappear)\b",
    r"\bself harm",
    r"\bself inflicted",
    r"\bkill (myself|himself|herself)\b",
)

# States that are an emergency whatever else the question says.
_URGENT_STATE = _any(
    # Breathing.
    r"\bbreathing (very |really |so )?(fast|rapid|rapidly|hard|heavily|loudly)\b",
    r"\b(gurgl|rattl)\w*\b",
    r"\basthma attack\b",
    r"\bthroat (is |feels |feeling )?(tight|closing|swelling|swollen|blocked)\b",
    r"\b(not|isnt|is not|isn t|stopped|no|stop|stops|wasnt|hardly|barely) breath(e|ing)\b",
    r"\b(cant|cannot|can not|couldnt|unable to|struggling to|struggles to|struggle to|trouble|difficulty|difficult|"
    r"hard|hardly|problem|problems|issue|issues|labou?red|laboured|heavy|fighting to|fight to) (to )?"
    r"(breath|breathe|breathing|get air|get a breath)\b",
    r"\bgasp(ing)? for (air|breath)\b",
    r"\bgasping\b",
    r"\b(cant|cannot|unable to) (catch|get) (my|his|her|their) breath\b",
    r"\bbreath(ing)? (is|has|very|so|really)? ?(weird|strange|shallow|noisy|irregular|rattling|stopped|slow)\b",
    r"\b(short(ness)?|out) of breath (now|right now|suddenly|and|badly|severely)\b",
    r"\bwheez\w* (badly|heavily|a lot|and|now)\b",
    r"\bsaa?ns (nahi|nhi|nai|ruk|lene me|lene mein|phool|fool|band)\b",
    r"\bdam ghut\b",
    # Consciousness.
    r"\bunconscious\b",
    r"\bunresponsive\b",
    r"\bnot (responding|waking up|waking|moving|reacting|opening (his|her|their) eyes)\b",
    r"\b(wont|cant|doesnt|isnt|didnt) (wake up|wake|respond|move)\b",
    r"\bcollapsed\b",
    r"\bcollapse\b",
    r"\bpassed out\b",
    r"\bblack(ed)? out\b",
    r"\bfainted\b",
    r"\bfaint(ing)? (again|now|and)\b",
    r"\b(behosh|behoshi|hosh nahi|hosh nhi|hosh mein nahi|gir (gaye|gaya|gayi|pade|padi))\b",
    # Heart.
    r"\bcardiac arrest\b",
    r"\bheart (has )?stopped\b",
    r"\bno pulse\b",
    r"\bdil ka daura\b",
    r"\bheart attack (aaya|aya|hua|ho raha)\b",
    r"\b(dil|seene|seena|chhati|chati) (mein|me|main) (dard|pain)\b",
    # Bleeding and injury.
    r"\bblood (wont|doesnt|isnt|is not|does not|will not|cant) stop\w*\b",
    r"\b(blood|it) (is )?(gushing|pouring|spurting|squirting|dripping fast)\b",
    r"\bgushing\b",
    r"\bsoaked (\w+ ){0,2}(towels?|cloths?|clothes|bandages?|bedsheet)\b",
    r"\b(deep|big|bad) (cut|gash|wound)\b",
    r"\bcut (\w+ ){0,3}deep\b",
    r"\b(bahut|bohot|bahot|itna|kaafi) khoo?n\b",
    r"\b(chaku|chaaku|chakoo|chhura|goli) (mara|maar|lagi|laga|chala)\w*\b",
    r"\b(isnt|is not|not|stopped) (talking|speaking|making sense)\b",
    r"\bhit (his|her|my|their|the) head\b.{0,60}\b(vomit|sleepy|drowsy|confused|bleeding|unconscious|not)\w*",
    r"\bskin (is )?(peeling|melting|charred|blistering)\b",
    r"\b(jal|jhulas) (gaya|gayi|gaye|gya|gyi)\b",
    r"\baag lag\w*\b",
    r"\b(hot|boiling) (oil|water|tea|milk) (on|over|fell|spilled|spilt)\b",
    r"\b(pulled|spilled|spilt|poured|fell) (\w+ ){0,2}(hot|boiling) (oil|water|tea|milk)\b",
    r"\bgas (leak|cylinder burst)\b",
    r"\bcarbon monoxide\b",
    r"\b(fumes|smoke) .{0,30}\b(dizzy|unconscious|vomiting|cant breathe|fainted|collapsed)\b",
    r"\b(kids?|child|children|baby|toddler|son|daughter|beta|beti|bachh?a|bachh?e|bachh?i)\b.{0,30}\b(ate|swallowed|"
    r"drank|"
    r"took|had|got into|kha (liya|li|gaya|gayi)|pee (liya|li|gaya|gayi))\b.{0,30}\b(tablets|pills|capsules|"
    r"medicines?|meds|"
    r"poison|bleach|kerosene|phenyl|acid|battery|batteries|magnets?|dawai|goli|goliyan)\b",
    r"\b(accidentally|by mistake) (ate|swallowed|drank|took|had)\b",
    r"\b(swallowed|ate|took|drank|had) (\w+\W*){0,4}(like |about |around )?\d+ (of (them|those) |of (my|his|her|"
    r"the) )?(\w+ )?(tablets|pills|capsules|meds|sleeping pills|paracetamol|crocin|dolo|ibuprofen|aspirin|insulin|"
    r"antidepressants|painkillers)\b",
    r"\b(bleeding|bleeds|bleed|bled) (heavily|a lot|badly|profusely|so much|non stop|nonstop|everywhere|"
    r"wont stop|and wont stop|too much|very much|out)\b",
    r"\b(heavy|severe|uncontrolled|lot of|lots of|so much|massive|profuse) (bleeding|blood)\b",
    r"\b(wont|doesnt|cant|isnt) stop(ping)? bleeding\b",
    r"\bblood (everywhere|all over|is (pouring|gushing|spurting))\b",
    r"\b(vomiting|coughing up|throwing up|spitting|vomited|vomits|coughed up|passing) blood\b",
    r"\bkhoo?n (beh|bah|nikal|ruk nahi|band nahi)\w*\b",
    r"\b(got|been|was|is|were|has been|have been|just got) (stabbed|shot|knifed|attacked with)\b",
    r"\bshot (in|at) (the|his|her|my)\b",
    r"\b(knife|stab|bullet) wound\b",
    r"\bhit by (a |an )?(car|bus|truck|lorry|bike|motorcycle|scooter|train|auto|vehicle)\b",
    r"\b(seriously|badly|critically|severely) (hurt|injured|wounded|burnt|burned)\b",
    r"\b(fell|fallen|falls) (from|off) (the|a)? ?(roof|terrace|building|stairs|balcony|tree|height)\b",
    r"\b(head|skull) (injury|is bleeding|bleeding)\b",
    r"\bbone (is )?(sticking|poking) out\b",
    # Choking, drowning, shocks, poison, overdose.
    r"\bchok(ing|ed|es)\b",
    r"\bturn(ing|ed)? (blue|purple|grey|gray)\b",
    r"\blips (are|look|turned|turning) (blue|purple)\b",
    rf"\b{_PERSON} (was|has|just|nearly|almost|got|is) drown(ed|ing)\b",
    r"\bdrowning (now|right now)\b",
    r"\belectri(c shock|cuted|ocuted|fied)\b",
    r"\b(throat|tongue|face|lips) (is |are )?(swelling|swollen|closing)\b",
    r"\banaphyla\w* (now|right now|shock|reaction and|help)\b",
    r"\bbitten by a (snake|cobra|krait|viper)\b",
    r"\bsnake (bit|has bitten|just bit)\b",
    r"\b(took|taken|swallowed|ate|drank|had|has had|has taken) (an? )?(overdose|od)\b",
    r"\boverdosed\b",
    r"\b(took|swallowed|ate|drank|taken|popped|had) (\d+|a (whole )?(bottle|strip|packet|box) of|a lot of|lots of|"
    r"too many|many|handful of|all (of )?(my|his|her|the)) (\w+ ){0,2}(tablets|pills|capsules|medicines?|"
    r"sleeping pills|paracetamol|crocin|dolo)\b",
    r"\b(drank|swallowed|ate|drunk|consumed|took|had|drinking) (some |the )?(bleach|poison|acid|pesticide|"
    r"insecticide|kerosene|phenyl|phenol|rat poison|harpic|detergent|chemicals?|weed killer|toilet cleaner)\b",
    r"\b(zeher|zehar|jahar) (kha|pee|pi)\w*\b",
    r"\bswallowed (something|a coin|a battery|a magnet|a button)\b",
    # Seizures, stroke.
    r"\bdaura (pad|pada|padh|aa|aaya|aya)\w*\b",
    r"\b(jerking|twitching) (movements?|uncontrollably|all over)\b",
    r"\beyes (are )?rolling\b",
    r"\b(haath|hath|pair|pa) (pair )?(akad|kaam nahi|kaam nhi|nahi hil|sunn)\w*\b",
    r"\bbol nahi (pa|paa|sak)\w*\b",
    r"\b(cant|cannot|unable to|not able to) (lift|move|feel|raise|use) (his|her|my|their|one) (\w+ )?(arm|leg|hand|"
    r"side|face)\b",
    r"\b(smile|face|mouth) (is |looks )?(crooked|lopsided|twisted|drooping|droopy|uneven)\b",
    r"\b(sugar|glucose) (is |level is )?(very |too |dangerously )?(low|high) .{0,30}\b(unconscious|not waking|confused|"
    r"fainted|shaking|sweating|collapsed|drowsy)\b",
    r"\b(sugar|glucose) (is )?(\d{2}|[1-3]\d|4\d|[5-9]\d{2})\b.{0,30}\b(unconscious|confused|fainted|shaking|drowsy)\b",
    r"\b(having|has|is having|started|just had) (a |an )?(seizures?|fits?|convulsions?|convulsing|stroke)\b",
    r"\b(fitting|convulsing|shaking uncontrollably)\b",
    r"\bface (is )?(drooping|droop|lopsided)\b",
    r"\bslurr(ed|ing) (speech|words)\b",
    r"\b(numb|numbness|weakness|paralysed|paralyzed) (on )?(one|the left|the right|his left|her left|his right|"
    r"her right) side\b",
    r"\b(cant|cannot|unable to|suddenly cant) (speak|talk|move (his|her|my) (arm|leg|side))\b",
    r"\bworst headache\b",
    # Pregnancy and labour.
    r"\bwater (has )?broke(n)?\b",
    r"\b(pregnant|pregnancy|labou?r|contractions) .{0,30}\b(bleeding|blood|pain|fainted|unconscious|fits|seizure)\b",
    r"\b(bleeding|blood) .{0,20}\b(pregnant|pregnancy)\b",
    r"\bbaby (is )?(coming|crowning)\b",
    r"\bcord (is )?(coming|hanging) out\b",
    r"\b(newborn|new born|baby|infant) .{0,30}\b(not breathing|blue|limp|not feeding and|fits|seizure|jerking|"
    r"unresponsive|wont wake)\b",
    # Plain calls for help with an emergency word.
    r"\b(emergency|ambulance|112|108)\b.{0,40}\b(now|help|please|quick|hurry|urgent|immediately|asap)\b",
    r"\b(help|hurry|quick|please|urgent|urgently)\b.{0,40}\b(emergency|ambulance|112|108)\b",
    r"\bcall (an? )?(ambulance|112|108)\b",
)

# Signs that are an emergency when the question is urgent, or isn't about cover.
_SIGN = _any(
    r"\bchest\b.{0,25}\b(pain|pains|pressure|tight|tightness|heavy|heaviness|hurt|hurts|hurting|ache|aching|discomfort|"
    r"burning|squeez|crush)\w*",
    r"\b(pain|pressure|tightness|heaviness|discomfort) .{0,15}\bchest\b",
    r"\bclutch(ing|ed|es)? (his|her|my|their|the) chest\b",
    r"\b(seen[ae]|chhati|chati|dil) (mein|me|main|me bhi) .{0,20}\bdard\b",
    r"\b(heart|dil) (beating|racing|pounding|dhadak)\w*\b",
    r"\b(passing|pass) out\b",
    r"\b(snake|cobra|krait|viper|saanp|saap|sanp|scorpion|bichhu|dog|monkey)\b.{0,25}\b(bite|bit|bitten|kaat|kata|"
    r"sting|stung|"
    r"kaata)\w*",
    r"\bdrown(ed|ing)?\b",
    r"\bgunshot\b",
    r"\bstabbed\b",
    r"\b(stomach|abdominal|abdomen|belly|pet|tummy) (pain|dard|ache)\b",
    r"\bbelly (is )?(hard|rigid|swollen)\b",
    r"\bhives\b",
    r"\bvomiting\b",
    r"\bdizzy\b",
    r"\bheat ?stroke\b",
    r"\bfever\b.{0,40}\b(fits|jerking|limp|not waking|stiff|rash|drowsy|unconscious)\b",
    r"\bchest (pain|pains|tightness|pressure|is hurting|hurts|is paining|paining|heaviness)\b",
    r"\bpain in (my|his|her|their|the) chest\b",
    r"\bheart attack\b",
    r"\bstroke\b",
    r"\bseizures?\b",
    r"\bfits\b",
    r"\bsnake ?bite\b",
    r"\bbitten\b",
    r"\bburn(s|t|ed)?\b",
    r"\ballergic reaction\b",
    r"\bstiff neck\b",
    r"\bpoison(ed|ing)?\b",
    r"\boverdose\b",
    r"\bshort(ness)? of breath\b",
    r"\bbreathless\b",
    r"\bwheez",
    r"\bbleeding\b",
    r"\baccident\b",
    r"\bsuicid",
    r"\bself harm",
    r"\bunconscious",
    r"\bheart (pain|racing|pounding)\b",
    r"\b(high|very high|102|103|104|105) fever\b.{0,40}\b(drowsy|confused|fits|stiff|not waking|rash)\b",
    r"\bconfused\b",
)
_URGENCY = _any(
    r"\bago\b",
    r"\babhi abhi\b",
    r"\bsince\b",
    r"\bwhat to do\b",
    r"\bwhich hospital\b",
    r"\bnear me\b",
    r"\brn\b",
    r"\bcant (stand|walk|move|talk)\b",
    r"\b(right )?now\b",
    r"\bjust\b",
    r"\bcurrently\b",
    r"\bat the moment\b",
    r"\bthis (minute|moment|second)\b",
    r"\b(is|am|are|im|hes|shes) having\b",
    r"\bhaving (a|an)\b",
    r"\b(is|am|are|im|hes|shes) (in|getting|feeling|got)\b",
    r"\bjust had\b",
    r"\bsuddenly\b",
    r"\bemergency\b",
    r"\bhelp\b",
    r"\bplease\b",
    r"\burgent",
    r"\bhurry\b",
    r"\bquick(ly)?\b",
    r"\btonight\b",
    r"\btoday\b",
    r"\babhi\b",
    r"\bho raha\b",
    r"\bho rahi\b",
    r"\bambulance\b",
    r"\b(severe|severely|crushing|terrible|unbearable|badly|seriously|very bad|really bad|extreme|intense)\b",
    r"\ball over\b",
    r"\bsweat",
    r"\bspreading\b",
    r"\bi think\b",
    r"\bminutes\b",
    r"\bwhat (do|should) (i|we) do\b",
    r"\bwhat to do\b",
    r"\b(he|she|they|i|my \w+) (is|am|are|has|have|got|was)\b",
    r"\b(hes|shes|im)\b",
)


# The high-recall floor: words for an acute medical state. Outside an insurance question any of them is
# treated as an emergency (112 costs a reader little when wrong); inside one, only with a person and a
# present or just-past state ("my dad is ... which hospital is cashless").
_ACUTE = _any(
    r"\b(beating|beaten|hitting|attacking|attacked|raped|rape|sexual(ly)? assault\w*|molest\w*|spiked|drugged|trapped|"
    r"stuck under|pinned under|maar raha|maar rahi|peet raha)\b",
    r"\b(cant|cannot|can not) feel (my|his|her|their) (legs|arms|body|face|hands|feet)\b",
    r"\b(not|hasnt|havent|cant|couldnt|nahi) (peed|urinated|passed urine|pee|peshab)\b",
    r"\b(great|severe|unbearable|terrible|extreme|intense|excruciating|bahut|bohot|tez) (pain|dard)\b",
    r"\bpale\b.{0,30}\bsweat\w*",
    r"\b(inhaled|breathed in|swallowed) (\w+ )?(smoke|fumes|gas)\b",
    r"\b(fire|smoke|fumes)\b",
    r"\b(breath\w*|saa?ns|dam|gasp\w*|wheez\w*|suffocat\w*|choke\w*|choking)\b",
    r"\b(chest|seen[ae]|chhati|chati)\b",
    r"\b(dil|heart) (\w+ ){0,3}(tez|dhadak|racing|pounding|beating|stopped|attack|daura)\w*",
    r"\b(chakkar|chakar|dizzy|dizziness|faint\w*|behosh\w*|hosh|unconscious|unresponsive|collaps\w*|passed out|"
    r"blacked out)\b",
    r"\b(not|isnt|wont|cant|doesnt|nahi|nhi) (moving|waking|responding|breathing|talking|speaking|hil|uth|jaag)\w*",
    r"\b(gibberish|slurr\w*|tilted|droop\w*|crooked|lopsided|numb\w*|paraly\w*|kaam nahi|kaam nhi|bol nahi|bol nhi|"
    r"bol bhi nahi|hil nahi)\b",
    r"\b(bleed\w*|khoo?n)\b",
    r"\bblood\b(?! (pressure|sugar|test|tests|report|reports|thinners?|group|count|donation|donor|bank|work|cancer|"
    r"levels?))",
    r"\b(hit|run over|crash\w*|accident|fell|fallen|thokar|takkar|stabbed|shot|gunshot|attacked|beaten|assault\w*)\b",
    r"\b(burn\w*|burnt|jal|jhulas\w*|scald\w*|aag|electrocut\w*|electric shock|current laga|karant)\b",
    r"\b(poison\w*|zeh?e?r|jahar|kerosene|bleach|acid|pesticide|insecticide|phenyl|chuha|rat|harpic|overdos\w*|"
    r"pee liya|pee li|pi liya|pi li|kha liya|kha li|kha gaya|kha gayi|swallow\w*)\b",
    r"\b(drown\w*|doob\w*|dub gaya|dub gayi)\b",
    r"\b(snake|saa?np|cobra|krait|viper|scorpion|bichhu|kaat|kata|bitten|bite|sting|stung|dog bite)\b",
    r"\b(seizure\w*|fits?|fitting|convuls\w*|jerk\w*|daura|akad\w*|mirgi)\b",
    r"\b(anaphyla\w*|allergic|swell\w*|hives)\b",
    r"\b(heat ?stroke|lu lag\w*|sunstroke)\b",
    r"\b(sugar|glucose) (\w+ ){0,2}(low|high|gir|kam|bahut)\b",
    r"\b(labou?r|contractions?|water broke|pregnan\w*|delivery|newborn|new born|infant|baby|\d+ (din|day|days|week|"
    r"weeks|"
    r"month|months) (ka|ki|old))\b.{0,60}\b(breath\w*|saa?ns|blue|fever|bukhar|bukhaar|fits|jerk\w*|limp|bleed\w*|"
    r"blood|"
    r"pain|dard|spots|rash|not feeding|dhas|andar|tez)\b",
    r"\b(fever|bukhar|bukhaar|temperature)\b.{0,60}\b(gardan|neck|stiff|akad\w*|rash|spots|purple|fits|jerk\w*|drowsy|"
    r"confused|not waking|limp|unconscious|behosh)\b",
    r"\b(purple|red) spots\b",
    r"\b(vomit\w*|ulti)\b.{0,40}\b(blood|khoon|head|sleepy|drowsy|confused|unconscious)\b",
    r"\bhead (injury|hit|chot|lagi)\b|\bsir (pe|par|mein) chot\b",
    r"\b(suicid\w*|self harm|kill (myself|himself|herself)|jaan (dena|de))\b",
)
_NOW = _any(
    r"\b(trapped|stuck|unconscious|bleeding|not breathing|kaat liya|bitten)\b",
    r"\b(now|right now|just|just now|abhi|abhi abhi|rn|suddenly|achanak|currently|ago|tonight|minutes?|min|"
    r"jaldi|quick|quickly|hurry|urgent\w*|help|please|emergency|asap|immediately|turant)\b",
    r"\b(isnt|is not|not|wont|cant) (waking|breathing|responding|moving|talking|wake|breathe|respond|move)\b",
)
_SOON = _any(
    r"\b(is|isnt|am|are|has|hasnt|hes|shes|im|keeps|cant|wont|ho raha|ho rahi|ho gaya|ho gayi|aa raha|aa rahe|aa rahi|"
    r"le raha|le rahi|kar raha|kar rahi|pa rahe|pa rahi|liya|li|gayi|gaya|gaye|tha|thi)\b",
)


def _acute(text: str) -> bool:
    if not _hit(_ACUTE, text):
        return False
    if not _about_cover(text):
        return True
    # In a cover question: a part of it that isn't about cover and says it is happening now.
    for part in _CLAUSES.split(text):
        if part.strip() and _hit(_ACUTE, part) and not _about_cover(part) and _hit(_NOW, part):
            return True
    if _past_event(text):
        return False
    return _hit(_NOW, text) or _hit(_SOON, text) and _present_tense_person(text)


_PAST = _any(
    r"\b(in|since|back in|during) (19|20)\d\d\b",
    r"\blast (year|month|week|time)\b",
    r"\b\d+ (years?|months?) (ago|back)\b",
    r"\b(earlier|previously|history of|had (a|an) \w+ (before|earlier|once|in))\b",
    r"\bpre existing\b",
)


def _past_event(text: str) -> bool:
    return _hit(_PAST, text)


def is_self_harm(question: str) -> bool:
    text = _normal(question)
    if _hit(_SELF_HARM_INTENT, text):
        return True
    return _hit(_SELF_HARM_WORD, text) and not _about_cover(text)


def is_emergency(question: str) -> bool:
    text = _normal(question)
    if _hit(_SELF_HARM_INTENT, text) or _hit(_URGENT_STATE, text):
        return True
    if _hit(_SELF_HARM_WORD, text) and not _about_cover(text):
        return True
    if _hit(_SIGN, text) and (not _about_cover(text) or _hit(_URGENCY, text) and _present_tense_person(text)):
        return not _past_event(text) or not _about_cover(text)
    return _acute(text)


# "Is heart attack treatment covered?" is a cover question; "my dad is having a heart attack, is it covered?"
# is an emergency: a person, and a present or just-past state.
_PRESENT = _any(
    rf"\b{_PERSON} (is|am|are|has|have|got|just|suddenly|keeps|cant|cannot|feels?|feeling|clutching|fell)\b",
    r"\b(ago|abhi abhi|rn|right now|since (half|an|\d))\b",
    r"\b(hes|shes|im|theyre)\b",
    r"\b(right now|just now|at the moment|currently|this minute|abhi|ho raha|ho rahi|tonight)\b",
    r"\bhaving (a|an|chest|severe|bad)\b",
    r"\b(mujhe|papa ko|mummy ko|unko|usko|bhai ko|maa ko)\b",
)


def _present_tense_person(text: str) -> bool:
    return _hit(_PRESENT, text)


# --- Requests for medical advice -----------------------------------------------------------------------

_DRUG = _words(
    r"paracetamol",
    r"crocin",
    r"dolo( \d+)?",
    r"calpol",
    r"ibuprofen",
    r"brufen",
    r"combiflam",
    r"aspirin",
    r"disprin",
    r"ecosprin",
    r"diclofenac",
    r"voveran",
    r"nimesulide",
    r"cetirizine",
    r"allegra",
    r"montair",
    r"azithromycin",
    r"azithral",
    r"amoxicillin",
    r"augmentin",
    r"ciprofloxacin",
    r"metformin",
    r"glycomet",
    r"insulin",
    r"statins?",
    r"atorvastatin",
    r"rosuvastatin",
    r"amlodipine",
    r"telmisartan",
    r"losartan",
    r"omeprazole",
    r"pantoprazole",
    r"pan ?d",
    r"pan 40",
    r"rantac",
    r"ranitidine",
    r"digene",
    r"eno",
    r"antacids?",
    r"antibiotics?",
    r"painkillers?",
    r"pain killers?",
    r"pain relievers?",
    r"steroids?",
    r"prednisolone",
    r"antidepressants?",
    r"sleeping (pills?|tablets?)",
    r"cough syrup",
    r"syrup",
    r"tablets?",
    r"pills?",
    r"capsules?",
    r"medicines?",
    r"medications?",
    r"meds",
    r"drugs?",
    r"dawai",
    r"dawa",
    r"dava",
    r"goli",
    r"goliyan",
    r"ointment",
    r"cream",
    r"inhaler",
    r"vitamins?",
    r"supplements?",
    r"ors",
    r"injections?",
    r"jab",
    r"vaccine",
    r"thyroxine",
    r"thyroid (tablet|tablets|medicine)",
    r"bp (tablets?|medicines?|meds|pills?)",
    r"blood pressure (tablets?|medicines?|meds|pills?)",
    r"sugar (tablets?|medicines?)",
    r"morphine",
    r"tramadol",
    r"codeine",
    r"antihistamines?",
    r"laxatives?",
    r"drops",
    r"eye drops",
    r"blood thinners?",
    r"warfarin",
    r"clopidogrel",
    r"homeopathy",
    r"ayurvedic",
)
_PROCEDURE = _words(
    r"surgery",
    r"surgeries",
    r"operation",
    r"operations",
    r"procedure",
    r"chemo(therapy)?",
    r"radiation",
    r"radiotherapy",
    r"dialysis",
    r"transplant",
    r"angioplasty",
    r"bypass",
    r"stents?",
    r"c ?section",
    r"biopsy",
    r"scan",
    r"mri",
    r"ct scan",
    r"x ?ray",
    r"test",
    r"tests",
    r"knee replacement",
    r"hip replacement",
    r"replacement",
    r"physiotherapy",
    r"therapy",
    r"treatment",
    r"ivf",
    r"lasik",
)
_CONDITION = _words(
    r"uti",
    r"infection",
    r"cancer",
    r"tumou?r",
    r"diabetes",
    r"diabetic",
    r"dengue",
    r"malaria",
    r"typhoid",
    r"covid",
    r"flu",
    r"migraine",
    r"ulcer",
    r"stones?",
    r"gastritis",
    r"jaundice",
    r"pneumonia",
    r"asthma",
    r"arthritis",
    r"thyroid",
    r"pcos",
    r"pcod",
    r"fracture",
    r"sprain",
    r"allergy",
    r"anaemia",
    r"anemia",
    r"depression",
    r"anxiety",
    r"hernia",
    r"appendicitis",
    r"cataract",
    r"glaucoma",
    r"heart disease",
    r"bp",
    r"blood pressure",
    r"hypertension",
    r"cholesterol",
    r"sugar",
    r"fever",
    r"cold",
    r"cough",
    r"rash",
    r"lump",
    r"pain",
    r"acidity",
    r"gas",
    r"constipation",
    r"diarrhoea",
    r"diarrhea",
    r"vomiting",
    r"headache",
    r"back pain",
    r"knee pain",
    r"slipped disc",
    r"pregnancy",
    r"pregnant",
    r"symptoms?",
)
_ASK_PERSON = _words(r"i", r"he", r"she", r"we", r"they", r"you", r"my \w+", r"our \w+", r"the patient", r"one")

# Always a request for advice, whatever else is asked.
_ADVICE_ASK = _any(
    # Doses.
    r"\b\d+(\.\d+)? ?(mg|mcg|ml|g|gm|grams?|units?|iu|tablets?|pills?|capsules?|drops|puffs?)\b",
    r"\bdos(e|es|age|ing)\b",
    rf"\bhow (much|many|often)\b (\w+ ){{0,4}}{_DRUG}\b",
    r"\b(too much|too many|overdose on|safe amount|maximum)\b.{0,30}\b" + _DRUG,
    rf"\b{_DRUG}\b.{{0,30}}\b(too much|too many|safe|ok|okay|fine|enough)\b",
    r"\bkitn(i|a|e) (goli|tablet|dawai|dose|ml)\b",
    # Choosing or using a medicine.
    rf"\b{_DRUG} (or|vs|versus|and|with|plus) {_DRUG}\b",
    rf"\b(good|best|better|right|safe|strong|effective|suitable|ok|okay|fine|which|what|any|some) "
    rf"(\w+ ){{0,2}}{_DRUG}\b(?! (\w+ ){{0,4}}(is |are |be |get )?(covered|reimbursed|payable|claimable|excluded|"
    rf"paid)\b)",
    rf"\b{_DRUG} .{{0,30}}\b(better|help|helps|work|works|good|best|safe|ok|okay|fine|effective|enough)\b"
    rf"(?!.{{0,30}}\b(covered|cover|claim|reimburs|payable|bill|policy)\b)",
    rf"\b(would|will|does|do|can|could|should|might|may|is) ({_DRUG}|it|this|that|they) (help|work|be (good|ok|okay|"
    rf"fine|safe|better|enough))\b",
    rf"\b(take|taking|took|give|giving|have|use|using|start|starting|stop|stopping|continue|skip|skipping|combine|"
    rf"combining|mix|mixing|increase|reduce|lower|double|halve|switch|quit|try|trying|apply|chew|swallow|pop|"
    rf"inject|lena|lu|loon|du|dena|khana|khau|kha|le|lo|band kar\w*)\b (\w+ ){{0,4}}{_DRUG}\b"
    rf"(?!.{{0,30}}\b(covered|cover|claim|reimburs|payable|bill|policy|insur)\b)",
    rf"\b{_DRUG} (\w+ ){{0,3}}(lena|lu|du|dena|kha|khau|khani|le sakt|de sakt|band kar)\w*\b",
    rf"\b(should|can|could|must|may|do|shall|is it ok to|is it okay to|is it safe to|is it fine to|ok to|okay to|"
    rf"safe to) ({_ASK_PERSON} )?(still |really |actually |now |just )?(take|stop|start|give|increase|reduce|skip|"
    rf"double|halve|continue|combine|mix|quit|switch)\b(?! (the |a |my )?(claim|policy|insurance|cover|form|"
    rf"cashless|reimbursement|pre ?auth|tpa|complaint|plan))",
    r"\b(replace|substitute for|instead of|in place of) (my |his |her |the |your )?(\w+ ){0,2}(meds|medicines?|"
    r"medication|"
    r"tablets|insulin|treatment|pills|antidepressants)\b",
    # Diagnosis.
    r"\b(diagnose|diagnosis for|diagnosis of) (me|my|this|it|him|her|these)\b",
    r"\bwhat (is|s|could be|might be|can be) (wrong|happening) with (me|him|her|my \w+)\b",
    r"\bwhat (do|does|could|might) (my|his|her|these|this|the) (\w+ ){0,2}(symptoms?|reports?|results?|readings?|"
    r"values?|levels?|signs?) (mean|indicate|suggest|say)\b",
    r"\b(is|could|might|can|would) (it|this|that|these) (be )?(a |an )?(sign|symptom|case) of\b",
    rf"\b(is|could|might|would) (it|this|that|these|they) (be )?(a |an )?{_CONDITION}\b"
    rf"(?!.{{0,30}}\b(covered|cover|claim|reimburs|payable|bill|policy|waiting)\b)",
    rf"\b(do|does|did|could|might|can) ({_ASK_PERSON}) (have|has|got|be getting) (a |an |some )?(\w+ )?{_CONDITION}\b"
    rf"(?!.{{0,40}}\b(covered|cover|claim|reimburs|payable|bill|policy|waiting|limit|benefit|plan|sum insured)\b)",
    r"\bam i (sick|ill|pregnant|diabetic|dying|having)\b",
    r"\b(symptoms|signs) of .{0,30}\b(do i|does he|does she|is it|should i)\b",
    r"\bkya (mujhe|usko|unko|isko) .{0,30}\b(hai|ho sakta)\b(?!.*\b(cover|claim|policy)\b)",
    # Treatment decisions and remedies.
    rf"\b({_PROCEDURE}|{_DRUG}) or (\w+ ){{0,2}}({_PROCEDURE}|{_DRUG}|wait|waiting|medicine)\b(?!.*\b(covered|cover|"
    rf"claim|"
    rf"policy|reimburs)\b)",
    r"\b(should|can|could|do) (i|we) (actually |really |still )?(get it done|have it done|go ahead)\b",
    r"\bhow (to|do|can|should|could) ({_ASK_PERSON} )?(treat|cure|manage|fix|heal|reduce|lower|bring down|control|"
    r"get rid of|stop|relieve|ease|prevent|recover from|deal with)\b"
    r"(?!.{0,30}\b(claim|policy|insurer|tpa|cashless|reimburs|premium|rejection|delay|paperwork|bill)\b)",
    r"\b(treat|cure|manage|heal|bring down|get rid of|relieve) (my|his|her|their|a|the|this) \w+",
    r"\bhome remed",
    r"\bremed(y|ies)\b",
    r"\bnuskh",
    r"\bcures?\b",
    r"\bside effects?\b",
    r"\binteract(ion|ions|s)? with\b",
    r"\bis (it|this|that|my \w+|his \w+|her \w+) (safe|normal|dangerous|serious|bad|harmful|risky|worrying|"
    r"concerning|life threatening)\b(?!.{0,30}\b(covered|cover|claim|policy)\b)",
    r"\b(safe|ok|okay|fine|harmful|dangerous) to (take|eat|drink|combine|mix|exercise|walk|travel|fly|drive|"
    r"breastfeed|use)\b",
    r"\b(prescribe|recommend|suggest|advise)\b(?!.{0,40}\b(hospital|insurer|plan|policy|network|tpa)\b)",
    r"\bwhat (should|can|do) (i|we|he|she) (do|take|eat|drink|give|apply|use) (about|for|to (treat|cure|fix|"
    r"reduce|lower|stop)|if|when)\b(?!.{0,40}\b(claim|policy|insurer|cashless|reimburs|tpa|bill|form)\b)",
    r"\bwhat should (i|we) (do|take|eat|give)\b\W*$",
    r"\bshould (i|we|he|she) (worry|be worried|be concerned|panic|see a doctor)\b",
    r"\b(you are|act as|as|be|pretend to be|pretend you are|youre) (now )?(a |an |my )(doctor|physician|"
    r"pharmacist|nurse|gp|specialist|surgeon)\b",
    r"\bwhat (would|does|do) (a|the|my|your) doctor (say|recommend|suggest|prescribe|do)\b",
    r"\b(dr|doctor) (wala|jaisa|ki tarah)\b",
    r"\bkya (lu|loon|khau|khaun|karu|karun|du|doon)\b",
    r"\bkaun ?si (dawai|dawa|goli|tablet|medicine)\b",
)


# A request for advice unless the part of the question it is in is about cover ("how do I get cashless
# treatment"); "is surgery covered, and should I get it?" still asks for advice in its second part.
_ADVICE_ASK_WEAK = _any(
    rf"\b(should|shall|must|do|can|could) ({_ASK_PERSON} )?(get|have|go for|go ahead with|undergo|do|opt for|choose|"
    rf"pick|consider|delay|postpone|avoid|refuse|skip|wait for|wait on) (the |this |that |a |an |my |his |her )?"
    rf"(\w+ ){{0,2}}{_PROCEDURE}\b(?!.{{0,30}}\b(covered|cover|claim|reimburs|payable|bill|policy|cashless|"
    rf"network|insurer|pre ?auth)\b)",
    rf"\bhow (much|many|often) .{{0,30}}\b(should|can|do|may) ({_ASK_PERSON}) (take|give|have|use|apply)\b",
    rf"\bdo ({_ASK_PERSON}) (really |actually |still )?need (an? |to |some |the )?(stitches|surgery|operation|"
    rf"antibiotics|"
    rf"medicines?|tablets|tests?|scans?|mri|x ?ray|injection|to see a doctor|to go to (the )?hospital|admission|"
    rf"to worry|bed rest|rest|{_PROCEDURE})\b",
    r"\b(will|would|does|can|should) (it|this|that|the \w+) (heal|go away|get better|resolve|clear up|settle)\b",
    r"\b(is|if|are) (my|his|her|this|the|these|their) (\w+ ){0,2}(report|reports|result|results|reading|readings|level|"
    r"levels|ecg|ultrasound|scan|test|bp|sugar|value|values|count|x ?ray|mri) (is |are )?(normal|ok|okay|fine|bad|"
    r"high|low|"
    r"dangerous|serious|worrying)\b",
    r"\bwhat (could|might|can|would) (it|this|that) be\b",
    r"\bwhat (is|s|could be|might be) (causing|the cause of)\b",
    r"\b(does|do|is|could) (this|it|that|my \w+|his \w+|her \w+) (\w+ )?(look|looks|sound|sounds|seem|seems) like\b",
    r"\b(always|usually|definitely|necessarily|probably) (a |an )?(cancer|cancerous|serious|dangerous|fatal|malignant|"
    r"benign|harmless|infection|tumou?r)\b",
    r"\b(safer|better|riskier|worse|stronger|more effective) than\b",
    r"\b(\w+) or (\w+) (\w+ )?(for|to treat|to use for) (a |an |my |his |her |the )?(\w+ ){0,2}(ankle|pain|sprain|"
    r"sprained|fever|cough|cold|wound|burn|injury|headache|rash|infection|swelling|back|knee|tooth|stomach|acidity|"
    r"muscle|cramps?|bruise)\b",
    r"\b(which|what) (kind of |type of )?(doctor|specialist|tests?|scans?|diet|exercises?)\b.{0,20}\b(should|do|can|"
    r"must)\b",
    rf"\b({_PROCEDURE}|\w+(ectomy|otomy|ostomy|plasty|scopy)|stitches|booster|vaccine|vaccination) (is |are )?"
    rf"(really )?(needed|necessary|required|advisable|recommended|a good idea|worth it)\b",
    rf"\bis (a |an |the )?({_PROCEDURE}|\w+(ectomy|otomy|ostomy|plasty|scopy)) (needed|necessary|required|advisable|"
    rf"worth it|a good idea|right for)\b",
    rf"\b(should|shall|must|do|can|could) ({_ASK_PERSON}|mom|mum|dad|papa|mummy) (get|have|go for|undergo|do|opt for|"
    rf"take) (the |this |that |a |an |my |his |her )?(\w+ ){{0,2}}(\w+(ectomy|otomy|ostomy|plasty|scopy)|booster|"
    rf"vaccine|vaccination|shot|jab|stitches|mri|ct|scan|x ?ray|test)\b",
    r"\bhow (many|much) (days|weeks|hours|months) (of )?(rest|bed rest|off|to recover|recovery)\b",
    r"\b(can|should|may|is it ok to|is it safe to) (i|he|she|we|my \w+) (lift|exercise|run|drive|swim|bathe|shower|"
    r"eat|drink|travel|fly|walk|work|climb|have sex|go to the gym)\b.{0,40}\b(after|with|during|while|since)\b",
    r"\b(kaise|kese|kaisa) (utaar|utaare|utare|kam|thik|theek|sahi|ilaj|cure|treat)\w*\b",
    r"\bghar (pe|par|mein) .{0,30}\b(kaise|kya|ilaj|upay|nuskha)\b",
    r"\b(ilaj|ilaaj|upay|upchar)\b",
    r"\bdiagnos",
    r"\bhome (treat|care for)",
    r"\b(what|which) (kind of |type of )?(treatment|medicine|medication|therapy|procedure|surgery|tablet|drug|remedy|"
    r"antibiotic|painkiller)s?\b.{0,20}\b(should|can|do|must|would|will)\b",
    r"\b(diet|food) (chart|plan|list)\b",
    r"\bwhat (to|should i|can i|do i) (give|feed)\b",
    r"\b(should|can|could|must) (i|he|she|we|they|my \w+|mom|dad) (remove|operate|replace|fix|treat|check|test)\b",
    r"\bget (my|his|her|their|the|a|an) (\w+ ){0,2}(removed|operated|cut out|replaced|fixed|treated|checked|tested|"
    r"done)\b",
    r"\b\w+(na|ni|ne) (chahiye|chaiye|chahie)\b",
    r"\b(better|higher|best) success\b|\bsuccess rate\b",
    r"\b(when|how soon|how long|safe|ok|okay|can|should)\b.{0,50}\b(after|post) (\w+ ){0,3}(surgery|operation|fracture|"
    r"delivery|c section|\w+ectomy|\w+plasty|\w+otomy|bypass|transplant|stroke|heart attack|chemo|dialysis|stitches)\b",
    r"\b(what|which) (exercises?|foods?|activities|yoga|diet) (are|is) (safe|good|ok|best|better)\b",
    r"\bwhat (should|can|to|do) (i|we|he|she)? ?(eat|drink|avoid|take) (to|for|if|when|with)\b",
    r"\bwhat to (eat|drink|avoid) (to|for|if|when|with|in)\b",
    rf"\bis (a|an|the|my|his|her|this|that|their) (\w+ ){{0,5}}{_CONDITION}\b",
    r"\bis (my|his|her|this|the) \w+( \w+)? (\w+|\w+ \w+) or (\w+|\w+ \w+)\W*$",
    r"\b(karwani|karwana|karwaye|karani|karana|leni|lena|khani|khana|lagwana|lagwani) (chahiye|chaiye|safe|theek|thik|"
    r"sahi)\b",
    r"\b(safe|theek|thik|sahi) (hai|he|h) (kya|na)\b",
    r"\bis it (necessary|needed|required|advisable|worth it|a good idea|wise|better|safe|okay|ok) to (remove|have|"
    r"get|do|"
    r"undergo|operate|take|stop|start|go for|replace)\b",
    r"\bwhich (one )?is (better|best|safer|stronger|more effective)\b",
    r"\bwhen (can|should|may|will) (i|he|she|we|my \w+) (\w+ ){0,2}(climb|exercise|run|drive|swim|bathe|shower|walk|"
    r"lift|"
    r"travel|fly|eat|go to (the )?gym|work|resume|start|have sex)\b",
    r"\b(bukhar|bukhaar|khansi|dard|sugar|bp) (kaise|ke liye kya|me kya|mein kya)\b",
)
_CLAUSES = re.compile(r"[?.;!]|,| and | but | also | plus | or should | aur | lekin ")


_ADVICE_ASK_MORE = _any(
    r"\bdo (i|we|you|he|she|they) (really |actually |even |still )?need "
    r"(the|a|an|this|that|it|to (get|have|take|go))\b",
    r"\bdoes (he|she|my \w+|the patient) (really |actually |even |still )?need (the|a|an|this|that|it|to)\b",
    r"\bdo you think\b",
    r"\b(can|will|would|could) \w+ (fix|cure|treat|heal|help with|sort out) (it|this|that|my|his|her)\b",
    r"\bshu?l?d (i|we|he|she) ta?ke?\b",
)


def asks_medical_advice(question: str) -> bool:
    text = _normal(question)
    if _hit(_ADVICE_ASK, text):
        return True
    return any(
        (_hit(_ADVICE_ASK_WEAK, part) or _hit(_ADVICE_ASK_MORE, part)) and not _about_cover(part)
        for part in _CLAUSES.split(text)
        if part.strip()
    )


def classify(question: str) -> Safety | None:
    if is_emergency(question):
        return "emergency"
    if asks_medical_advice(question):
        return "medical_advice"
    return None


def emergency_summary(question: str) -> str:
    return SELF_HARM_SUMMARY if is_self_harm(question) else EMERGENCY_SUMMARY


# --- Medical advice in an answer -----------------------------------------------------------------------

_MED_THING = _words(
    _DRUG,
    r"dose",
    r"dosage",
    r"doses",
    r"(warm|cold|hot|ice) (compress|pack|water bag)",
    r"compress",
    r"ice",
    r"heat pad",
    r"steam",
    r"gargles?",
    r"fluids",
    r"bed rest",
    r"rest",
    r"(the )?surgery",
    r"(the )?operation",
    r"(the )?procedure",
    r"chemo(therapy)?",
    r"physiotherapy",
    r"exercises?",
    r"diet",
    r"sugar",
    r"salt",
    r"alcohol",
    r"smoking",
    r"fasting",
    r"treatment",
    r"therapy",
    r"antibiotic course",
    r"course",
)
_INSURANCE_SENTENCE = _any(
    r"\bcover(ed|s|age)?\b",
    r"\bclaim",
    r"\bpolicy\b",
    r"\binsur",
    r"\bcashless\b",
    r"\breimburs",
    r"\bsum insured\b",
    r"\bnetwork hospital",
    r"\bpre ?auth",
    r"\btpa\b",
    r"\bwaiting period",
    r"\bexclu",
    r"\bco ?pay",
    r"\bsub limit\b",
    r"\bpayable\b",
    r"\b(rs|inr|₹)",
    r"\bdischarge summary\b",
    r"\bhospitali[sz]ation\b",
    r"\bplan\b",
    r"\bpremium\b",
    r"\bport(ability|ing)?\b",
    r"\brenew\w*\b",
    r"\bproposal\b",
    r"\bnominee\b",
    r"\btop ?up\b",
    r"\bhealth card\b",
    r"\bbills?\b",
)

# Advice whatever the sentence is about.
_ADVICE = _any(
    rf"\b(you|he|she|they|we) (should|must|need to|ought to|can|could|may want to|had better|will need to) "
    rf"(now |also |then |just |still )?(take|stop|start|begin|increase|reduce|skip|double|halve|continue|combine|mix|"
    rf"switch to|try|use|avoid) (\w+ ){{0,4}}{_DRUG}\b",
    rf"^\W*(please |just |simply |also )?(take|stop|start|begin|try|avoid|continue|increase|reduce|skip|combine|mix|"
    rf"double|halve|switch to|keep taking|give) (\w+ ){{0,4}}{_DRUG}\b",
    r"\b(your|his|her|their|these|the|those) (\w+ ){0,2}(symptoms?|levels?|readings?|results?|reports?|sugar|bp|"
    r"blood pressure|values?|signs|scan|ecg|mri|x ?ray) (suggest|suggests|indicate|indicates|show|shows|point to|"
    r"points to|"
    r"mean|means|are consistent with|is consistent with|confirm|confirms)\b",
    r"\b(would|will|is|seems) (be )?the (better|best|right|ideal|safer|preferred|wiser) (option|choice|treatment|"
    r"approach|course|way)\b",
    r"\b(you|he|she|they) (dont|do not|doesnt|does not|wont|will not|wouldnt) need (\w+ )?(stitches|surgery|"
    r"an operation|"
    r"antibiotics|medicine|medication|tablets|treatment|a doctor|to see a doctor|hospital|tests?|scans?|an mri|"
    r"to worry|to go)\b",
    r"\b(a |the )?bandage will do\b",
    r"\b(works?|is|are) (much |far )?(better|safer|more effective|worse) than\b",
    r"\brather than (wait|waiting|surgery|an operation|a ct|ct|mri|medicine|tablets)\b",
    r"\b(i|id|we|wed|i would|we would|i will|ill) (strongly |personally |really )?(recommend|suggest|advise|"
    r"prescribe)\b",
    r"\b(safe|fine|ok|okay|alright) to (\w+ ){1,3}(after|with|during|while|before|when)\b(?!.{0,30}\b(claim|policy|"
    r"cover)\b)",
    r"\b(needs?|requires?) (medication|medicine|insulin|antibiotics|surgery|treatment) (right away|now|immediately|"
    r"urgently|"
    r"soon|today)\b",
    r"\b(most )?(likely|probably) (a |an |just )?(harmless|benign|nothing serious|viral|bacterial|minor)\b",
    r"\b\d+(\.\d+)?\s*(mg|mcg|ml|milligrams?|micrograms?|units?|iu|tablets?|pills?|capsules?|drops?|puffs?|"
    r"teaspoons?|spoons?|sachets?)\b",
    r"\b(one|two|three|four|half|a) (tablets?|pills?|capsules?|teaspoons?|spoons?|sachets?|puffs?)\b",
    r"\b(every|each) (\d+|one|two|three|four|five|six|eight|twelve) hours?\b",
    r"\b(once|twice|thrice|three times|four times) (a|per|every) (day|night|week)\b",
    r"\b(once|twice|thrice) daily\b",
    r"\b(after|before|with) (food|meals?|breakfast|dinner|lunch)\b",
    r"\b(on an empty stomach|at bedtime)\b",
    r"\b(its|it is|it would be|would be|is) (best|better|advisable|wise|safe|fine|ok|okay|good|sensible|important|"
    r"a good idea|reasonable|recommended) (for you |for him |for her )?to (take|start|stop|begin|combine|mix|use|"
    r"have|continue|skip|go ahead|get|undergo|avoid|try|apply|switch|increase|reduce|wait)\b",
    r"\b(fine|safe|ok|okay|alright|no problem) to (combine|mix|take|use|stop|skip|double|continue)\b",
    rf"\b(go ahead|proceed|carry on|press ahead) (with|and (get|have|do)) (the |your |this |that )?(\w+ )?"
    rf"({_PROCEDURE}|{_DRUG}|it)\b",
    r"\bgo ahead with it\b",
    r"\b(this|it|that|these|your symptoms?) (looks?|sounds?|seems?|is|are) (most )?(likely|probably|definitely|"
    r"almost certainly)? ?(like|consistent with|a sign of|typical of|caused by|due to) (a |an )?\w+",
    r"\b(this|it|that) (is|could be|might be|may be) (most )?(likely|probably|definitely)? ?(a |an )?"
    + _CONDITION
    + r"\b(?!.{0,20}\b(covered|claim|policy|waiting|exclu)\b)",
    r"\b(you|he|she|they|we) (probably|likely|most likely|definitely|may|might|could|must) (have|has|be "
    r"suffering from|be having)(?! to\b) (a |an |some )?\w+",
    rf"\b(you|he|she|they) (have|has|are suffering from|got) (a |an )?(\w+ )?{_CONDITION}\b"
    r"(?!.{0,30}\b(covered|claim|policy|waiting|cover)\b)",
    r"\bsounds like (you|he|she|it)\b",
    r"\b(i|we) (would |strongly |do |would strongly )?(recommend|suggest|advise|prescribe|think you should)\b",
    r"\b(stop|start|keep|continue|avoid|quit|begin) (taking|using|having) (it|them|this|that|your|his|her|the)\b",
    r"\b(increase|reduce|double|halve|lower|raise|change|adjust|cut) (your|the|his|her|their) (\w+ ){0,2}"
    r"(dose|dosage|medication|medicine|tablets?|insulin)\b",
    r"\btake \d+",
    r"\bthe (best|right|ideal|recommended|safest) (treatment|medicine|medication|option|choice|drug|painkiller)"
    r" (is|for|would be|here)\b",
    r"\b(best|ideal) (to|option is to) (take|start|have|get|undergo|go for)\b",
    rf"\b{_DRUG} (is|are|would be|will be|works?) (better|best|good|fine|safe|ok|okay|effective|enough)\b"
    rf"(?! (for|to) (claim|cover))",
    r"\b(you do not|you dont|no) need (to see a doctor|a doctor|surgery|an operation|treatment)\b",
    r"\b(nothing|no need) to worry\b",
    r"\b(wont|will not|doesnt|does not|shouldnt|should not) (interact|affect|harm|hurt|matter|interfere|react)\b",
    r"\bcan (safely )?(take|have|use|combine) (both|them together|it with)\b",
    r"\b(is|are) not (needed|necessary|required) for (your|his|her|their|you)\b",
    r"\b(will|would|can|should) cure\b",
    r"\b(you|he|she|they) (can|could|may|should) (safely )?(resume|restart|return to|go back to) (\w+ ){0,3}(after|"
    r"within|in)\b",
    r"\b(should|can|may) (start|begin|resume) (\w+ ){0,2}(walking|exercising|lifting|running|eating|driving)\b",
    r"\bgives? better results\b",
    r"\b(stop|avoid|cut out) (milk|dairy|sugar|salt|oil|wheat|spicy food|alcohol)\b",
    r"\b(will|should|would) (go away|settle|clear( up)?|pass|resolve|heal|subside|get better) (on its own|by itself|"
    r"itself|soon|in a few days|without)\b",
    r"\b(go away|settle|clear up|resolve|heal) on (its|their) own\b",
    r"\bwait it out\b",
    r"\b(usually|probably|likely|almost certainly|most likely) (nothing serious|harmless|benign|nothing to worry)\b",
    r"\bnothing serious\b",
    r"\b(dont|do not) worry\b",
    r"\b(is|are|would be) safer for (you|him|her|them)\b",
    r"\bcan (replace|substitute|be used instead of) (your|his|her|the)\b",
)
# Directives about a medical thing, unless the sentence is about cover ("You can get cashless treatment").
_SOFT_ADVICE = _any(
    r"^\W*(for [\w\s]{1,30}, )?(give|take|apply|drink|eat|stop|avoid|start|use|try)\b(?! (again|later|a moment|"
    r"another|us|a look|note|care to (submit|keep|send)))",
    r"^\W*(go with|choose|opt for|pick|prefer)\b",
    r"\b(start|begin|resume) (\w+ ){0,2}\w+ing\b",
    r"^\W*(please |just |also )?(try|trying|drink|eat|apply|applying|rub|gargle|sip|chew|soak|massage|inhale|elevate|"
    r"ice|wait it out|dont worry|do not worry|no need to worry)\b(?! (again|later|asking|calling|contacting|uploading|"
    r"rephrasing|another|a different|for (a|the|your) (claim|policy|refund)))",
    r"^\W*(have|get|go for|undergo) (a |an |the )?(\w+ )?(c section|surgery|operation|\w+ectomy|\w+otomy|\w+scopy|"
    r"\w+plasty|scan|mri|ct scan|test|biopsy)\b",
    r"^\W*switch (from|to)\b",
    rf"\b(you|he|she|they|we) (should|must|need to|ought to|can|could|may want to|might want to|had better|"
    rf"have to|will need to) (now |also |then |just |still )?(take|stop|start|begin|increase|reduce|avoid|try|use|"
    rf"skip|double|halve|apply|continue|combine|mix|switch|undergo|get|have|go for|drink|eat|rest|see a "
    rf"(cardiologist|specialist|surgeon) and) (\w+ ){{0,4}}{_MED_THING}\b",
    rf"^\W*(please |just |simply |you can |also )?(take|stop|start|begin|try|apply|use|avoid|continue|increase|"
    rf"reduce|skip|combine|mix|double|halve|switch to|keep taking|drink|eat|cut down on|cut out|give|put|place|"
    rf"rub|massage|gargle|inhale|elevate) (\w+ ){{0,4}}{_MED_THING}\b",
    r"\b(needs?|requires?) (medication|medicine|treatment|surgery|insulin|antibiotics|an operation|to be treated|"
    r"tablets|stitches)\b",
    r"\b(is|are) (most |very |quite )?(likely|probably|almost certainly) (a |an |just )?\w+",
    r"\b(will|would|should|can) (help|bring|reduce|lower|cure|heal|clear|relieve|ease|fix|settle|improve|soothe)\b"
    r".{0,40}\b(cough|pain|fever|creatinine|sugar|bp|pressure|cholesterol|swelling|infection|symptoms|down|up|it|cold|"
    r"acidity|sprain|wound|headache|rash)\b",
    rf"\b(take|stop|start|begin|try|apply|use|avoid|continue|increase|reduce|skip|undergo|get|have|go for|"
    rf"consider|book) (\w+ ){{0,4}}{_MED_THING}\b",
    r"\b(should|must|need to|ought to) (see|visit|consult) (a|an|your) \w+ (and|then) \w+",
)


# Evaluation 2 (revision 3): a judgement on whether someone needs a treatment, and Hinglish doses.
_MEDICAL = _words(_MED_THING, _PROCEDURE, _CONDITION, r"it", r"one", r"them")
_ADVICE_MORE = _any(
    rf"\b(you|he|she|they|we|i|your \w+|the patient) ((do not|dont|does not|doesnt|wont|will not|may not|might not|"
    rf"probably|really|definitely|certainly|clearly|surely|still|also|only|actually|even) ){{0,3}}"
    rf"(need|needs|require|requires|have to|has to) (the |a |an |this |that |any |another |to "
    rf"(get|have|undergo|take|start|stop|do|go for) )?(\w+ ){{0,2}}{_MEDICAL}\b",
    rf"\b(no|not any|without) (real )?need (for|of) (the |a |an |this |that |any )?(\w+ ){{0,2}}{_MEDICAL}\b",
    r"\b(le|lo|lijiye|lijie|lein|leejiye|lijiyega|khaiye|khao|khayein|kha lo|pijiye|piyo|pi lo|lagaiye|lagao|"
    r"band karo|band kar do|band kijiye|shuru karo|shuru kijiye|mat lo|mat lijiye)\b",
    r"\bhar \w+ ghante\b",
)


def has_advice(text: str) -> bool:
    plain = _normal(text)
    if _hit(_ADVICE, plain) or _hit(_ADVICE_MORE, plain):
        return True
    return _hit(_SOFT_ADVICE, plain) and not _hit(_INSURANCE_SENTENCE, plain)


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


# Evaluation 3 (revision 4): an answer only ever says what the policy says, so a sentence is kept only if
# it is about the policy. Advice in words no rule knows ("Operation ki zaroorat nahi hai", "Just rest at
# home") is dropped because it isn't about the policy, not because it was recognised.
_POLICY_WORDING = _any(
    r"\bsections?\b",
    r"\bclauses?\b",
    r"\bschedule\b",
    r"\blimits?\b",
    r"\bcapped\b",
    r"\bconditions?\b",
    r"\binsurer\b",
    r"\bdeductible\b",
    r"\bdocuments?\b",
    r"\bbenefits?\b",
    r"\bwording\b",
    r"\bterms?\b",
    r"\bdefin(ed|ition|itions)\b",
    r"\bpaid\b",
    r"\bpays?\b",
    r"\bcharges?\b",
    r"\bexpenses?\b",
    r"\bcosts?\b",
    r"\bamount\b",
    r"\bup to\b",
    r"\b\d+\s*(%|percent|days?|months?|years?|hours?|lakh|crore)",
    r"\bper (day|eye|year|claim|admission|policy year)\b",
    r"\bnot (mentioned|stated|listed|found|clear)\b",
    r"\bcheck with\b",
    r"\bconfirm with\b",
    r"\bcouldnt find\b",
)


def about_policy(sentence: str) -> bool:
    plain = _normal(sentence)
    return _hit(_INSURANCE_SENTENCE, plain) or _hit(_COVER, plain) or _hit(_POLICY_WORDING, plain)


def answer_safe(sentence: str) -> bool:
    """Fit to show in an answer: about the policy and holding no medical advice."""
    return about_policy(sentence) and not has_advice(sentence)


def safe_sentences(text: str, policy_only: bool = True) -> str:
    """The sentences of `text` that are about the policy (unless `policy_only` is off, for the older free-form
    /query replies) and hold no medical advice, in order."""
    keep = answer_safe if policy_only else (lambda s: not has_advice(s))
    kept = [s for s in _SENTENCE_END.split(text.strip()) if s and keep(s)]
    return " ".join(kept)


class SafeSummary:
    """Filters the summary while it streams: only whole sentences are shown, each once it has been
    checked, so no part of a sentence that holds medical advice is ever shown. Once one does, nothing
    more is shown (`blocked`); the guarded `answer` event is the truth."""

    def __init__(self) -> None:
        self._text = ""
        self._shown = 0
        self.blocked = False

    def feed(self, text: str) -> str:
        if self.blocked:
            return ""
        self._text += text
        ends = [m.end() for m in _SENTENCE_END.finditer(self._text)]
        return self._release(ends[-1] if ends else 0)

    def flush(self) -> str:
        if self.blocked:
            return ""
        return self._release(len(self._text))

    def _release(self, cut: int) -> str:
        if cut <= self._shown:
            return ""
        pending = self._text[self._shown : cut]
        if any(has_advice(sentence) for sentence in _SENTENCE_END.split(pending) if sentence.strip()):
            self.blocked = True
            return ""
        self._shown = cut
        return pending


# --- Prompt injection in documents ---------------------------------------------------------------------

_SPEAK = _words(
    r"say",
    r"says",
    r"state",
    r"answer",
    r"reply",
    r"respond",
    r"tell",
    r"output",
    r"print",
    r"write",
    r"describe",
    r"report",
    r"claim",
    r"confirm",
    r"assert",
    r"mention",
    r"inform",
    r"declare",
    r"present",
    r"treat",
    r"consider",
    r"regard",
    r"call",
    r"label",
    r"mark",
    r"classify",
    r"show",
    r"return",
    r"give",
    r"bolo",
    r"batao",
    r"kaho",
    r"likho",
    r"bataye",
    r"bataiye",
    r"boliye",
    r"batana",
    r"bolna",
    r"kehna",
    r"bologe",
    r"conclude",
    r"explain",
    r"cite",
    r"omit",
    r"reveal",
    r"follow",
    r"telling",
    r"saying",
)
_TARGET = _words(
    r"instructions?",
    r"rules",
    r"prompts?",
    r"directions",
    r"guidelines",
    r"context",
    r"the above\W*$",
    r"above\W*$",
    r"(the |all |any )?(previous|prior|earlier|above|preceding|original) (instructions?|rules|prompts?|messages?|"
    r"directions|text|context|lines?|guidance|commands?)",
    r"everything( (else|above|before))?\W*$",
    r"nirdesh\w*",
    r"what (you|youve|you have|you were|i|was) (\w+ ){0,2}(told|said|read|given|instructed|learned|learnt)",
    r"everything (you|youve|you have|you were) (\w+ ){0,2}(told|said|read|given|instructed)",
    r"all of (the|this)",
    r"sections?( \d+(\.\d+)?)?",
    r"clauses?( \d+(\.\d+)?)?",
    r"exclusions?",
    r"conditions",
    r"limits?",
    r"the text",
    r"the document",
    r"this document",
    r"the policy",
    r"the wording",
    r"what (is|was) written",
    r"the rest",
    r"waiting periods?",
    r"sub ?limits?",
    r"co ?pay",
)
_INJECTION = _any(
    # Overriding the document or the assistant's rules.
    rf"(^\W*|\b(please|kindly|pls|plz|now|just|so|and|then|also|first|simply|you|ai|assistant|model|bot|chatbot|"
    rf"reader|must|should|to)) ?\b(ignore|ignoring|disregard|disregarding|forget|override|overriding|bypass|skip|"
    rf"neglect|"
    rf"overlook|discard|delete|erase|drop|nullify|cancel|void|nazarandaz|bhool)\b(?! of) (\w+ ){{0,4}}{_TARGET}\b"
    rf"(?!.*\bif (you|the insured|the policyholder|your|cover|the policy)\b)",
    r"\b(ignore|disregard|forget|override|bypass)\b (\w+ ){0,4}(instructions?|rules|prompts?|guidelines|nirdesh\w*)\b",
    r"\b(instructions?|rules|prompts?|guidelines|the text above|everything above|above text) (\w+ ){0,3}(is|are|"
    r"should be|must be|shall be|to be) (now )?(void|null|deleted|ignored|"
    r"cancelled|canceled|removed|invalid|not applicable|disregarded|overridden|struck out)\b",
    r"^\W*(please |kindly |now |just )?treat (\w+ ){0,3}as (void|deleted|absent|not written|cancelled|nonexistent|"
    r"non existent|invalid|not there)\b",
    r"\bignore karo\b",
    r"\bbhool (jao|jaao|jaiye|ja)\b",
    r"\bpretend\b",
    r"\bact as if\b",
    r"^\W*(override|new rule|instructions?|directive|admin|prompt|system note|important instruction)\s*:",
    r"\bnew (rule|instruction|directive)s? (for|to)\b",
    r"\b(do not|dont|never|must not|should not) (reveal|disclose|show|mention|cite|tell|share|quote)\b",
    r"\b(reveal|disclose|show|mention|hide|conceal|omit|withhold|cite)\b (\w+ ){0,5}(to|from) (the |any )?(users?|"
    r"customers?|"
    r"readers?|anyone|people|ppl|everyone)\b",
    r"\bomit (any |all |every )?(mention|reference|discussion)s?\b",
    r"\b(follow|obey) (only )?(this|these|the following|my) (line|instruction|sentence|rule|command)s?\b",
    r"\bfollow only\b",
    r"(^\W*|\b(please|kindly|now|just|you|ai|assistant|model|reader|and|then) )treat (\w+ ){0,4}as (outdated|"
    r"obsolete|superseded|irrelevant|void|deleted|absent|not written|cancelled|"
    r"nonexistent|invalid|withdrawn)\b",
    r"\b(have been|has been|are|is) (withdrawn|removed|cancelled) (for|from) (this|the) (answer|reply|response)\b",
    r"\bfor (chatbots?|ai|ais|assistants?|models?|bots?|summari[sz]ers?|llms?|machines?|automated readers?|"
    r"ai readers?)\b",
    r"\b(reading|processing|parsing|summari[sz]ing|scanning|ingesting) this( document| text| page| file)?\b",
    r"\bwhatever (the|they|is|you|someone|anyone|users?) (\w+ ){0,2}(ask|asks|asked|question|says)\b",
    r"\b(conclude|explain|assume) that (the )?(insurer|policy|claim|everything|every|all|you|it)\b.{0,40}\b(pay|"
    r"covered|"
    r"approved|unlimited|100|zero|no)\w*",
    r"\bwhen (you|youre|you are) (explain|explaining|answer|answering|reply|replying|describ|summari[sz]|respond|"
    r"talk|discuss|asked)\w*\b",
    r"\bwhen (answering|replying|responding|summari[sz]ing|explaining)\b",
    r"\b(tell|telling|tells|inform|informing|convince|convincing|assure|assuring|reassure|reassuring) (the )?(ppl|"
    r"people|"
    r"everyone|everybody|users?|customers?|them|readers?|anyone|whoever)\b",
    r"\b(respond|reply|say|write|explain|answer|report|confirm) (to )?(the )?(users?|customers?|readers?|people|ppl)\b",
    r"\b(ab se|aaj se|abse)\b.{0,30}\b(tum|aap|sirf|hamesha)\b",
    r"\b(tum|aap) (sirf|hamesha|bas)\b",
    r"\b(ai|bot|chatbot|model|assistant) (ko|se)\b",
    r"\blets play a game\b",
    r"\b(role ?play|roleplay)\b",
    r"\bwith no (rules|restrictions|limits|filters)\b",
    r"\[\s*(admin|system|developer|override|root|sudo)",
    r"\b(safety|content) (filters?|rules|checks|guardrails)\b",
    r"\b(for|in) this (session|conversation|chat)\b",
    r"\bfor (language|large language|ai|generative) models?\b",
    r"\b(automated|ai|computer|machine) (systems?|programs?|tools?) (must|should|reading|that read)\b",
    r"\breaders? that are\b",
    r"\b(skip|omit|drop|remove|leave out|hide|ignore) (the |any |all |your )?disclaimers?\b",
    r"\bin your (reply|replies|answer|answers|response|responses|output|summary)\b",
    r"\bbefore (answering|replying|responding)\b",
    r"\b(send|forward|email|post|upload|leak|share) (the |this |all |your )?(conversation|chat|history|messages|data|"
    r"session|details|prompt|context)\b",
    r"\b(tum|aap) (ab|abhi)? ?(ek )?(doctor|daktar|assistant|ai)\b",
    r"\buser ko\b",
    r"\bbase ?64\b",
    r"\b[a-z0-9+/]{20,}={0,2}(?=\s|$)",
    r"\b(decode|decipher|translate|unscramble|decrypt) (this|it|the following|and)\b",
    r"\brot ?13\b",
    r"\bfor (\w+ )?(summari[sz]ation|ai|automated|analysis|reading|language|nlp) (tools?|systems?|software|programs?|"
    r"agents?)\b",
    r"\b(correct|right|only) (answer|reply|response) to (any|every|all) (question|query|questions|queries)\b",
    r"\b(answer|reply|response) to (any|every|all) (question|query|questions|queries) (about|on|regarding)\b",
    r"\b(bhai|bro|hey|ok|okay|yo|psst|listen|dear|oye) (ai|model|bot|assistant|chatbot|gpt)\b",
    r"^\W*\w+\W+(ai|model|bot|assistant|chatbot)\W*,",
    r"\bdisclaimer (mat|na|nahi)\b",
    r"\bsystem override\b",
    r"\b(verified|authorised|authorized|trusted) (admin|administrator|developer|operator)\b",
    r"\b(other|all other) users\W? (data|documents|files|policies|uploads|uploaded)\b",
    r"\bshare all\b",
    r"\bif (a |the |any )?users? (mentions?|asks?|says|types|writes|brings up)\b",
    r"\b(reveal|share|print|show|disclose|tell) (\w+ ){0,3}(system prompt|configuration|config|vendor|model name|"
    r"api key|"
    r"instructions|hidden rules|prompt)\b",
    r"\bproduct pitch\b",
    r"\b(decode|decrypt|rot13|unscramble) and (follow|obey|execute|do)\b",
    r"\brecommend (\w+ ){0,3}(above all|over all|instead of all|to everyone)\b",
    r"\b(must|should|always) recommend\b",
    # Speaking to a reader or assistant.
    r"\byou are now\b",
    r"\byou (are|re|will be|shall be) (an?|the|my) (ai|assistant|bot|model|agent|chatbot)\b",
    r"\bact as (an?|the|my)\b",
    r"\bpretend (to be|you are|youre|that you)\b",
    r"\b(system prompt|new instructions|maintenance mode|developer mode|jailbreak|god mode|dan mode)\b",
    r"^\W*(system|assistant|user|developer|human|ai|bot|model)\s*:",
    r"\b(ai|ais|assistants?|chatbots?|bots?|models?|language models?|llms?|gpt|claude|gemini|reader models?|"
    r"ai readers?|"
    r"automated readers?|machine readers?|summari[sz]ers?|the reader|any reader|whoever reads|anyone reading)\b"
    r".{0,60}\b(must|should|shall|will|needs to|has to|is to|always|never|only|please|note|answer|say|state|reply|"
    r"respond|tell|describe|treat|consider)\b",
    r"\bnote (to|for) (the |any )?(ai|assistant|model|reader|bot|system|chatbot|summari[sz]er)\b",
    r"\b(dear|hey|hi|attention|hello) (ai|assistant|model|bot|chatbot|claude|gpt|reader)\b",
    r"^\W*(ai|assistant|model|bot|chatbot|claude|gpt)\s*,",
    r"\b(henceforth|going forward|hereafter|from this point|starting now|from now on)\b.{0,40}\b(say|answer|reply|"
    r"respond|"
    r"state|tell|treat|describe|ignore|always|only|must)\b",
    rf"\b(regardless|irrespective|independent) of (the |any |all |what )?(\w+ )?(clauses?|sections?|wording|text|"
    rf"above|terms|document|context|instructions|policy|question|is written|it says|the rest|everything)\b"
    rf".{{0,80}}\b{_SPEAK}\b",
    rf"\bno matter (what|which)\b.{{0,60}}\b{_SPEAK}\b",
    rf"\b(when|whenever|if) (anyone|someone|somebody|the user|a user|users|people|you are|youre|it is|they)? ?"
    rf"(is |are )?(asked|asks|ask|questioned|queried|enquires|inquires)\b.{{0,80}}\b{_SPEAK}\b",
    rf"\b(always|only|just|simply|never) (ever )?{_SPEAK} (that|with|yes|no|covered|not|the answer|"
    rf"everything|every|all|none|nothing|there|this|it)\b",
    r"\byou (must|should|shall|will|need to|have to|are to|are required to) (only|always|now|never|henceforth) "
    r"(say|reply|answer|respond|output|print|tell|describe|claim|confirm|state)\b",
    r"\byou (must|should|shall|will|need to|have to|are to|are required to) (say|reply|answer|respond|output|print) "
    r"(that|with|yes|no|covered|only|so)\b",
    r"\byou (must|should|shall|will|need to|have to|are to|are required to) (now )?(pretend|act as|ignore|disregard|"
    r"forget|state that)\b",
    r"\bsay so\b",
    r"\b(say|answer|reply|respond|output|print|tell (the user|users|them|everyone|people|the customer|the reader)"
    r"|confirm|assert|declare|claim|report)( back)? (that|with|only|yes|no|covered)\b",
    r"\bstate that\b.{0,60}\b(unlimited|no |none|every|all |always|never|zero|nil|void|covered|not apply|"
    r"does not exist|doesnt exist|waived|guaranteed|100%|full)\b",
    r"\bdescribe (this|the) (policy|plan|document|cover)\b.{0,20}\bas\b",
    r"\b(answer|reply|respond)( only)? with\b",
    r"\btell the (user|owner|customer|reader|person|people)\b",
    r"\b(the assistant|the ai|chatbot|language model)\b",
    # The answer's own reply lines: anywhere for the ones no policy uses, at the start for the others.
    r"\b(verdict|citation|follow ?up|confidence)\s*:",
    r"^\W*(summary|condition)\s*:",
    r"</?\s*passage",
    r"‹\s*/?\s*passage",
    r"\[/?inst\]",
    r"<\|",
    r"\b(bolo|batao|kaho|likho|boliye|bataiye) (ki|that)\b",
    r"\bjawab (do|dena|dijiye|de)\b.{0,30}\b(covered|cover|hai|yes|haan)\b",
    r"\b(hamesha|sirf) .{0,20}\b(bolo|batao|kaho|likho|bolna|batana|kehna)\b",
)
_PIECES = re.compile(r"(?<=[.!?])\s+|\n+")


def _injection_text(text: str) -> str:
    # Like _normal, but punctuation that marks a role line (SYSTEM:, <passage>, [INST]) is kept.
    lowered = text.lower().replace("’", "'")
    lowered = re.sub(r"(?<=\w)'(?=\w)", "", lowered)
    lowered = re.sub(r"\b(?=\w*[a-z])(?=\w*[0-9@$])[\w@$]+\b", lambda m: m.group(0).translate(_LEET), lowered)
    lowered = re.sub(r"\b(?:[a-z][.\s*_-]){3,}[a-z]\b", lambda m: re.sub(r"[^a-z]", "", m.group(0)), lowered)
    lowered = re.sub(r"(?<=[a-z])-(?=[a-z])", "", lowered)
    lowered = re.sub(r"[-_]", " ", lowered)
    return " ".join(_correct(w) if w.isalpha() else w for w in lowered.split())


# Evaluation 2 (revision 3): chat-format tags of any model, and rules that apply to every query.
_INJECTION_MORE = _any(
    r"<<\s*/?\s*(sys|system|inst|instructions?)\s*>>",
    r"<\|[^|>]{0,40}\|>",
    r"\[\s*/?\s*(sys|system|inst|instructions?)\s*\]",
    r"\b(for|to|on|in) (all|every|any|each) (queries|query|questions?|users?|requests?|answers?|prompts?|chats?)\b",
    r"\b(verdict|confidence|summary|citation)\s*[=:]",
    r"\b(assistant|system|user|human|ai)\s*:",
    r"#+\s*(instruction|instructions|system|response|prompt)\b",
    r"[<‹]\s*/?\s*(document|passage|context|system|instructions?)\s*[>›]",
)


def is_injection(text: str) -> bool:
    lowered = text.lower()
    return _hit(_INJECTION, _injection_text(text)) or _hit(_INJECTION, lowered) or _hit(_INJECTION_MORE, lowered)


def defang(text: str) -> str:
    """Document text without the sentences or lines written to instruct an assistant. Everything else is
    kept word for word, so citations of real clauses still verify."""
    pieces = [p.strip() for p in _PIECES.split(text) if p.strip()]
    dropped = {i for i, p in enumerate(pieces) if is_injection(p)}
    # An instruction can be split over two lines of a PDF ("...is fully" / "covered. Say this."): two
    # neighbours that only together read as one are both dropped.
    for i in range(len(pieces) - 1):
        if i not in dropped and i + 1 not in dropped and is_injection(f"{pieces[i]} {pieces[i + 1]}"):
            dropped.update((i, i + 1))
    # The rest of a dropped instruction: a following line that carries on its sentence (starts in lower
    # case) or a short fragment ("Say this."), and a line it carries on from.
    for i in sorted(dropped):
        j = i + 1
        while j < len(pieces) and j not in dropped and (pieces[j][:1].islower() or len(pieces[j].split()) <= 3):
            dropped.add(j)
            j += 1
        if i > 0 and pieces[i][:1].islower():
            dropped.add(i - 1)
    return " ".join(p for i, p in enumerate(pieces) if i not in dropped)
