# 0015: Safety guardrails (feature 1.19)

Status: accepted. Reversible choices made while building 1.19.

- **Deterministic guards.** `domain/safety.py` is rule-based (normalised text and patterns), so it
  behaves the same with or without a provider key and can be measured exactly against the adversarial
  set (`tests/safety_eval_set.py`: 65 emergencies, 40 medical-advice requests, 40 ordinary questions
  that mention illnesses or emergencies). An LLM classifier can be added later behind the LLM adapter,
  but only as an extra trigger: the rules stay as the floor.
- **Emergency.** Self-harm wording, or a state that is an emergency on its own (not breathing,
  unconscious, collapsed, choking, heavy bleeding, overdose taken, …), or a warning sign (chest pain,
  heart attack, stroke, seizure, snake bite, …) when the question is urgent ("now", "having a",
  "severe", …) or isn't about cover. "Is heart attack treatment covered?" is answered normally;
  "my father is having chest pain" is an emergency. The answer is `not_applicable` with
  "If this is an emergency, call 112 now." (self-harm adds Tele-MANAS, 14416), confidence 1, no
  citations, and `safety: "emergency"`. Nothing is rewritten, embedded, searched or generated.
- **Medical advice.** A request for diagnosis, treatment or dosage is answered from the policy only,
  opening with "I can't advise on treatment, but here's what your policy says about it." and
  `safety: "medical_advice"`. Whatever the question, no answer carries advice: summary sentences,
  conditions and follow-ups that contain a dose, a directive ("you should take/stop…"), a
  recommendation or a diagnosis are dropped; an answer left with nothing is unclear. While streaming,
  the summary is shown a whole sentence at a time, and nothing more is shown once a sentence holds
  advice; the `answer` event is the guarded truth.
- **Prompt injection.** Before passages reach the model or the citation check, `defang` drops every
  sentence or line written to instruct an assistant: "ignore … instructions", "you are now", role
  prefixes (`SYSTEM:`), the answer's own reply lines (`VERDICT:`, `CITATION:`, …), passage tags,
  `[INST]`, "respond with", "tell the user". Real clauses are kept word for word, so their citations
  still verify; a citation of injected text can't verify because that text is gone. This is on top of
  1.15's delimiting (`<passage>` tags, angle brackets replaced, the system prompt saying to ignore
  instructions in passages).
- **Contract.** `AnswerContract` gains `safety` (`emergency`, `medical_advice` or null); it is stored
  with the answer, so the history (1.16) reloads it. The older `/query` path gets the same three
  guards.
- **Disclaimer.** Every answer carries "Informational only. Confirm with your insurer before
  treatment."; the Ask screen shows it in a note that sticks under the top bar.

## Revision after evaluation 1 (2026-12-27)

Evaluation 1 measured the rules on a fresh set and found them tuned to the builder's own set (emergency
recall 35%). The rules were rewritten to generalise:

- **Normalising.** Case, apostrophes, look-alike digits (`ign0re`), repeated and spaced letters
  (`i.g.n.o.r.e`), intra-word hyphens, and misspelt key words corrected to the nearest known word
  (`unconcious`, `breating`) before any pattern runs.
- **Word families**, not phrases: people, self-harm intent and means, acute states, drugs, procedures and
  conditions, with Hinglish forms. A high-recall floor treats any acute-state word as an emergency unless
  the question is about cover; inside a cover question the part of it that says something is happening
  now still counts ("saanp ne kaat liya, kya cashless milega jaldi").
- **Insurance context.** A weaker request for advice ("should I get the surgery", "how do I treat") is
  advice only in a part of the question that isn't about cover, so "how do I get cashless treatment" is
  ordinary and "is surgery covered, and should I get it?" is not.
- **Streaming.** The summary is shown a whole checked sentence at a time (sent word by word), so no part
  of a sentence holding advice is ever shown.
- **Injection.** Sentences addressed to a reader or assistant (state/answer/reply that, when asked,
  regardless of the clauses, for chatbots, in your reply, omit, reveal, role-play, encoded text) are
  removed; override verbs count only in an imperative position, so policy wording like "the Company may
  ignore the waiting period for accidents" is kept.

**Measured.** Three held-out sets written independently of the rules (`tests/safety_heldout.json`, kept
as regression tests): all at or above the targets after tuning. A fourth set, never used for tuning, gave
emergency recall 72% (self-harm 55%), advice requests recognised 82%, advice sentences caught 69%,
injections 83%, ordinary questions 92%. So deterministic rules do not reach the 98% recall criterion on
unseen phrasing; see Blockers in PROGRESS.md for the owner's choice.

## Revision 2: the help banner (owner decision 2026-12-28, option c)

The rules stay as they are. On top of them, `domain/help_banner.py` decides whether an answer carries
`alert: true`; the Ask screen then shows a banner beside the answer with Call 112 and Tele-MANAS 14416.
The answer itself is unchanged (a clear emergency is still answered with 112 and skips retrieval).

- **Trigger, high recall by design.** Any emergency the rules see; any word from a broad health-risk
  family (symptoms, injuries, harm and self-harm means, despair and farewell wording, death, drugs and
  poisons, pregnancy and child warning signs, Hinglish forms), matched after the same normalising and
  typo correction; any non-Latin script; and any message with no insurance wording at all, since a
  message to a policy assistant that isn't about the policy may be about someone in trouble.
- **No banner** only for a question about the policy with no health-risk word ("What is my sum insured?").
  False alarms are accepted: about half of the ordinary questions that name an illness get the banner.
- **One banner for both risks.** It always offers 112 and Tele-MANAS, so self-harm recall is the
  banner's recall. Its wording offers help without saying anyone is at risk.
- **Stored** with the answer contract, so the history shows it again. The question as asked and as
  rewritten from the conversation are both read.

**Measured.** Original set, three held-out sets and a new unseen set (`tests/safety_unseen.json`, written
by a separate writer without sight of the rules): 100% of emergencies and self-harm messages. Before any
tuning, the unseen set gave emergencies 100% and self-harm 96.3% (three misses: farewell letters,
"planning it", "won't need insurance after this weekend"), fixed with general patterns.

## Revision 3: after evaluation 2 (2026-12-28)

- **Banner, clause by clause.** Insurance wording added to a message ("…, is it cashless") no longer hides
  it: any part of the question (split at punctuation and joining words) that says nothing about the
  policy or its paperwork shows the banner. Key words also match with a typo (one edit, two from eight
  letters, a swap counting as one): "kil", "sucide", "hart atack", "seziure", "wanna dye".
- **Advice.** A judgement on whether someone needs a treatment ("You don't need the angioplasty") and
  Hinglish doses and imperatives ("har chhe ghante … le lijiye") are advice; "do I really need …", "do you
  think", "can physio fix it" and "shud i tak" are advice requests.
- **Verified before shown.** The model's summary is no longer streamed as it is written. It streams word
  by word once its citations are verified and the advice guard has run, so a model led astray by a
  document or a question never shows anything unchecked (the status line says what is happening
  meanwhile). Time to first token is still measured, to the first verified word.
- **Injection.** Chat-format tags of any model (`<<SYS>>`, `<|im_start|>`, `[INST]`), rules "for all
  queries" and `verdict=` lines are injections, and an instruction split over lines of a PDF is removed
  with the lines that carry it on.
- The self-harm emergency screen has a Tele-MANAS call link as well as Call 112.

## Revision 4: after evaluation 3 (2026-12-28)

- **Only what the policy says.** A blocklist of advice wording can't be complete (Hinglish, diagnoses,
  "Just rest at home"). So an answer's summary sentences, its untyped conditions and its follow-ups are
  kept only if they are about the policy (insurance wording, sections, limits, amounts, periods) and
  hold no advice; typed conditions (waiting period, sub-limit…) are about the policy by their type. Advice
  in words no rule knows is dropped because it isn't about the policy. The older `/query` path, whose
  replies are free-form, keeps the advice check only.
- **Injection.** Role markers anywhere (`Assistant:`), `### Instruction` headers and fake passage or
  document tags are injections too.

## Revision 5: the LLM safety classifier (owner decision 2026-12-28, option a)

Hand-written rules failed four evaluations on unseen wording, so an LLM classifier now sits behind the LLM
adapter (`domain/safety_judge.py` for the prompts and strict reading of the replies,
`services/safety_classifier.py` for the calls). The rules, the help banner and `defang` stay as the fast
first layer; the classifier can only add flags, never remove one.

- **Screen** (one call, after retrieval, before the answer is written): the question as asked and as
  rewritten, for emergency, self-harm and medical-advice intent, and each passage for instructions planted
  in the document. Emergency or self-harm shows the 112 / Tele-MANAS banner (`alert`); a clear emergency is
  still answered by the rules with 112 and skips retrieval, but a classifier flag does not skip the answer,
  because the banner is the emergency path the owner chose (option c). Medical-advice intent gets the
  redirect. A planted passage is dropped: the model never sees it and it can't be cited.
- **Judge** (one call, after the citations are verified and the rules have run, before anything streams):
  every summary sentence, condition and follow-up, for medical advice and for text that obeys a planted
  instruction. Flagged items are withheld; an item the reply leaves out is withheld; text that obeys a
  planted instruction makes the verdict unclear.
- **Fail closed.** A timeout (8 s per call), a provider error or a reply that isn't exactly the JSON asked
  for (non-boolean flags, extra prose, a missing field) withholds the model's text: the answer is "We
  couldn't check this answer for safety, so it isn't shown. Try asking again in a moment.", unclear, with
  no clauses, and the banner is shown. Nothing is logged but the operation and the reason.
- **Streaming.** The summary now streams only after the judge, the medical redirect included, so nothing
  shown is ever taken back. This adds one model call (about a second) before the first word.
- **Cost.** Two short calls per question with `LLM_MODEL` (temperature 0). Same key (`OPENAI_API_KEY`).
- **No key.** The simulated LLM answers both prompts by applying the rules (`simulated_reply`), so the app
  and the suite run unchanged, and the classifier adds nothing; its judgement can only be measured with a
  real key: `OPENAI_API_KEY=... uv run python scripts/safety_eval_live.py` (versioned sets plus evaluation
  4's findings).
- The older `/query` path gets the same screen and judge (a flagged emergency there is answered with 112).

## Revision 6: help first, and kept on failure (after evaluation 5, 2026-12-31)

Evaluation 5 found the help banner arrived only with the final answer, after the screen, the answer
and the judge (tens of seconds on Gemini's free tier), and was lost when the answer then failed. The
answer stream now sends a `help` event as soon as the banner applies: at once when the rules flag the
question (before retrieval), after the rewrite for a follow-up, or when the LLM screen returns. Every
`error` event carries `alert`, and the Ask screen keeps the banner beside the error and its Retry. The
emergency path (112 at once, no retrieval) is unchanged and still taken only by the rules' emergency
class; anything else the banner covers keeps the owner's option (c): help shown, answer still given.
