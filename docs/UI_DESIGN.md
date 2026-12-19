# PolicyLens — UI Design Document

| | |
|---|---|
| **Status** | Draft v1.0 |
| **Last updated** | December 2026 |
| **Related** | [Product requirements](PRD.md) · [README](../README.md) |

---

## 1. Design principles

1. **Calm under stress.** People often open PolicyLens from a hospital corridor. The interface is quiet, uncluttered and never alarming without a reason.
2. **Show the source.** Every claim is one tap away from the clause that backs it. Trust comes from being able to verify, not from confident wording.
3. **Answer first, details on demand.** The verdict and one-line summary come first. Conditions, limits and citations unfold below it.
4. **Honest uncertainty.** "Unclear" is a first-class verdict with its own design, not an error state.
5. **Fast and fluid.** Every interaction responds within 100 ms, even when the AI takes seconds. Motion explains what's happening; it never decorates.
6. **Accessible by default.** WCAG 2.2 AA, full keyboard support, screen-reader-friendly streaming, and color is never the only signal.

## 2. Brand and voice

- **Personality:** a knowledgeable friend who has read your policy carefully. Plain, precise, kind.
- **Voice rules:**
  - Plain words: "waiting period", not "moratorium clause" (show the legal term in the citation).
  - Specific: "Covered up to ₹40,000 per eye" beats "Covered with limits".
  - No false comfort: never "Don't worry, you're covered!".
  - Always say what to do next.
- **Logo concept:** a lens or magnifier shape formed by a document's folded corner. Monochrome, works at 16 px.

## 3. Design tokens

All tokens are CSS variables, with Tailwind configured to use them. Light and dark themes switch by swapping variables, so no component has theme-specific styles.

### 3.1 Color

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#F7F8FA` | `#0B0F14` | App background |
| `--surface` | `#FFFFFF` | `#121821` | Cards, panels |
| `--surface-raised` | `#FFFFFF` | `#18202B` | Popovers, dialogs |
| `--border` | `#E3E7ED` | `#243040` | Dividers, inputs |
| `--text` | `#0F1720` | `#E8EDF3` | Primary text |
| `--text-muted` | `#5B6675` | `#93A0B0` | Secondary text |
| `--primary` | `#0E7C74` | `#2BB3A6` | Brand teal: actions, focus, links |
| `--primary-soft` | `#E3F4F2` | `#0F2E2C` | Selected states, highlights |
| `--focus-ring` | `#0E7C74` at 40% | `#2BB3A6` at 50% | 3 px focus outline |

**Verdict colors.** Each one is always paired with an icon and a label, never color alone:

| Verdict | Color (light / dark) | Icon | Label |
|---|---|---|---|
| Covered | `#15803D` / `#4ADE80` | check-circle | Covered |
| Partially covered | `#B45309` / `#FBBF24` | circle-half | Partially covered |
| Not covered | `#B91C1C` / `#F87171` | x-circle | Not covered |
| Unclear | `#475569` / `#A3B1C2` | help-circle | Unclear: check with insurer |
| Emergency banner | `#991B1B` background, white text | siren | Call 112 now |

All text and icon pairs meet 4.5:1 contrast (3:1 for large text and icons), checked in both themes.

### 3.2 Typography

| Role | Font | Size / line height | Weight |
|---|---|---|---|
| Display | Inter Display | 36 / 44 | 650 |
| H1 | Inter | 28 / 36 | 650 |
| H2 | Inter | 22 / 30 | 600 |
| H3 | Inter | 18 / 26 | 600 |
| Body | Inter | 16 / 26 | 400 |
| Small | Inter | 14 / 22 | 400 |
| Caption | Inter | 12 / 18 | 500 |
| Numbers | Inter with `font-variant-numeric: tabular-nums` | inherit | 500–600 |
| Hindi | Noto Sans Devanagari | +1 px size, +4 px line height | matched |

Fonts are self-hosted, subset, `font-display: swap`, with the Latin subset preloaded.

### 3.3 Spacing, radius, elevation

- **Spacing scale (4 px base):** 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
- **Radius:** `sm` 6 px (inputs, chips), `md` 10 px (buttons, cards), `lg` 16 px (panels, dialogs), `full` (avatars, pills).
- **Elevation:** three levels only. `1` a hairline border plus a 1 px shadow (cards), `2` a soft 8 px shadow (popovers, sticky bars), `3` a 24 px shadow plus a dimmed backdrop (dialogs, sheets). In dark mode, elevation comes from lighter surfaces rather than shadows.

### 3.4 Motion

| Token | Duration | Easing | Use |
|---|---|---|---|
| `--motion-instant` | 100 ms | `cubic-bezier(0.2, 0, 0, 1)` | Hover, press, toggles |
| `--motion-quick` | 180 ms | `cubic-bezier(0.2, 0, 0, 1)` | Dropdowns, tooltips, chips |
| `--motion-standard` | 260 ms | `cubic-bezier(0.2, 0, 0, 1)` | Panels, cards, accordions |
| `--motion-emphasis` | 380 ms | spring (stiffness 380, damping 34) | Verdict reveal, sheets, route transitions |
| `--motion-exit` | 140 ms | `cubic-bezier(0.4, 0, 1, 1)` | Anything leaving (exits are faster than entries) |

**Rules:**
- Only `transform` and `opacity` are animated. Never width, height, top or left (use FLIP or layout animations instead).
- No animation blocks input. The user can always type, click or scroll while something animates.
- `prefers-reduced-motion`: all movement becomes a 100 ms opacity fade, and the skeleton shimmer stops.
- Stagger lists by 30 ms per item, capped at 8 items.

## 4. Layout and navigation

### 4.1 Breakpoints

| Name | Width | Layout |
|---|---|---|
| `sm` | < 640 px | Single column, bottom tab bar, sheets for secondary content |
| `md` | 640–1023 px | Single column, collapsible side rail |
| `lg` | 1024–1439 px | Sidebar + main, document viewer as a slide-over |
| `xl` | ≥ 1440 px | Sidebar + main + document viewer side by side |

### 4.2 App shell
- **Sidebar (desktop):** logo, "Ask" button, Policies, Conversations (recent five), Claim tools, Privacy, and the user menu at the bottom. It collapses to a 64 px icon rail.
- **Bottom tab bar (mobile):** Home · Ask · Policies · Tools · Me. The tab bar hides on scroll down and returns on scroll up.
- **Top bar:** policy switcher (which policy you're asking about), search, theme toggle.
- **Command palette (`⌘K` / `Ctrl K`):** ask a question, jump to a policy, open a conversation, run a tool.

### 4.3 Information architecture

```
/                       Marketing landing (separate bundle)
/login                  Sign in (email + password, or Google)
/signup                 Create account
/forgot-password        Request a reset link
/reset-password         Set a new password (from the emailed link)
/verify-email           Email verification landing
/onboarding             Consent → first upload → processing → summary
/home                   Dashboard
/policies               Policy library
/policies/:id           Policy detail (Overview · Coverage · Exclusions · Waiting periods · Documents)
/ask                    New conversation
/ask/:conversationId    Conversation + document viewer
/tools/claim            Claim readiness checker
/tools/bill             Bill vs. policy check
/tools/compare          Compare policies
/privacy                Privacy center
/settings               Profile, language, theme, notifications
/admin/*                Internal ops console (role-gated)
```

## 5. Screens

Every data surface has **five states**:
- **Loading:** a skeleton in the final layout.
- **Data.**
- **Empty:** a visually distinct illustration with a call to action, never a blank list.
- **Error:** a plain message plus a Retry button.
- **Refetching:** the old content stays visible with a subtle progress bar, never blanked out.

### 5.1 Landing page
- **Hero:** "Understand your health insurance in seconds." The subline says to upload a policy and ask anything, with answers that cite the exact clause. Primary CTA "Check my policy"; secondary "See an example".
- **Interactive demo:** a sample policy and three pre-filled questions. Clicking one plays a recorded streaming answer with a verdict reveal and a citation highlight. No signup needed.
- **How it works:** three steps (Upload → Ask → Verify), each with a small looping animation.
- **Trust section:** "Your data stays in India", "Encrypted", "Delete anytime", "Not medical advice". No fake testimonials or logos.
- **Performance:** a separate bundle of ≤ 100 KB compressed JS, statically rendered, with an image as the LCP element.

### 5.2 Sign in, sign up and password reset
- **Layout:** centered card (max 400 px) on a soft gradient background with the logo above. On desktop, a quiet panel beside it shows one rotating example question and verdict, so the screen sells the product while staying light.
- **Sign in:** "Continue with Google" first (full-width, the most common choice), then an "or" divider, then email and password fields and a "Sign in" button. "Forgot password?" sits on the right above the password field. "New here? Create an account" is at the bottom.
- **Sign up:** name, email and password, with a live password-strength meter (four segments that fill and change color, plus text: "Too short", "Weak", "Good", "Strong") and the rule shown under the field ("At least 10 characters"). A known-breached password shows: "This password has appeared in a data breach. Choose another." Consent checkbox, then "Create account".
- **Password field:** show and hide toggle (eye icon with an accessible label), a Caps Lock warning, `autocomplete="current-password"` or `"new-password"` so password managers work, and paste always allowed.
- **Errors:** inline under the field and never clear what the user typed. Sign-in failures always say "Email or password is incorrect", never which one. After repeated failures: "Too many attempts. Try again in 5 minutes", with a live countdown.
- **Submitting:** the button keeps its width and shows a spinner; fields are disabled, not hidden. Success transitions straight into the app with a cross-fade.
- **Verify email:** after sign-up, a "Check your inbox" screen with the email address, an "Open Gmail" shortcut when the domain is Gmail, and "Resend link" with a 60-second cooldown. The user can look around the app but can't upload until verified; a slim banner says so.
- **Forgot password:** one email field, then the same message whether or not the account exists: "If an account exists for this email, we've sent a reset link." The reset page has new password + strength meter, and on success says "Password updated. You've been signed out of other devices."
- **Passkeys (P1):** "Sign in with a passkey" button under Google, and a prompt to add a passkey after the first sign-in.

### 5.3 Onboarding
1. **Consent:** short plain-language bullets about what's stored, where, for how long, and who can see it. A checkbox, then Continue. A link opens the full privacy policy.
2. **Upload:** a large drop zone with "Drop your policy PDF or browse". It accepts several files and explains the document types (wording, schedule, endorsement) with a small "What's this?" popover. Files upload straight to storage, so each one shows its own real progress bar and can be cancelled.
3. **Processing:** a vertical stepper (Uploaded → Reading pages → Finding sections → Extracting key numbers → Ready). Each step checks off with a quick tick. Page thumbnails fill in as they're parsed. If it takes longer than 20 seconds, a note says "Large policy, about a minute left" and offers "We'll email you when it's ready".
4. **Summary reveal:** the policy summary card animates in field by field (30 ms stagger). Below it are three suggested questions based on the policy.

### 5.4 Home (dashboard)
- **Greeting** and the **Ask bar**: a large input with a policy chip. Focusing it shows recent and suggested questions.
- **Policy cards:** insurer logo placeholder (initials), plan name, sum insured, days until renewal, and status (Ready, Processing, Needs review).
- **Heads-up strip:** time-based insights such as "Your pre-existing disease waiting period ends in 43 days" or "Renewal in 12 days". Each item cites its clause.
- **Recent conversations:** the five most recent, with title, verdict chips and a relative time.
- **Empty state:** an illustration of a document with a lens and "Add your first policy", plus a "Try a sample policy" link.

### 5.5 Policy detail
- **Header:** plan name, insurer, policy period, version selector, overflow menu (rename, replace, delete).
- **Summary card:** a grid of key numbers (sum insured, co-pay, room rent, deductible, waiting periods, restoration, no-claim bonus). Each number has a small "source" link that opens the viewer at the clause. Low-confidence fields show a dotted underline and a "Needs review" tooltip.
- **Tabs:** Overview · Coverage · Exclusions · Waiting periods · Documents. The tab indicator slides between tabs, and content cross-fades.
- **Exclusions tab:** searchable list grouped by category (permanent, waiting-period, specific conditions), each with a plain-language summary and the original clause text.

### 5.6 Ask (the core experience)

**Desktop (≥ 1440 px):** three regions. Conversation list (collapsible) | conversation | document viewer.
**Tablet and laptop:** conversation fills the main area, and the viewer slides over from the right when a citation is clicked.
**Mobile:** the conversation is full screen, and the viewer opens as a draggable bottom sheet with 50% and 95% snap points.

**Composer:**
- Auto-growing textarea. Enter sends, Shift+Enter adds a new line.
- Policy chip on the left; attach (bill or document) and voice input (P2) on the right.
- Sending is optimistic: the question appears instantly, and the composer clears and stays focused.

**Answer anatomy (top to bottom):**
1. **Status line while working:** "Reading your Exclusions and Waiting periods…", reflecting the real pipeline stages and fading between them. Shown until the first token arrives.
2. **Verdict badge:** reveals with a spring (scale 0.96 → 1, opacity 0 → 1) as soon as the verdict streams in, before the body text.
3. **Summary:** streamed text. New words fade in over 120 ms to avoid flicker. Inline citation markers ①②③ appear as their claims finish.
4. **Conditions and limits:** a compact list with icons for waiting period ⏳, sub-limit ₹, co-pay %, and pre-auth 📝.
5. **Citations:** cards showing document name, page, section and a two-line quote. Hovering a card highlights its marker in the text, and clicking opens the viewer.
6. **Footer:** follow-up chips, thumbs up or down, copy, and "Report a problem".
7. **Disclaimer:** one quiet line, "Informational only. Confirm with your insurer before treatment."

**Special answer states:**
- **Unclear:** a slate verdict with "I couldn't find a clear answer in your policy". It shows the closest clauses found, and suggests calling the insurer with the policy number pre-filled for copying.
- **Medical-advice redirect:** a gentle card, "I can't advise on treatment, but here's what your policy says about it…", with insurance information only.
- **Emergency:** a full-width red banner pinned above the conversation: "If this is an emergency, call 112 now." It has a Call button on mobile. No other content shows until the user dismisses it.
- **Stream interrupted:** the partial answer stays visible with an inline "Connection lost, Retry" control that resumes the request.

### 5.7 Document viewer
- pdf.js renders in a web worker, page by page and virtualized. Thumbnails sit in a left rail.
- **Citation highlight:** the page scrolls smoothly into view, the quoted text gets a teal highlight that pulses once (opacity 0.6 → 0.25 over 600 ms), and it stays softly highlighted.
- Toolbar: page n of N, zoom, search within the document, previous and next citation, open the original.
- Lazy-loaded as its own chunk (heavy tooling route, ≤ 250 KB).

### 5.8 Claim readiness checker (P1)
- A four-step wizard in a centered card: Treatment → Planned or emergency → Hospital → Dates. Progress dots sit at the top. Steps slide horizontally (direction-aware), and Back keeps what was entered.
- **Result:** a checklist with checkboxes the user can tick off (saved), a risk flags section (amber and red cards with citations), a timeline ("Inform the insurer within 24 hours of admission"), and "Download as PDF".

### 5.9 Bill vs. policy check (P1)
- Upload a bill or take a photo (mobile camera capture).
- **Result:** a virtualized table of line items with item, amount, status chip (Likely payable / Likely not payable / Check) and reason. Clicking a row expands it to show the citation.
- **Sticky summary at the top:** total billed, estimated payable range, estimated out-of-pocket range, and an "Estimate only" label.
- Filter chips for status, and sort by amount.

### 5.10 Compare policies (P1)
- Choose two or three policies. Columns are policies and rows are fields, grouped (Limits, Waiting periods, Exclusions, Extras).
- The row header sticks on horizontal scroll. A "Show differences only" toggle collapses identical rows with a layout animation.
- The better value in each row gets a subtle teal tint and a "Better" label (not color alone). Every cell links to its source clause.

### 5.11 Privacy center
- **What we store:** cards for documents, conversations and extracted data, each with counts, size and the retention date.
- Retention selector (30, 90 or 365 days) with an inline confirmation.
- **Export my data:** starts a job and shows progress, then a download link that expires.
- **Delete my account:** a danger zone. The confirmation dialog requires typing "delete", then shows a purge-progress screen with a final confirmation.

### 5.12 Settings
- Profile, language (English or Hindi, applied instantly without a reload), theme (System, Light, Dark), notification preferences, active sessions with "Sign out other devices".

### 5.13 Ops console (internal, P1)
- Evaluation runs (metric trend sparklines, pass or fail per run), review queue (flagged answers with retrieved context and a verdict editor), prompt and model version flags, cost per day.
- Dense, keyboard-first table layouts. Same tokens, compact spacing.

## 6. Component library

| Component | Notes |
|---|---|
| Button | Primary, secondary, ghost, danger. Sizes sm, md, lg. Loading state keeps its width and swaps the label for a spinner. Press scales to 0.98 |
| Input / Textarea | Floating hint text, inline validation on blur, character counter near the limit |
| Password input | Show and hide toggle, Caps Lock warning, strength meter variant for sign-up, password-manager friendly |
| Social button | "Continue with Google" with the official mark, loading state, full width |
| Verdict badge | Icon + label + color, three sizes, animated entrance |
| Citation marker | Superscript number pill. Shows the quote on hover or focus |
| Citation card | Document, page, section, two-line quote, "Open" action |
| Answer block | Composes the verdict, streamed summary, conditions, citations and footer |
| Policy card | Summary of one policy with status, used on Home and in the library |
| Key-number tile | Label, value (tabular numbers), unit, source link, confidence state |
| Stepper | Vertical (processing) and horizontal (wizard) |
| Drop zone | Drag highlight, multi-file, per-file progress and errors |
| Data table | Virtualized, sticky header, expandable rows, keyboard navigation |
| Sheet / Dialog / Popover / Tooltip / Tabs / Menu | Radix primitives with PolicyLens styles |
| Toast | Bottom center on mobile, bottom right on desktop. Auto-dismiss after 5 s, pauses on hover, has an Undo action where reversible |
| Skeleton | Matches final layout dimensions exactly. Shimmer at 1.2 s, off with reduced motion |
| Empty state | Illustration, title, one-line explanation, primary action |
| Error state | Plain message, Retry, optional "Details" disclosure with a request ID for support |
| Banner | Info, warning, emergency |

## 7. Smoothness and performance

**Interaction feel**
- Optimistic updates for sending messages, renaming, retention changes and feedback.
- Hover or focus intent prefetches routes and data (TanStack Router + Query).
- Route transitions use the View Transitions API (cross-fade plus shared-element for policy cards → policy detail), falling back to an instant switch.
- Scroll position is restored on back navigation. The conversation auto-scrolls while streaming unless the user has scrolled up, in which case a "Jump to latest" pill appears.
- Input never blocks: heavy work (PDF rendering, large table sorting, markdown parsing) runs in web workers or is deferred with `startTransition`.

**Budgets**

| Metric | Budget |
|---|---|
| Landing page JS | ≤ 100 KB compressed |
| App route JS | ≤ 170 KB compressed |
| Document viewer chunk | ≤ 250 KB compressed, lazy-loaded |
| LCP | ≤ 2.5 s (p75, field) |
| INP | ≤ 200 ms (p75, field) |
| CLS | ≤ 0.1 (p75, field) |
| Animation frame rate | 60 fps on a mid-range Android phone |

Performance is measured on a mid-range Android phone over Fast 3G with 4× CPU throttling, not on a laptop. Budgets are enforced in CI.

**Techniques**
- Code-split by route. pdf.js, the compare table and the ops console are lazy-loaded.
- Skeletons and fixed media dimensions keep CLS near zero.
- Lists longer than about 1,000 rows are virtualized.
- Images: AVIF or WebP, responsive `srcset`, lazy below the fold.
- Streaming text is rendered in batched animation frames (not on every token) to keep INP low.

## 8. Accessibility

- WCAG 2.2 AA throughout. Automated axe checks in CI plus manual screen-reader passes (VoiceOver, TalkBack, NVDA) before each release.
- Everything works by keyboard, with a visible 3 px focus ring. Focus is trapped in dialogs and sheets and returned on close.
- **Streaming answers:** an `aria-live="polite"` region announces the verdict and summary once complete, not every token. A "Stop generating" button is reachable by keyboard.
- Verdicts always carry text labels. Charts and tints have text equivalents.
- Touch targets are at least 44 × 44 px. Text can scale to 200% without loss of content.
- Hindi content sets `lang="hi"` for correct pronunciation by screen readers.

## 9. Microcopy

| Situation | Copy |
|---|---|
| Empty policy library | "No policies yet. Add your policy PDF and ask anything about it." |
| Processing | "Reading page 12 of 48…" |
| Processing failed | "We couldn't read this file. It may be scanned at low quality. Try a clearer copy." |
| Unclear answer | "I couldn't find a clear answer in your policy. Here are the closest clauses." |
| Medical redirect | "I can't advise on treatment, but here's what your policy says about it." |
| Emergency | "If this is an emergency, call 112 now." |
| Delete confirmation | "This permanently deletes your policies, conversations and extracted data. This can't be undone." |
| Disclaimer | "Informational only. Confirm with your insurer before treatment." |

## 10. Design handoff

- Tokens live in one file (`frontend/src/styles/tokens.css`) and are mirrored in the Figma variables collection, one source of truth with no hard-coded values in components.
- Each component gets a states story (default, hover, focus, disabled, loading, error) for review.
- Before release, every screen is checked for the five data states, both themes, all four breakpoints, reduced motion and Hindi text expansion.
