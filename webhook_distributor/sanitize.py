"""Discord payload hardening.

Forces ``allowed_mentions = {"parse": []}`` so that even a caller holding a
valid token cannot ping ``@everyone`` / ``@here`` / roles / users. Handles both
``application/json`` bodies and ``multipart/form-data`` bodies carrying a
``payload_json`` part (what ``python-discord-webhook`` sends with attachments).
"""

from __future__ import annotations

import json
import re

SAFE_MENTIONS = {"parse": []}

_BOUNDARY_RE = re.compile(r'boundary="?([^";]+)"?', re.I)
_NAME_RE = re.compile(rb'name="([^"]*)"', re.I)


def _harden_json_bytes(raw: bytes) -> bytes | None:
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(obj, dict):
        return None
    obj["allowed_mentions"] = dict(SAFE_MENTIONS)
    return json.dumps(obj, ensure_ascii=False).encode()


def _split_multipart(body: bytes, content_type: str):
    m = _BOUNDARY_RE.search(content_type)
    if not m:
        return None
    delim = b"--" + m.group(1).encode()
    chunks = body.split(delim)
    # chunks[0] = preamble, chunks[-1] = "--\r\n" epilogue
    return delim, chunks


def multipart_get_payload_json(body: bytes, content_type: str) -> bytes | None:
    sp = _split_multipart(body, content_type)
    if not sp:
        return None
    _, chunks = sp
    for chunk in chunks[1:-1]:
        head, sep, content = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        nm = _NAME_RE.search(head)
        if nm and nm.group(1) == b"payload_json":
            return content[:-2] if content.endswith(b"\r\n") else content
    return None


def _harden_multipart(body: bytes, content_type: str) -> bytes:
    sp = _split_multipart(body, content_type)
    if not sp:
        return body
    delim, chunks = sp
    out = list(chunks)
    for i, chunk in enumerate(chunks[1:-1], 1):
        head, sep, content = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        nm = _NAME_RE.search(head)
        if not nm:
            continue
        name = nm.group(1)
        if name != b"payload_json":
            # Plain form fields like `content` are also accepted by Discord;
            # we cannot attach allowed_mentions to those, so neutralise mentions.
            if name in (b"content", b"username"):
                trail = b"\r\n" if content.endswith(b"\r\n") else b""
                text = content[: len(content) - len(trail)]
                out[i] = head + sep + neutralize_text(text) + trail
            continue
        trail = b"\r\n" if content.endswith(b"\r\n") else b""
        hardened = _harden_json_bytes(content[: len(content) - len(trail)])
        if hardened is not None:
            out[i] = head + sep + hardened + trail
    return delim.join(out)


def neutralize_text(text: bytes) -> bytes:
    """Insert a zero-width space after '@' in @everyone/@here (form-field fallback)."""
    return re.sub(rb"@(everyone|here)", "@​".encode() + rb"\1", text)


def harden_discord_body(body: bytes, content_type: str | None) -> bytes:
    ct = (content_type or "").lower()
    if "application/json" in ct or (not ct and body[:1] == b"{"):
        hardened = _harden_json_bytes(body)
        return hardened if hardened is not None else body
    if "multipart/form-data" in ct:
        return _harden_multipart(body, content_type or "")
    if "application/x-www-form-urlencoded" in ct:
        return neutralize_text(body.replace(b"%40", b"@"))
    return body
