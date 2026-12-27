# 0014: Conversations (feature 1.16)

Status: accepted. Reversible choices made while building 1.16.

- **Endpoints.** `GET /conversations?policy_id=&cursor=&limit=` lists the session's conversations,
  newest first (`limit` 1 to 100, default 20): all of them, or only those about one policy. Filtering by
  a policy that isn't the session's (or isn't a canonical id) is the same 404 as an unknown policy.
  `GET /conversations/{id}` reads one; `GET /conversations/{id}/messages?cursor=&limit=` reads its
  history oldest first (default 50, at most 100 a page). Another session's conversation is the same 404,
  with the same message, as one that doesn't exist. `POST /conversations` (1.15) is unchanged.
- **Shape.** A conversation is `{id, policy_id, title, verdicts, created_at, updated_at}`. A message is
  `{id, role, content, answer, reply_to, created_at}`: for an answer, `answer` is the verified contract
  (PRD 7.3) stored when it was streamed, returned unchanged, so verdict, conditions and citations reload
  exactly as they were shown; `content` is its summary. Nothing else stored with an answer (the policies
  and passage count it drew on, timings) is returned. Answers from the older `/query` flow have no
  contract (`answer` null, the text in `content`).
- **Title.** The first question, whitespace collapsed and cut at a word to at most 80 characters (with
  "…"); null until a question is asked. Each question and stored answer moves `updated_at`.
- **Verdicts.** The verdicts of the latest five answers, oldest first, for the verdict chips on Home.
- **Order and cursor.** Keyset on `(created_at, id)`: descending for the list, ascending for the
  history, with the policies API's opaque cursor (ADR 0007), so pages neither repeat nor skip. The list
  is ordered by creation, not by last activity, so a conversation used while someone pages can't jump
  pages; `updated_at` is there for a client that wants to sort a page by activity.
- **Ports.** Reads go through a separate `ConversationHistory` port (the answer pipeline's
  `Conversations` port stays as it was); the Postgres repository implements both.
