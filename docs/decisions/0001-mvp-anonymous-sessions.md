# 0001: MVP without accounts, using anonymous sessions

Date: 2026-12-26 · Decided by: owner

## Decision
The first version ships without sign-in or sign-up so anyone can try it. Accounts (features 1.1 to 1.7)
move to v2.

## Why anonymous sessions instead of no isolation
Users upload health insurance documents. With no isolation, any visitor could read anyone's policy.
Each browser therefore gets an anonymous session (httpOnly cookie, token stored hashed) and every
resource is scoped to it server-side, exactly as it would be to a user account. This keeps the
backend-axiom rule "authorize every action on the specific resource" intact.

## Consequences
- Data is tied to one browser; clearing cookies loses access. The UI says so.
- Anonymous data is deleted after 7 days; per-session and per-IP limits cap cost and abuse.
- When accounts arrive in v2, a session's data can be claimed by the account that signs in on it.
