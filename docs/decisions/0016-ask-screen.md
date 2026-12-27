# 0016: Ask screen (feature 1.17)

Status: accepted. Reversible choices made while building 1.17.

- **One screen, two addresses.** `/ask` is a new conversation and `/ask/$conversationId` a saved one; both
  render `AskScreen`. The first question at `/ask` starts the conversation (`POST /conversations`, with the
  policy chosen in the composer's policy chip) and streams there; once its answer is complete the screen
  moves to the conversation's address (replace), with the answer already in the history cache. An
  emergency answer waits for the banner to be dismissed before moving.
- **History is one list.** The history (`GET /conversations/{id}/messages`, every page, oldest first) is
  cached with no staleness; each completed answer is added to it, so a reload or Retry is what reads it
  again. Questions asked on the screen are live turns (streaming, lost, failed, stopped) until they are
  complete.
- **Stream client.** `fetch` with the SSE frame parser from processing status (1.11). A stream that ends,
  errors or is silent for 45 s before its `answer` event is "Connection lost." with Retry; an `error`
  event shows the server's message with Retry. Retry asks the same question again (the server stores
  the question again: the earlier one stays in the history unanswered and shows as such).
- **Home Ask bar.** A question arriving as `?q=` is asked at once and dropped from the address.
- **Announcements.** The transcript is a `log` with `aria-live="off"`; a separate polite region outside
  the conversation announces "Verdict. Summary." once per completed answer.
- **Verdict reveal** is a CSS scale and fade (0.96 to 1), not a motion library, to stay within the app
  route budget. Citation cards open the viewer in 1.18.
