# 0001: Inngest workflows are type-checked loosely

Status: accepted (revised in the 0.1 rework)

The Inngest SDK types event data as a broad union and its `step.run` typing rejects plain callables.
Strict mypy stays on for the whole `policylens` package; only `policylens.workflows` has five error
codes disabled.

To keep that loosely typed module small, `workflows.py` is glue only: each step calls `RagService`
or the prompt helpers in `policylens/services/rag.py`, which are fully typed and covered by
`tests/test_services.py`. Revisit when the SDK typing improves.
