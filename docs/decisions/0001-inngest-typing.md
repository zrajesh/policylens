# 0001: Inngest workflows are type-checked loosely

Status: accepted

The Inngest SDK types event data as a broad union and its `step.run` typing rejects plain callables.
Strict mypy stays on for the whole `policylens` package; only `policylens.workflows` has five error
codes disabled. The workflow bodies are covered by tests instead. Revisit when the SDK typing improves.
