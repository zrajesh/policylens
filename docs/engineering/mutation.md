# Mutation testing

The coding standards ask for a mutation score of at least 80% on the critical modules. Python uses
mutmut (dev dependency, configured under `[tool.mutmut]` in `pyproject.toml`).

    ./scripts/services.sh                       # Postgres, Qdrant and the rest: some selected tests need them
    uv run mutmut run --max-children 4          # about 12 minutes for the modules below (1,950 mutants)
    uv run mutmut results                       # survivors; `uv run mutmut show <name>` shows one
    rm -rf mutants                              # the working copy (gitignored)

- `only_mutate` lists the critical modules: session scoping, retrieval filtering and guardrails.
- The test selection is the tests that own those modules: unit tests, the scoping, session and vector
  integration tests, and the fast 1.19 acceptance tests. The slow whole-app 1.19 sets
  (`test_acceptance_1_19.py`, `test_regressions_1_19.py`) are left out: with them a run takes over 12 hours.
- `test_every_search_call_in_the_app_passes_user_id` is deselected under mutmut only: it reads the
  source, and mutmut's working copy holds the mutated calls on purpose. It runs in the normal suite.
- Memoised guard helpers (`safety._correct`, `help_banner._is_key`) start each test with an empty cache
  under mutmut (tests/conftest.py); otherwise workers forked from a warm process never run their mutants.

## Results, 2026-12-29 (at the commit that adds this file)

| Module | Killed | Survived | No tests | Score |
|---|---|---|---|---|
| domain/answers.py | 504 | 108 | 0 | 82.4% |
| domain/help_banner.py | 119 | 8 | 0 | 93.7% |
| domain/safety.py | 413 | 62 | 9 | 85.3% |
| domain/safety_judge.py | 223 | 32 | 0 | 87.5% |
| repositories/sessions.py | 92 | 4 | 0 | 95.8% |
| repositories/vectors.py | 131 | 16 | 0 | 89.1% |
| services/safety_classifier.py | 101 | 0 | 0 | 100% |
| services/sessions.py | 103 | 25 | 0 | 80.5% |
| **All** | **1686** | **255** | **9** | **86.5%** |

Timeouts count as killed. Gaps found and closed by tests before these numbers: the owner filter's
`document_id` condition, deleting one document's vectors (only that owner's), sweeping in bounded batches
and counting every failed purge, what a failed safety check logs (operation and reason, no user text),
the classifier's token caps and temperature, and the typo distance behind the help banner.

Most survivors left are log wording, prompt text (the prompts are pinned by version, not by every word)
and the simulator's replies. `services/sessions.py` is closest to the line: its survivors are mostly
the sweep's log fields and default arguments. M.1 reruns this and reviews the survivors.
