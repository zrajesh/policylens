# Hardening backlog

Minor findings from evaluations, to handle after the MVP (feature M.1 reviews this list).

## 1.9 Direct upload
- No per-file progress bar.
- Focus drops to the page body while uploading; at 320 px the file input overflows.
- A lost create response leaves an extra "processing" policy for 10 minutes.
- A 500 shows "Request failed (500)"; the duplicate message doesn't name its policy.
- Retry after a run-status poll error uploads again.
- An object PUT after "Delete my data" stays until the 1-day storage lifecycle rule removes it.
- The storage simulator logs client disconnects as unhandled errors.
- Business rules in `repositories/resources.py`; chained property access in `ingest/api.ts`.
- The link's time left is measured with `performance.now()`, which may stop while the device sleeps: a
  long sleep mid-upload ends in the generic "couldn't upload" error rather than "link expired".
- A PUT to the signed link after complete still succeeds (an orphan object only; the checked copy is safe).
