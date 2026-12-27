# 0010: Policy summary extraction (feature 1.13)

Status: accepted. Reversible choices made while building 1.13.

- **When.** The summary card is read during ingestion (0009), from the same structure the chunks come
  from, and stored before the document is marked `ready`, so a ready policy always has its card. A
  failure to store it fails the reading like any indexing failure (`index_failed`, retryable).
- **How.** `services/summary.py` is deterministic and rule-based: it reads the policy sentence by
  sentence (with its page, section, clause and the clause's own heading) and applies one finder per
  field (labelled lines such as `Insurer:` in the preamble; amounts in rupees, lakh or crore; percents;
  days, months or years; dates). It needs no provider key, so it works the same on simulators. An LLM
  extraction pass for real-world wordings is left for later: it would sit behind the LLM adapter and
  must keep the same output (value, citation, confidence), with every citation checked against the
  clauses it was given.
- **Fields.** The 14 of PRD F3, in card order: insurer, plan name, policy period (`YYYY-MM-DD/YYYY-MM-DD`),
  sum insured and deductible (rupees, 0 when there is none), co-pay (percent, 0 when none), room-rent
  limit (text), initial waiting period (days), pre-existing and specific-disease waiting periods
  (months), restoration benefit and no-claim bonus (text), key sub-limits (`Name: rupees`, sorted) and
  top exclusions (the first five exclusion headings).
- **Confidence.** 0.9 for a value read once from a plain statement, 0.6 for a guess (the plan name taken
  from the title line), 0.5 when the same field is stated with two different values (the first is kept).
  The threshold is 0.75: below it, or with no value, a field is "needs review".
- **Citations.** Every value cites the document, page, section, clause (null in the preamble) and the
  sentence it was read from, cut at the page break so the quote is always on its page.
- **Storage and API.** Migration 0007 adds `policy_fields.section` and `.quote`; values are stored as
  JSON text. Fields are written per (policy, document version) and that version becomes the policy's
  `active_version`; a confident insurer and plan name also fill the policy's own columns.
  `GET /policies/{policy_id}/summary` returns `{policy_id, confidence_threshold, fields}` to the owner
  only (404 otherwise, the same as an unknown id); `fields` is empty until the document has been read.
- **Evaluation set.** `tests/summary_eval_set.py` writes synthetic wordings with varied phrasing (lakh
  or Indian or Western digit grouping, years or months, co-pay or co-payment, fields in different
  sections and orders) and the true value of every field. The acceptance test requires 90% on 40 of
  them, and 90% end to end through upload, the parser simulator and the API.
