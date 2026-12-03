"""hermes-rt-reasoning: decode the subq.ai ``rt1.0.`` reasoning channel.

Registers:
* ``/rt <blob-or-base64>``: decode a pasted blob and print the rendered result.
* a ``post_api_request`` hook: scan the response for text starting with ``rt1.0.``, decode it, and
  append the rendering to ``<profile home>/rt-reasoning/decode.log``. The hook never raises.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Iterable

from .rt_decoder import PREFIX, decode, is_channel, render

logger = logging.getLogger(__name__)

LOG_SUBDIR = "rt-reasoning"
LOG_NAME = "decode.log"


def _profile_home() -> Path:
    """The active Hermes profile home (``HERMES_HOME``), falling back to ``~/.hermes``."""
    try:
        from hermes_constants import get_hermes_home  # type: ignore
        return Path(get_hermes_home())
    except Exception:
        env = os.environ.get("HERMES_HOME")
        return Path(env) if env else Path.home() / ".hermes"


def log_path() -> Path:
    return _profile_home() / LOG_SUBDIR / LOG_NAME


def _iter_strings(value: Any, depth: int = 0) -> Iterable[str]:
    """Every string inside a (sanitized) hook payload value, depth-limited."""
    if depth > 8:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item, depth + 1)
    elif hasattr(value, "content") and not isinstance(value, (bytes, bytearray)):
        # Raw assistant_message objects carry ``content`` as an attribute.
        yield from _iter_strings(getattr(value, "content", None), depth + 1)


def find_channel_texts(hook_kwargs: dict) -> list:
    """``rt1.0.`` texts found in the ``post_api_request`` kwargs (response + assistant_message)."""
    found = []
    for key in ("response", "assistant_message"):
        for text in _iter_strings(hook_kwargs.get(key)):
            if is_channel(text):
                found.append(text)
    return found


def handle_slash(raw_args: str) -> str:
    """``/rt`` handler: decode the pasted blob and return the rendering."""
    blob = (raw_args or "").strip()
    if not blob:
        return f"usage: /rt <blob-or-base64>  (frame starts with {PREFIX})"
    return render(decode(blob))


def on_post_api_request(**kwargs: Any) -> None:
    """``post_api_request`` hook. Never raises."""
    try:
        texts = find_channel_texts(kwargs)
        if not texts:
            return
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        with path.open("a", encoding="utf-8") as fh:
            for text in texts:
                fh.write(f"=== {stamp} session={kwargs.get('session_id', '')} "
                         f"model={kwargs.get('model', '')}\n")
                fh.write(render(decode(text)) + "\n\n")
    except Exception as exc:  # hooks must never take the agent down
        logger.debug("rt-reasoning hook suppressed error: %s", exc)


def register(ctx) -> None:
    ctx.register_command(
        "rt",
        handle_slash,
        description="Decode an rt1.0. reasoning blob (or bare base64) and print the result",
        args_hint="<blob-or-base64>",
    )
    ctx.register_hook("post_api_request", on_post_api_request)
