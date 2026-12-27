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
