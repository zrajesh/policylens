# 0012: Streamed, cited answers (feature 1.15)

Status: accepted. Reversible choices made while building 1.15.

- **Endpoints.** `POST /api/v1/conversations` (`{policy_id?}` → 201 `{id, policy_id, title, created_at}`;
  404 for another session's policy) starts a conversation, about one policy or all of them; 1.16 adds
  listing and history. `POST /api/v1/conversations/{id}/messages` (`{question}`, 1–2000 characters)
  answers as server-sent events. Everything that can be refused (401, 404 for another session's or an
  unknown conversation, 422, 429 question limit) is refused before the stream starts, as a normal JSON
  error. The question is stored first.
- **Events.** `status` `{stage, sections}` (checking, rewriting, searching, writing, verifying; `writing`
  names the sections being read, for the status line), `token` `{text}` (the summary as the model
  writes it), one `answer` `{message_id, answer}` with the verified contract of PRD 7.3, then `done`
  `{message_id, ttft_ms, total_ms}`. A provider failure ends the stream with `error` `{code, message}`
  and stores no answer. The `answer` event is the truth: if verification downgrades the answer, its
  summary replaces what was streamed.
- **Time to first token** is measured from the moment the request is handled to the first summary
  token, sent in `done`, logged ("answer streamed": ttft_ms, total_ms, verdict, counts; never the question
  or answer) and stored (`messages.latency_ms` = total, `answer_json.ttft_ms`).
- **Reply format.** The model writes `VERDICT:`, `SUMMARY:`, `CONDITION: type | text`, `CITATION: n |
  quote`, `FOLLOWUP:` and `CONFIDENCE:` lines instead of JSON, so the summary can be streamed as it is
  written; unknown lines are ignored. Prompt versions `answer-v1` and `rewrite-v1`.
- **Retrieval.** Only the caller's ready documents, each at its current version, are searched: Qdrant
  filter `user_id` (and the conversation's policy) plus one `(document_id, version)` pair per ready
  document; the service drops any payload that isn't the caller's anyway. Top 8 passages, dense only
  (hybrid search and reranking are phase 2). With no ready document the answer is refused (unclear, no
  citations) without calling the model.
- **Prompt injection.** Passages go in `<passage>` tags as data; angle brackets inside them are
  replaced so a passage can't close its tag; the system prompt says to ignore instructions in them.
  The full guard is 1.19, as is the safety check, which is a pass-through stage until then.
- **Verification.** A citation is kept only if its quote (12+ characters) appears, ignoring case and
  whitespace, in the passage it names; its document, page (the chunk's first page), section and clause
  (the clause the quote sits in) come from that passage, never from the model. A covered, partially
  covered or not covered verdict without a kept citation becomes unclear ("I couldn't find a clear
  answer in your policy. Here are the closest clauses.", confidence at most 0.3). An unclear answer
  cites the two closest passages, quoted word for word. So every answer that isn't a refusal has a
  citation whose quote is in its chunk.
- **Follow-ups** are rewritten into a standalone question by the model, using the conversation's last
  three questions; if that takes over 4 s or fails, the question is used as asked.
- **Simulator.** The simulated LLM answers the answer prompt from the passage sharing most words with
  the question, quoting its best sentence exactly and taking the verdict from its section, and says
  unclear when no passage shares a word that matters. It rewrites a vague follow-up by joining it to
  the last question.
