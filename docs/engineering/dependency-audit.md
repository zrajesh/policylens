# Dependency audit

CI's `audit` job runs `npm audit --audit-level=high` on the frontend and `pip-audit` on the locked
Python dependencies (`uv export --frozen`). A known vulnerability fails CI.

## Ignored advisories

An advisory is ignored only when no fixed version exists and the affected code isn't reachable from
PolicyLens. Each entry is reviewed again whenever its package is upgraded.

| Advisory | Package | Why it is ignored | Added |
|---|---|---|---|
| CVE-2026-137940 | pillow 13.0.0 (pulled in by llama-index-core) | No fixed version published. PolicyLens never opens images with Pillow: uploads are PDFs parsed by pypdf or the parser provider. Remove the ignore as soon as a fix ships. | 2026-12-26 |

## Fixed

- 2026-12-26: pypdf 6.21.4 had CVE-2026-150312; upgraded to 7.x (`pypdf>=7.2.0`).
