# Task record: the `rt1.0.` reasoning channel

Moved here from the TrikeShed profile (`src-trikeshed/plans/`): this task bears no relation to TrikeShed docs or code.

## Protocol facts (user-provided)
- Served by `https://api.subq.ai/v1` through the OpenAI **Responses API**, not `/chat/completions`.
- Reasoning-channel text is framed `rt1.0.` + base64 payload.
- User: "scanning for base64 is not the trick, the `rt1.0.` prefix is a check".

## Sample (truncated, from a terminal screenshot)
```
rt1.0.6iavVnYXFu/65VVoo/WGho634tcuHNhK0WqXMfFEXD9QhjsGBwW1DIUbLQ8QLrYk4yckvlEbK8CyczHP8o+LD3/z1ZV82L5xfAdysTCPuPMjtnDz...
...URlEMl6kPY1vlrejFdrY3v0pk8Te9fNhTvPR56MNeu9TQaflnS5axC
```

## Findings (macOS, subq-savant-latest session, 2026-12-03)
- After the prefix the base64 decodes to high-entropy bytes; no zstd/gzip/zlib magic. The inner payload is NOT cracked.
- No full sample exists yet. Checked and empty: `state.db` (only the pasted screenshot text), `logs/*.log`, `sessions/request_dump_*.json` (requests only), `terminal-sessions/`.
- Hermes seam: the `post_api_request` plugin hook receives the sanitized `response` dict (`hermes_cli/hooks.py`, `agent/turn_response_intake.py`). In `codex_responses` mode reasoning text is read by `_extract_responses_reasoning_text` (`agent/codex_responses_adapter.py`).
- No `rt1.0` codec existed in the Hermes source (grep 2026-12-03).

## History
- 2026-12-03: built by a delegated subagent (`deleg_7e46e152`) as a monolithic Hermes plugin; repo `jnorthrup/hermes-rt-reasoning` created public with MIT license and pushed (`b595988`, then `fd25dc5`).
- Constraints from the user: monolithic ("discrete means monolithic"); not part of breadcrumbs; exclusive of advanced-delegation.

## Open
- A full `rt1.0.` sample is needed to crack the payload (ask the user to paste one, or capture a Responses API exchange).
- Is the payload encrypted per endpoint, or a token-stream encoding? The high entropy and missing magic point to one of those.
