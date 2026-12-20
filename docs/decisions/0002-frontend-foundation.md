# 0002: Frontend foundation choices

Status: accepted (feature 0.4)

- **Routing:** TanStack Router with code-based routes (`src/app/router.tsx`), not the file-based
  plugin. Fewer build-time moving parts; routes can move to lazy files as the app grows. Reversible.
- **Theme:** preference is `system`, `light` or `dark`, stored in `localStorage` under
  `policylens.theme` (a per-device convenience, not account data). `public/theme-init.js` applies a
  pinned theme before first paint; with no pin, CSS follows `prefers-color-scheme`. The switch is a
  Radix radio group labelled "Theme". Moves to the settings screen with 1.21.
- **Fonts:** Inter variable, self-hosted through `@fontsource-variable/inter` with unicode-range
  subsets, so only the Latin files are fetched for English pages. Inter Display is not yet used.
- **Test environment:** jsdom 28 is pinned. Vitest 5.1 cannot read jsdom 31 Blobs, so
  multipart uploads failed under MSW. Revisit when Vitest supports the newer jsdom.
- **Bundle budget:** `npm run build` ends with `scripts/check-bundle-budget.mjs`, which fails when the
  gzip size of the entry chunk and its static imports is over 170 KB. Lazy chunks are excluded.
