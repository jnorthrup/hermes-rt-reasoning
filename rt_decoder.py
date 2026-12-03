"""Decoder for the subq.ai ``rt1.0.`` reasoning-channel framing.

Pure functions, no I/O, no network. What is known and what is not:

* Known: the channel text starts with the literal prefix ``rt1.0.`` followed by a base64 payload.
* Not known: the format of the bytes inside the payload. ``decode_payload`` only *tries* common
  containers (gzip, zlib, raw deflate, bz2, lzma, zstd) and otherwise reports a hexdump with an
  entropy note. Nothing here claims the inner format is solved.
"""

from __future__ import annotations

import base64
import binascii
import bz2
import gzip
import lzma
import math
import re
import zlib
from collections import Counter
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

PREFIX = "rt1.0."
VERSION = "1.0"
MAX_LAYERS = 3  # how many nested containers to peel before giving up

_PAYLOAD_RE = re.compile(r"[A-Za-z0-9+/=_-]+")
_B64_FULL_RE = re.compile(r"[A-Za-z0-9+/=_-]+")
_ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


@dataclass(frozen=True)
class RtEnvelope:
    """A parsed ``rt1.0.`` frame. ``raw_bytes`` is the base64-decoded payload."""

    version: str
    payload_b64: str
    raw_bytes: bytes


@dataclass
class DecodeResult:
    """``kind`` is ``"text"`` (UTF-8 render), ``"hex"`` (binary hexdump) or ``"error"``.

    Exactly one of ``text``/``hex`` is set for text/hex. ``payload_b64`` is always kept so the
    raw blob can be copied out.
    """

    kind: str
    text: Optional[str] = None
    hex: Optional[str] = None
    payload_b64: Optional[str] = None
    notes: List[str] = field(default_factory=list)


def is_channel(text) -> bool:
    """True when ``text`` (ignoring leading whitespace) starts with the ``rt1.0.`` prefix."""
    return isinstance(text, str) and text.lstrip().startswith(PREFIX)


def _b64_to_bytes(payload: str, notes: List[str]) -> bytes:
    """Base64 decode, standard alphabet first then urlsafe; padding restored; bad length trimmed."""
    body = payload
    if len(body) % 4 == 1:
        body = body[:-1]
        notes.append("dropped 1 trailing char (length % 4 == 1; likely truncation)")
    padded = body + "=" * (-len(body) % 4)
    try:
        return base64.b64decode(padded, validate=True)
    except (binascii.Error, ValueError):
        pass
    try:
        return base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"payload is not valid base64: {exc}") from exc


def _parse_with_notes(text) -> Tuple[Optional[RtEnvelope], List[str]]:
    notes: List[str] = []
    try:
        if not is_channel(text):
            return None, notes
        body = text.lstrip()[len(PREFIX):]
        match = _PAYLOAD_RE.match(body)
        if not match:
            return None, notes
        payload = match.group(0)
        raw = _b64_to_bytes(payload, notes)
        return RtEnvelope(version=VERSION, payload_b64=payload, raw_bytes=raw), notes
    except Exception:
        return None, notes


def parse(text) -> Optional[RtEnvelope]:
    """Parse one ``rt1.0.`` frame from ``text``. Returns ``None`` (never raises) if not a frame."""
    return _parse_with_notes(text)[0]



def shannon_entropy(data: bytes) -> float:
    """Shannon entropy in bits per byte (0.0 .. 8.0)."""
    if not data:
        return 0.0
    total = len(data)
    return -sum((n / total) * math.log2(n / total) for n in Counter(data).values())


def _as_utf8_text(data: bytes) -> Optional[str]:
    """Return the text if ``data`` is mostly printable UTF-8, else ``None``."""
    if not data:
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    return text if printable / len(text) >= 0.95 else None


def _try_zstd(data: bytes) -> Optional[bytes]:
    try:
        from compression import zstd  # Python 3.14+
        return zstd.decompress(data)
    except ImportError:
        pass
    try:
        import zstandard  # third-party fallback
        return zstandard.ZstdDecompressor().decompress(data)
    except ImportError:
        return None


def _try_containers(data: bytes) -> List[Tuple[str, bytes]]:
    """Every container that successfully decompresses ``data``, as ``(name, plaintext)``."""
    out: List[Tuple[str, bytes]] = []
    attempts = [
        ("gzip", lambda d: gzip.decompress(d) if d[:2] == b"\x1f\x8b" else None),
        ("zlib", lambda d: zlib.decompress(d)),
        ("deflate", lambda d: zlib.decompress(d, -zlib.MAX_WBITS)),
        ("bz2", lambda d: bz2.decompress(d) if d[:3] == b"BZh" else None),
        ("lzma/xz", lambda d: lzma.decompress(d) if d[:6] == b"\xfd7zXZ\x00" else None),
        ("zstd", lambda d: _try_zstd(d) if d[:4] == _ZSTD_MAGIC else None),
    ]
    for name, fn in attempts:
        try:
            plain = fn(data)
        except Exception:
            continue
        if plain:
            out.append((name, plain))
    return out


def decode_payload(raw: bytes, payload_b64: Optional[str] = None) -> DecodeResult:
    """Best-effort decode of the inner payload bytes.

    Peels up to ``MAX_LAYERS`` recognised containers, then renders UTF-8 text if possible, else
    a hexdump with length and entropy. The raw blob stays copyable via ``payload_b64``.
    """
    notes: List[str] = []
    current = raw
    for _ in range(MAX_LAYERS):
        layers = _try_containers(current)
        if not layers:
            break
        name, plain = layers[0]
        notes.append(f"peeled {name}: {len(current)} -> {len(plain)} bytes")
        current = plain

    text = _as_utf8_text(current)
    if text is not None:
        return DecodeResult(kind="text", text=text, payload_b64=payload_b64, notes=notes)

    if current[:4] == _ZSTD_MAGIC and not notes:
        notes.append("zstd magic present but no zstd module is available (Python 3.14 compression.zstd or 'zstandard')")
    ent = shannon_entropy(current)
    notes.append(f"{len(current)} bytes, entropy {ent:.3f} bits/byte (max 8.0; >7.5 suggests compressed or encrypted)")
    return DecodeResult(kind="hex", hex=hexdump(current), payload_b64=payload_b64, notes=notes)


def hexdump(data: bytes, width: int = 16) -> str:
    """Classic offset / hex / ASCII dump."""
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off:off + width]
        hex_part = " ".join(f"{b:02x}" for b in chunk).ljust(width * 3 - 1)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{off:08x}  {hex_part}  |{ascii_part}|")
    return "\n".join(lines)


def decode(text: str) -> DecodeResult:
    """Decode a pasted blob: an ``rt1.0.`` frame, or bare base64 of the payload."""
    if not isinstance(text, str) or not text.strip():
        return DecodeResult(kind="error", notes=["empty input"])
    env, frame_notes = _parse_with_notes(text)
    if env is not None:
        result = decode_payload(env.raw_bytes, env.payload_b64)
        head = [f"rt framing: version {env.version}, {len(env.payload_b64)} base64 chars"]
        result.notes = head + frame_notes + result.notes
        return result

    candidate = re.sub(r"\s+", "", text)
    if is_channel(text):
        candidate = candidate[len(PREFIX):]
    notes: List[str] = []
    if not is_channel(text):
        notes.append("no rt1.0. prefix; treated as bare base64")
    if not _B64_FULL_RE.fullmatch(candidate):
        return DecodeResult(kind="error", notes=notes + ["input is not base64"])
    try:
        raw = _b64_to_bytes(candidate, notes)
    except ValueError as exc:
        return DecodeResult(kind="error", notes=notes + [str(exc)])
    if not raw:
        return DecodeResult(kind="error", notes=notes + ["payload decoded to zero bytes"])
    result = decode_payload(raw, candidate)
    result.notes = notes + result.notes
    return result



def render(result: DecodeResult) -> str:
    """Human-readable rendering of a ``DecodeResult`` (what /rt and the decode log print)."""
    lines: List[str] = []
    if result.kind == "text":
        lines.append(result.text or "")
    elif result.kind == "hex":
        lines.append(result.hex or "")
    else:
        lines.append("decode error")
    if result.notes:
        lines.append("")
        lines.extend(f"note: {n}" for n in result.notes)
    if result.payload_b64:
        lines.append("")
        lines.append("raw payload (base64, copyable):")
        lines.append(result.payload_b64)
    return "\n".join(lines)
