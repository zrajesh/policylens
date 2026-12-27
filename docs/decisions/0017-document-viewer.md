# 0017: Document viewer (feature 1.18)

Status: accepted. Reversible choices made while building 1.18.

- **File link.** `GET /api/v1/documents/{document_id}/file` (200 `{url, expires_at, filename, pages}`)
  returns a GET link to the session's own stored PDF, signed for 2 minutes (`LINK_TTL`), with
  `Cache-Control: no-store`. Only a `ready` document has one: another session's, an unknown and a
  not-ready document are all 404 with the same message, and an anonymous call is 401. The API never
  streams the file; the browser reads it straight from storage (R2, or the simulator at
  `/_sim/storage`, which now answers reads with `Cache-Control: private, no-store` and 404 for a deleted
  object). The signature covers method, key and expiry, so a link can't be bent to another key, a later
  expiry or a write. Like any presigned URL the link is a bearer credential for its 2 minutes; deleting
  the policy deletes the object, so an old link stops working.
- **Citation pages.** Chunks now store `page_breaks` (character offset in the chunk text where each page
  starts, ADR 0009's payload gains this field). A citation names the page its quote starts on, not the
  chunk's first page, which was wrong for a quarter to a third of citations on multi-page wordings. Chunks
  indexed before this change have no breaks and keep citing their first page; the viewer then finds the
  quote on the nearest page that has it. Breaks are dropped when the injection guard removed text from
  the chunk (offsets would no longer line up).
- **Finding the quote.** The backend reads text with pypdf, the viewer with pdf.js, so the two differ in
  spacing and line breaks. `textMatch.ts` compares both without whitespace, case-folded and NFKC
  normalised (curly quotes, dashes, soft hyphens, ligatures), searching the cited page and the next one
  (a quote may run across a page break). The matched characters are wrapped in `<mark>` inside pdf.js's
  own text-layer spans, so the highlight sits exactly on the drawn words and screen readers read it.
  The synthetic set (every topic of two 6-page wordings, about 70 citations) must open on the right page
  with the quote highlighted at least 95% of the time (e2e `viewer.spec.ts`; the API half, that the
  citation names the right page, is `tests/test_acceptance_1_18.py`).
- **Loading.** pdf.js and the viewer are one lazy chunk (`DocumentViewer`, about 134 KB gzip; the
  budget script now also checks it against 250 KB), fetched when a citation is first opened. pdf.js
  parses and draws in its web worker (a separate file). The whole file is read in one request
  (`disableRange`, `disableStream`), because the link is short-lived. A parsed document is kept for a
  minute after the viewer closes, so stepping through citations doesn't download it again.
- **Drawing.** Pages are laid out at their real size (fit to width, then zoom 50% to 300%); only pages
  within 1.5 screen heights of the visible part are drawn (canvas at up to 2x device pixels plus the
  text layer), and pages further away are released.
- **Layout.** Docked beside a conversation from 1440 px (the shell's panel, a complementary region;
  Escape closes it), a slide-over dialog from the right from 640 px, and a bottom sheet below that,
  opening at 50% height with a 95% snap (tap or drag the handle; dragging down from 50% closes it).
  Closing gives focus back to the citation or Source button that opened it. Moving to another screen
  closes the viewer.
- **Where it opens from.** Citation cards on Ask are buttons; previous and next citation walk every
  citation of the conversation, in order. A key number's or heads-up's Source popover on the policy
  screen has "Open in document".
- **Toolbar.** Page n of N (the page a third of the way down the view), zoom out and in, search within
  the document (every match highlighted, the current one outlined, with previous and next match),
  previous and next citation, and "Open original", which gets a fresh link and opens the PDF in a new
  tab.
- **Not done yet.** The thumbnail rail of UI_DESIGN.md 5.7 is left for after the MVP
  (docs/engineering/hardening.md).
