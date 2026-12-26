# 0005: App shell and navigation

Status: accepted (feature 0.5)

- **Two layouts.** Public pages (landing, sign-in, sign-up, password reset, email verification,
  onboarding) use a plain header with the logo, theme toggle and "Sign in". Signed-in pages use the
  app shell. Both sit under one root that owns the skip link and route focus. The landing page moves
  to its own bundle with 1.21.
- **Breakpoints** follow UI_DESIGN.md 4.1. Tailwind's `xl` is set to 1440 px (its default is
  1280 px). Below 640 px: bottom tab bar, no sidebar. 640 to 1023 px: a 64 px rail that expands.
  From 1024 px: the full 256 px sidebar, which collapses to the rail. The expand or collapse choice
  is kept for the current breakpoint only and is not saved. The rail pushes the content aside rather
  than covering it, so nothing needs a focus trap. From 1440 px, conversations dock the document
  viewer beside the main column. Below that it opens as a slide-over or sheet (1.18).
- **Tabs.** Home, Ask, Policies, Tools and Me. Tools opens the claim readiness check, and the three
  tools link to each other. Me opens Settings and also covers Privacy. The tab bar slides away on
  scroll down and comes back on scroll up. With reduced motion it fades instead. It never hides while
  it holds focus.
- **Focus.** After every navigation to a new path, focus moves to the page's `h1`, which has
  `tabindex="-1"`. The first page load leaves focus alone, so the skip link stays the first Tab stop.
  Menus and the command palette don't pull focus back to their trigger when one of their links
  navigates. Escape returns focus to where it was.
- **Primitives.** The command palette (⌘K / Ctrl K, and the Search button) is a Radix Dialog holding
  a WAI-ARIA combobox. The user menu and the policy switcher are Radix Popovers. Icons come from
  `lucide-react`, imported one by one so unused icons are tree-shaken. Until their APIs exist, the
  palette lists pages and tools only, the policy switcher says there are no policies yet, and recent
  conversations shows "No conversations yet." Policies arrive with 1.8 and conversations with 1.16.
- **Placeholders.** Each screen not yet built shows its heading and a single line on its purpose. The
  feature that builds the screen replaces it. `/admin/*` is gated by role with the ops console (3.5).
