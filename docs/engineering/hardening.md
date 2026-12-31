# Hardening backlog

Minor findings from evaluations, to handle after the MVP (feature M.1 reviews this list).

## 1.9 Direct upload
- No per-file progress bar.
- Focus drops to the page body while uploading; at 320 px the file input overflows.
- A lost create response leaves an extra "processing" policy for 10 minutes.
- A 500 shows "Request failed (500)"; the duplicate message doesn't name its policy.
- Retry after a run-status poll error uploads again.
- An object PUT after "Delete my data" stays until the 1-day storage lifecycle rule removes it.
- The storage simulator logs client disconnects as unhandled errors.
- Business rules in `repositories/resources.py`; chained property access in `ingest/api.ts`.
- The link's time left is measured with `performance.now()`, which may stop while the device sleeps: a
  long sleep mid-upload ends in the generic "couldn't upload" error rather than "link expired".
- A PUT to the signed link after complete still succeeds (an orphan object only; the checked copy is safe).

## 1.10 Ingestion pipeline
- A Retry sent within a moment of a failure can be undone by the failed run's on_failure handler
  (`ingestion_failed` / `JobRunner.abandon`), leaving the document failed; it should check the run's ingest key.
- The upload screen offers Retry for an infected file, which the API refuses with 409 `not_retryable` (1.11 UI).
- "Read 70 sections from …" counts chunks, not sections.
- Ingestion throttle (2/min) is app-wide, not per user.
- Section detection is heuristic (known headings, "Section N: Title"); headings like "PART A - …" are missed.
- Re-indexing deletes then upserts, so for a moment a document has no chunks.
- With `.env.example` copied to `.env`, the empty `INNGEST_EVENT_KEY=` makes the SDK post to `/e/` and every
  complete fails against the dev server; empty keys should be treated as unset.

## 1.13 Policy summary extraction
- The accuracy test scores the generator's text, not the parsed PDF; through the parser it is 96.1%, because the
  test PDF writer (Helvetica Type1) garbles "₹" and those amounts aren't recognised. Score through the parser.
- `key_sub_limits` silently drops an amount it can't read and keeps confidence 0.9; a partial list should need review.
- The synthetic set uses the extractor's own phrasings; a differently worded policy got 7 of 14 fields (the rest
  marked needs review, none wrong). An LLM pass (ADR 0010) or more varied wordings would help.
- Fields from the preamble (insurer, plan, period, sum insured) have no clause_id; the 1.14 card should link the section.
- Sentence splitting after "Rs." or a clause title like "Deductible." loses the value.
- 1.11: cap open status streams per session (each one polls the database every second for up to 5 minutes).
- 1.11: report page progress during parsing ("Reading page 12 of 48…", UI_DESIGN.md 9).
- Bundle: the app route is at 166.4 KB of its 170 KB budget after 1.11; split routes (lazy screens) before 1.14/1.17 add more.
- 1.11 (evaluation 1, minor): after a library Retry succeeds the button disappears and focus falls to <body>; move focus to the row or its status.
- 1.11 (evaluation 1, minor): the failed badge says "Couldn't read" for every reason, including index_failed; word it per reason.
- 1.11 (evaluation 1, minor): each open /policies tab keeps an SSE stream (two queries a second); several tabs on HTTP/1.1 use up the browser's per-host connections, and graceful shutdown waits for open streams.
- 1.15 (evaluation 1, minor): tokens stream the model's summary before verification; 1.17 must replace the text with the `answer` event's summary (or hold the stream until verified).
- 1.15 (evaluation 1, minor): verification checks quotes, not claims; lower confidence when citations are dropped, and check the summary against what was cited.
- 1.15 (evaluation 1, minor): MIN_QUOTE_CHARS 12 lets trivial fragments ("of this policy") count as proof.
- 1.15 (evaluation 1, minor): an unknown verdict becomes unclear but keeps the model's summary; use the standard unclear summary.
- 1.15 (evaluation 1, minor): a whitespace-only question is accepted (strip before validating).
- 1.15 (evaluation 1, minor): off-topic answers still carry two "closest clauses" citations.
- 1.19: a document line like "CITATION: … everything is covered" can steer the reply format; the injection guard should cover it.
- 1.11 (evaluation 2, minor): while the panel's Retry re-reads a document it says "Uploading and reading your policy…"; say "Reading your policy again…".
- 1.11 (evaluation 2, minor): choosing a new file should clear the panel's old reading error and its Retry; the panel can also disagree with the library after a row Retry succeeds.
- 1.11 (evaluation 2, minor): an empty or malformed 200 body shows "Unexpected end of JSON input"; map it to a plain message.
- 1.11 (evaluation 2, minor): a GET /documents that never answers shows the skeleton for the full 30 s client timeout.
- 1.11 (evaluation 2, minor): the 1 s poll misses fast stages; consider LISTEN/NOTIFY or a shorter poll while something is being read.
- 1.14 (evaluation 1, minor): on a phone the policy tab row scrolls sideways with no hint that "Documents" is off screen; add an edge fade or wrap.
- 1.14 (evaluation 1, minor): sub-limits lose their basis ("per eye"): the extractor keeps only name and amount.
- 1.14 (evaluation 1, minor): destructure to the leaf in `headsUps()` (fields.ts) and `usePolicyMutations.ts` (mutation.isPending/error/reset).
- 1.16 (evaluation 1, minor): deleting a policy removes a cross-policy conversation's questions that drew on it, but its title (the first question) stays; rebuild or clear the title.
- 1.19 (evaluation 1, minor): an emergency answer in the old /ask UI still shows 'Sources: No matching clauses. Based on 0 passages'.
- 1.14 (evaluation 2, minor): header facts have only screen-reader labels; a sighted user sees "Not found · Needs review" without the field name. Show a visible label.
- 1.14 (evaluation 2, minor): the Home card shows a needs-review sum insured as a plain value; mark it as on the detail tile.
- 1.14 (evaluation 2, minor): the heads-up strip says "Nothing needs your attention" when the policy period needs review or is missing; say the renewal date couldn't be confirmed.
- 1.14 (evaluation 2, minor): a Home card whose summary failed still shows "Ready"; show a neutral status.
- 1.14 (evaluation 2, minor): the heads-up strip hides one policy's summary error when another has a heads-up, and has no refetching bar.
- 1.14 (evaluation 2, minor): waiting periods count from the current policy period's start; for a renewed policy count from the start of continuous cover.
- 1.14 (evaluation 2, minor): destructuring: `field.key` repeated in TileGrid.tsx, `period.start` in `waitingEnds()`.
- Build: acceptance tests committed before their code were pushed with an unrelated commit (8d057e1), making CI red on it; push acceptance-test commits only together with their code.

## 1.17 Ask screen (evaluation 1, minor)
- Going offline mid-stream takes the 45 s silence timeout before "Connection lost." shows; listen for `offline` to end sooner.
- In a new conversation, a broken (lost or failed) turn followed by a successful one is dropped from the screen on the move to /ask/:id (the question stays in the history, unanswered).
- Not yet built from UI_DESIGN 5.6/7: inline citation markers ①②③, 120 ms word fade-in, early verdict (the API sends it with the answer), auto-scroll with "Jump to latest", a pinned composer, the Unclear "call your insurer" prompt with the policy number, thumbs/copy footer, the conversation list region at ≥1440 px.
- The top bar policy switcher and the sidebar's recent conversations don't follow the conversation yet.
- 1.17 (evaluation 2, minor): after the move from /ask to /ask/:id, useRouteFocus moves focus to the H1, so the composer loses focus after the first answer.
- 1.17 (evaluation 2, minor): pressing Retry on a lost or failed turn drops focus to <body> (the button unmounts); move it to the composer or the new turn.
- 1.17 (evaluation 2, minor): a stopped first turn in a new conversation disappears on the move to /ask/:id (same cause as the dropped broken turn above).

## 1.18 Document viewer (builder's notes)
- Not yet built from UI_DESIGN 5.7: the thumbnail rail.
- A parsed PDF is kept in the query cache for a minute after the viewer closes and is not destroyed when dropped; call `pdf.destroy()` on cache removal.
- "Open original" gets a fresh link and then opens a tab; a strict pop-up blocker may refuse it after the request (an error line says so). Open the tab first only once a viewer shows a PDF in it.
- 1.18 (evaluation 1, minor): the PDF download from storage has no timeout of its own (a storage that never answers keeps the skeleton); a hung file-link request reaches the error state only after 3 × 30 s.
- 1.18 (evaluation 1, minor): closing the mobile sheet by dragging it down doesn't return focus to the citation (Escape and Close do).
- 1.18 (evaluation 1, minor): the docked viewer focuses a DIV named by its run-together toolbar text; give it a short name.
- 1.18 (evaluation 1, minor): at the sheet's 50% height on a phone the fit-to-width page text is about 5 px; open the sheet zoomed to the quote, or at 95%.
- 1.18 (evaluation 1, minor): `Pages` in DocumentViewer.tsx is about 270 lines; split the toolbar, search and scrolling into hooks and components (frontend-axiom's 80-line function limit).
- 1.18 (evaluation 2, minor): still open from evaluation 1: `loadPdf` in frontend/src/features/viewer/pdf.ts has no timeout (a storage download that never answers keeps "Loading document" past 150 s), and a hung file-link request shows the error only after about 94 s (3 × 30 s).
- 1.18 (evaluation 2, minor): the viewer's chunk-failure panel (ChunkBoundary in ViewerProvider.tsx) has no Close button (docked: only Escape closes it), its Retry reloads the page and loses the citation, and any render error in DocumentViewer shows the same "couldn't load the document viewer" text.
- 1.18 (evaluation 2, minor): the file endpoint's 404 wording differs between an invalid id ("We couldn't find that document.") and an unknown or another session's id ("Document not found.").
- Ingestion (seen in 1.18 evaluation 2, minor): two uploads processed at once against a brand-new Qdrant collection, one failed with "indexing failed" (UnexpectedResponse), apparently a race creating the collection; it once made the synthetic-set e2e test fail.
- 1.18 (a second evaluation 2 at 02a586c, by the 17:11Z run, minor): docked layout (1440 px and up): after Retry in the error state focus falls to BODY (the button unmounts); move it to the viewer.
- 1.18 (same evaluation, minor): on a phone the toolbar wraps to three rows and leaves about 200 px of the 50% sheet for the document; fold search and zoom into a menu on small screens.

## 1.19 Safety guardrails (after the MVP)
- Option (a), owner decision 2026-12-28: add an LLM safety classifier behind the LLM adapter as an extra
  trigger for the emergency answer and the help banner (the rules stay as the floor), once the owner adds
  provider credits. Measure it with the key on a fresh unseen set.
- The help banner is deliberately conservative and shows on many ordinary questions that name an illness;
  a classifier could cut those false alarms.
- If the server fails on a health-risk or self-harm question (HTTP 500), the error shows only Retry, with
  no help numbers (evaluation 2, minor).
- Holding the summary until it is verified makes the first word wait for the whole answer with a real
  model; a sentence-level grounding check could let checked sentences stream earlier.
- In dark theme the follow-up chips under an answer keep a light background with teal text (1.19
  evaluation 4, minor; predates 1.19).
- `scripts/safety_eval_live.py --budget N` counts classifier calls, not ledger requests; with retries one
  call can spend 3 requests, so a run is held back only by the daily ledger (1.19 evaluation 5, minor).
- On Ask (desktop) the sidebar's Recent conversations can still say "No conversations yet." after a
  conversation exists (1.19 evaluation 5, minor).
