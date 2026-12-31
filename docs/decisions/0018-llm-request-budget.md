# 0018: LLM request budget for a small provider quota

Status: accepted. Reversible. Made 2026-12-29, after the owner moved the LLM to Google Gemini (free tier)
and asked that the build not use the whole free tier.

## Context

The Gemini free tier for `gemini-3.8-flash` allows 5 requests a minute and 20 a day per project and model,
reset at midnight Pacific time. On 2026-12-29 the first attempt to measure the safety classifier spent the
day's 20 requests without one usable answer: the request-path budget gave a thinking model 2 s to its
first token, so every attempt timed out and was retried (each retry is a request), per-minute 429s were
retried, and 503 "high demand" replies came back too. The old measurement script also counted a failed
check as "caught", so its output looked perfect.

## Decision

- **A request ledger** (`adapters/providers/llm_quota.py`). Every LLM HTTP request, retries included,
  takes a slot first from a JSON ledger shared by every process through a file lock
  (`LLM_BUDGET_FILE`): at most `LLM_REQUESTS_PER_MINUTE` in any 60 s (the caller waits up to half an
  attempt's time for a slot) and `LLM_DAILY_REQUESTS` per provider day. With no slot the call fails at
  once and the caller fails closed, as for any provider failure. The ledger keeps counts and times only.
- **429s are read, not blindly retried.** A 429 naming a daily quota, or asking for more than 60 s, stops
  every request until the time it gives (or the next reset) and is not retried. A short one is retried
  once after its delay.
- **Thinking models.** `LLM_REASONING_EFFORT` is sent when set, and `LLM_THINKING_TOKENS` is added to every
  `max_tokens`, so thinking doesn't leave the classifier's short JSON reply cut off (unreadable, so
  withheld). The time to the first token is `LLM_FIRST_TOKEN_S`, separate from each attempt's wait for
  the response to start (`LLM_ATTEMPT_TIMEOUT_S`, 1.5 s, which keeps feature 0.3's rule of at most 2 s per
  request-path attempt and 3 retries). `SAFETY_TIMEOUT_S` bounds a whole classifier check.
- **Defaults by provider.** On Gemini: 18 a day (2 kept spare), 4 a minute, 25 s to the first token,
  safety checks 40 s, reasoning effort low, 2048 thinking tokens. On OpenAI nothing changes (no limits,
  2 s, 8 s). Every value can be set; 0 turns a limit off (for a paid tier).
- **Measuring on a budget** (`scripts/safety_eval_live.py`). The app ORs the rules and the classifier, so
  only the items the rules miss are sent; requests are grouped as the app groups them (one question per
  screen, up to 5 planted lines per screen, up to 8 answer items per judge); verdicts are cached, so a
  run stopped by `--budget` or the quota resumes the next day; a failed check is reported as unchecked.
  `--probe` spends one request to check the model works before anything else.

## Consequences

- With 18 requests a day the app answers about 5 questions a day on Gemini (screen, answer and judge are
  3 requests; a rewrite makes 4); after that, answers fail closed with "We couldn't check this answer
  for safety" until the reset. That is acceptable for building and evaluating the MVP, not for real use:
  a paid tier (set `LLM_DAILY_REQUESTS=0 LLM_REQUESTS_PER_MINUTE=0`) is needed before anyone else uses it.
- A Gemini answer may take up to 25 s to start, beyond the PRD's 2 s request-path target. This applies only
  while the LLM is a thinking model on the free tier; on OpenAI the 2 s budget is unchanged.
- If Gemini only sends response headers after it has finished thinking, 1.5 s per attempt is too short. The
  first probe shows this; the owner then decides whether to raise `LLM_ATTEMPT_TIMEOUT_S` (a departure
  from 0.3's rule for this provider) or choose a non-thinking model.

## Revision 1 (2026-12-31): 10 s per attempt on Gemini

The 2026-12-30 probe showed the case above: four attempts on `gemini-3.8-flash` each cut off at 1.5 s
with no response started. The owner approved a departure from feature 0.3's 2 s rule for Gemini on the
free tier: its default `LLM_ATTEMPT_TIMEOUT_S` is now 10 s (within `LLM_FIRST_TOKEN_S`, 25 s). On OpenAI
it stays 1.5 s, so 0.3's rule holds there. A paid tier or a non-thinking model should bring it back down.
