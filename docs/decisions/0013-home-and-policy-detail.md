# 0013: Home and policy detail screens (feature 1.14)

Status: accepted. Reversible choices made while building 1.14.

- **Data.** Both screens read the existing APIs only: `GET /policies` (one page of 20; a session holds
  at most 3), `GET /policies/{id}`, `GET /policies/{id}/summary` and `GET /documents`. Every policy query
  sits under the `['policies']` key. While a screen is open it follows the status stream (ADR 0011); when
  any document's status changes, `['policies']` is invalidated, so a card turns Ready and the summary
  appears without a reload (the old content stays, with the slim refetching bar). A 4xx is not retried
  (a 404 is an unknown policy or another session's, shown as "We couldn't find this policy"); a 5xx is
  retried twice and then shows the error with Retry.
- **Home.** The heading stays "Home" (it names the screen in the navigation and the tab title); the
  greeting opens the line under it. The Ask bar takes a question and a policy chip (All policies, or one
  ready policy) and opens `/ask?q=…&policy=…`; Ask fills the question in, and the policy is used by the
  Ask screen (1.17). Three suggested questions show while the bar has focus. Recent questions and the
  "Recent conversations" list need conversations (1.16) and join then. There is no sample policy in the
  MVP, so the empty state has no "Try a sample policy" link.
- **Policy cards.** Initials (of the insurer, else the plan), plan name (else the policy's own name),
  insurer, sum insured, days until renewal and a status: Ready, Processing, Couldn't read, or Needs
  review when any summary field needs review. Only ready policies' summaries are fetched.
- **Heads-up strip.** Computed in the browser from the summary card (`features/policy/fields.ts`):
  renewal within 60 days (or ended), and an initial, pre-existing or specific disease waiting period
  ending within 90 days, counted from the start of the policy period, soonest first. Only fields that
  don't need review give a heads-up (no false comfort or alarm). Each item has a Source.
- **Sources.** Until the document viewer (1.18), a key number's "Source" opens a popover with the page,
  section, clause and the exact quote the value was read from; 1.18 will open the viewer at that clause.
  A field read from the preamble has no clause, so the popover names its section.
- **Needs review.** The value gets a dotted underline (partial colour) and a visible "Needs review"
  label with an icon, which is also the tile's accessible description; a missing value reads "Not
  found". Never colour alone.
- **Detail tabs.** Overview (the key numbers), Coverage (cover numbers and sub-limits), Exclusions (the
  top exclusions, searchable; the extractor keeps only their headings, not a categorised list), Waiting
  periods (with the date each ends) and Documents (the policy's documents with live status and Retry).
  The tab is in the URL (`?tab=`). Arrow keys, Home and End move between tabs; Enter or Space opens one.
  The indicator slides with `transform` and the panel cross-fades with `opacity`.
- **Header.** Plan name, insurer, policy period, and "Named “…”" when the user's name differs from the
  plan. The overflow menu has Rename (1–120 characters, checked as on the server) and Delete (confirmed;
  goes to the library). There is no version selector or Replace: a policy has one document version in
  the MVP.
- **Bundle.** Home, policy detail, the library and Ask are lazy route chunks; the first app route is
  162.1 KB of its 170 KB budget.
