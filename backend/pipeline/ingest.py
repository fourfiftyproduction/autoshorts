"""URL/Text -> ein viral Short-Topic. Neuer Input-Modus neben ideas.generate.

Quelle = URL (wird gefetcht + HTML gestrippt) oder roher Text (Artikel/Notiz).
LLM verdichtet zu einem scroll-stoppenden Topic + Hook-Format fuer die Pipeline.
"""
import ast
import html
import ipaddress
import json
import re
import socket
from urllib.parse import urlparse

import httpx
from loguru import logger



_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_MAX_CHARS = 6000
_MAX_REDIRECTS = 5

PROMPT = """Source content below. Turn it into ONE viral 9:16 short-video idea.
- Find the single most scroll-stopping angle (contrarian, surprising, curiosity gap, concrete claim).
- Topic = one sentence a creator could film. No year/date guessing.
- Pick hook_format: pattern_interrupt | curiosity_gap | direct_address.

SOURCE:
{content}

Return ONLY JSON: {{"topic": "...", "hook_format": "..."}}"""


def _strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def _assert_public_host(host: str) -> None:
    """SSRF-Schutz: Host nur erlauben wenn ALLE aufgeloesten IPs oeffentlich sind."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise ValueError(f"ingest: cannot resolve host {host}: {e}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise ValueError(f"ingest: refusing non-public host {host} ({ip})")


def _fetch(url: str) -> str:
    """URL holen + Text strippen. Manuelles Redirect-Following mit Host-Pruefung pro Hop (SSRF)."""
    for _ in range(_MAX_REDIRECTS):
        parsed = urlparse(url)
        if parsed.scheme.lower() not in ("http", "https"):
            raise ValueError(f"ingest: unsupported URL scheme {parsed.scheme!r}")
        if not parsed.hostname:
            raise ValueError("ingest: URL has no host")
        _assert_public_host(parsed.hostname)
        r = httpx.get(url, timeout=20, follow_redirects=False,
                      headers={"User-Agent": "Mozilla/5.0 (AutoShorts ingest)"})
        if r.is_redirect and r.next_request is not None:
            url = str(r.next_request.url)  # naechster Hop -> erneut validieren
            continue
        r.raise_for_status()
        return _strip_html(r.text)
    raise ValueError("ingest: too many redirects")


def _loads(s: str) -> dict:
    """JSON parsen; toleriert single-quoted/Python-Literal-Output mancher LLMs."""
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        val = ast.literal_eval(s)  # {'topic': '...'} etc.
        if not isinstance(val, dict):
            raise ValueError("ingest: parsed content is not an object")
        return val


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


def from_source(source: str) -> dict:
    """{topic, hook_format} aus URL oder Text. Wirft ValueError bei leer/kein JSON."""
    source = (source or "").strip()
    if not source:
        raise ValueError("ingest: empty source")
    content = _fetch(source) if _URL_RE.match(source) else source
    content = content[:_MAX_CHARS]
    if not content:
        raise ValueError("ingest: no extractable content")
    raw = _llm(PROMPT.format(content=content))
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        raise ValueError(f"ingest: no JSON in LLM output: {raw[:160]}")
    data = _loads(m.group(0))
    if not data.get("topic"):
        raise ValueError("ingest: LLM returned no topic")
    data.setdefault("hook_format", "curiosity_gap")
    return data
