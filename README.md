# hermes-rt-reasoning

A monolithic Hermes plugin that decodes the subq.ai `rt1.0.` reasoning-channel framing.

## Protocol facts (what is known)

- The subq.ai endpoint (`https://api.subq.ai/v1`, OpenAI **Responses API**) returns reasoning text on a channel framed as the literal prefix `rt1.0.` followed by a base64 payload.
- The prefix is the thing to check. Scanning for base64 alone is not the way to find frames.
- Sample seen on screen (truncated, not a full capture):

  ```
  rt1.0.6iavVnYXFu/65VVoo/WGho634tcuHNhK0WqXMfFEXD9QhjsGBwW1DIUbLQ8QLrYk4yckvlEbK8CyczHP8o+LD3/z1ZV82L5xfAdysTCPuPMjtnDz...URlEMl6kPY1vlrejFdrY3v0pk8Te9fNhTvPR56MNeu9TQaflnS5axC
  ```

## Limits (read this)

**The inner payload format is NOT cracked.** After the prefix, the base64 decodes to high-entropy bytes with no zstd, gzip, zlib, deflate, bz2 or lzma magic. No full sample exists yet.

What the plugin does:
- Parses the `rt1.0.` framing (`is_channel`, `parse`).
- Base64-decodes the payload, trying the standard alphabet then urlsafe, restoring padding and trimming one trailing char when length mod 4 is 1 (likely truncation).
- Best-effort peels recognised containers (gzip, zlib, raw deflate, bz2, lzma/xz, zstd if a zstd module is available), up to 3 layers.
- If the result is UTF-8 text, renders it. Otherwise renders a hexdump with length and Shannon entropy. The raw base64 payload is always printed so it can be copied out.

Nothing here claims the inner format is decoded. Treat any hexdump output as "not yet understood".

## Commands and hooks

- `/rt <blob-or-base64>`: decode a pasted blob (an `rt1.0.` frame or bare base64) and print the rendering.
- `post_api_request` hook: scans the sanitized `response` payload (and a raw `assistant_message.content`, if present) for text starting with `rt1.0.`, decodes it, and appends the rendering to `<profile home>/rt-reasoning/decode.log`. It never raises.

The hook's `response` kwarg is a sanitized dict built by Hermes (`model`, `upstream_provider`, `finish_reason`, `assistant_message{role,content,tool_calls}`, `usage`), not the raw SDK object.

## Install

```sh
hermes plugins install jnorthrup/hermes-rt-reasoning
# or, from a clone:
ln -s "$PWD" ~/.hermes/profiles/<profile>/plugins/hermes-rt-reasoning
```

## Layout

- `plugin.yaml`: manifest.
- `__init__.py`: `register(ctx)`, the `/rt` handler, the hook.
- `rt_decoder.py`: pure decoding functions (no I/O, no network).
- `tests/test_rt_decoder.py`: `unittest` suite, no network.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

## License

MIT. See `LICENSE`.
