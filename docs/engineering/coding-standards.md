# Coding standards

- Web frontend follows [frontend-axiom](https://github.com/zrajesh/frontend-axiom).
- Backend follows [backend-axiom](https://github.com/zrajesh/backend-axiom).
- Product requirements: [PRD](../PRD.md). Visual design: [UI design](../UI_DESIGN.md).
- Conflicts: security, then axiom rules, then project docs, then taste.
- Mutation score threshold on critical modules (auth, authorization, data access, retrieval,
  guardrails, deletion): 80% (mutmut for Python, Stryker for TypeScript).
- Tests use synthetic data only. Never real policies with personal data or real medical documents.
- Every external provider sits behind an adapter with a simulator used when its key is missing.
