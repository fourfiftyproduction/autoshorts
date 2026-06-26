"""Zentraler LLM-Router mit Fallback-Kette.

Provider:
- "claude_cli": Claude Code CLI headless (`claude -p`) — laeuft ueber das Max-Abo
  des Users, kein API-Key, keine Extra-Kosten. PRIMARY fuer Bulk (ideas/script/meta).
  Modell per Setting (default Haiku: schnell + guenstig fuers Abo-Limit).
- "gemini":     Gemini ueber den PAID-Key (Setting `gemini_paid_api_key`) als Fallback.
  Der frühere Gemini-Free-Key samt Rotation ist raus — nur noch Paid + Claude-Abo.

Reihenfolge per Setting "llm_order" (default ["claude_cli", "gemini"]).
Ein Provider-Fehler -> naechster Provider.
"""
import shutil
import subprocess

from loguru import logger

from backend import settings as cfg

DEFAULT_ORDER = ["claude_cli", "gemini"]
DEFAULT_CLAUDE_MODEL = "claude-haiku-4-5-20251001"
_CLI_TIMEOUT_S = 180


def _gemini(prompt: str) -> str:
    """Gemini ueber den PAID-Key (Setting `gemini_paid_api_key`). Kein Free-Key,
    keine Rotation mehr. Fehlt der Key oder schlaegt der Call fehl -> raise
    (der Router faellt auf den naechsten Provider zurueck)."""
    s = cfg.load_settings()
    key = (s.get("gemini_paid_api_key") or "").strip()
    if not key:
        raise RuntimeError("gemini: kein Paid-Key (Setting gemini_paid_api_key)")
    from backend.vendor.mpt.config import config
    from backend.vendor.mpt.services.llm import _generate_response
    config.app["llm_provider"] = "gemini"
    config.app["gemini_api_key"] = key   # MPT liest Provider + Key + Modell zur Laufzeit
    config.app["gemini_model_name"] = s.get("gemini_model", "gemini-2.5-flash-lite")
    out = _generate_response(prompt)
    # MPT gibt API-Fehler als String "Error: ..." zurueck statt zu raisen.
    if isinstance(out, str) and not out.lstrip().startswith("Error:"):
        return out
    raise RuntimeError(f"gemini: {str(out).strip()[:200]}")


def _openrouter(prompt: str) -> str:
    """OpenRouter (openai-kompatibel) — funktioniert aus Datacenter-IPs, wo Gemini
    geoblockt ist (VPS gibt "User location is not supported"). Key + Base-URL kommen aus
    secrets/mpt_config.toml (openai_api_key, openai_base_url=https://openrouter.ai/api/v1).
    Modell per Setting openrouter_model (leer -> openai_model_name aus der Config)."""
    from backend.vendor.mpt.config import config
    from backend.vendor.mpt.services.llm import _generate_response
    if not (config.app.get("openai_api_key") or "").strip():
        raise RuntimeError("openrouter: kein openai_api_key (secrets/mpt_config.toml)")
    config.app["llm_provider"] = "openai"   # MPT openai-kompatibler Branch -> OpenRouter
    model = (cfg.load_settings().get("openrouter_model") or "").strip()
    if model:
        config.app["openai_model_name"] = model
    out = _generate_response(prompt)
    if isinstance(out, str) and not out.lstrip().startswith("Error:"):
        return out
    raise RuntimeError(f"openrouter: {str(out).strip()[:200]}")


def _openai_compat(prompt: str, *, key: str, base_url: str, model: str, tag: str) -> str:
    """Generischer OpenAI-kompatibler Provider (Chat Completions ueber den vendored
    MPT-Client). Setzt die openai_*-Felder der MPT-Config NUR fuer diesen Call und
    stellt sie danach wieder her -> mehrere OpenAI-kompatible Provider (openrouter,
    alibaba, groq) ueberschreiben sich nicht gegenseitig Key/Base-URL/Modell."""
    from backend.vendor.mpt.config import config
    from backend.vendor.mpt.services.llm import _generate_response
    if not key:
        raise RuntimeError(f"{tag}: kein API-Key (Setting)")
    saved = {k: config.app.get(k) for k in
             ("llm_provider", "openai_api_key", "openai_base_url", "openai_model_name")}
    try:
        config.app["llm_provider"] = "openai"   # MPT openai-kompatibler Branch
        config.app["openai_api_key"] = key
        config.app["openai_base_url"] = base_url
        config.app["openai_model_name"] = model
        out = _generate_response(prompt)
    finally:
        config.app.update(saved)
    if isinstance(out, str) and not out.lstrip().startswith("Error:"):
        return out
    raise RuntimeError(f"{tag}: {str(out).strip()[:200]}")


def _alibaba(prompt: str) -> str:
    """Alibaba Cloud Model Studio (DashScope) ueber den OpenAI-kompatiblen Endpoint
    -> Qwen-Modelle mit zuverlaessigem JSON. Key/Modell/Base-URL per Setting
    (alibaba_api_key / alibaba_model / alibaba_base_url). Gedacht als JSON-stabiler
    Fallback VOR dem flakigen gpt-4o-mini (openrouter)."""
    s = cfg.load_settings()
    return _openai_compat(
        prompt,
        key=(s.get("alibaba_api_key") or "").strip(),
        base_url=(s.get("alibaba_base_url")
                  or "https://dashscope-intl.aliyuncs.com/compatible-mode/v1").strip(),
        model=(s.get("alibaba_model") or "qwen-plus").strip(),
        tag="alibaba")


def _groq(prompt: str) -> str:
    """Groq (OpenAI-kompatibel) — sehr schnelle Inferenz, grosszuegiges Gratis-
    Kontingent. Key/Modell per Setting (groq_api_key / groq_model). Inert solange
    kein Key gesetzt ist (raise -> naechster Provider)."""
    s = cfg.load_settings()
    return _openai_compat(
        prompt,
        key=(s.get("groq_api_key") or "").strip(),
        base_url=(s.get("groq_base_url") or "https://api.groq.com/openai/v1").strip(),
        model=(s.get("groq_model") or "llama-3.3-70b-versatile").strip(),
        tag="groq")


def _claude_cli(prompt: str) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("claude_cli: 'claude' nicht im PATH")
    model = cfg.load_settings().get("claude_cli_model", DEFAULT_CLAUDE_MODEL)
    # --setting-sources "" + API-Persona: sonst laedt die CLI User-Skills/CLAUDE.md
    # und antwortet als Agent ("presenting for approval") statt mit Roh-Output.
    p = subprocess.run(
        [exe, "-p", "--model", model, "--setting-sources", "",
         "--system-prompt",
         "You are a raw text-completion API. Output EXACTLY what the prompt "
         "requests — JSON only when JSON is requested. Never add commentary, "
         "questions, or approval requests."],
        input=prompt, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=_CLI_TIMEOUT_S)
    if p.returncode != 0 or not (p.stdout or "").strip():
        raise RuntimeError(f"claude_cli rc={p.returncode}: {(p.stderr or '')[:200]}")
    return p.stdout.strip()


_PROVIDER_NAMES = ("gemini", "claude_cli", "openrouter", "alibaba", "groq")


def generate(prompt: str, order: list[str] | None = None) -> str:
    """Prompt durch die Provider-Kette. Wirft RuntimeError wenn alle scheitern.
    `order` ueberschreibt die Provider-Reihenfolge (z.B. eigenes Judge-Modell fuer
    den Maker/Checker-Split); None -> Setting llm_order."""
    import sys
    if order is None:
        order = cfg.load_settings().get("llm_order", DEFAULT_ORDER)
    errors = []
    for name in order:
        if name not in _PROVIDER_NAMES:
            continue
        # lazy lookup statt Dict: macht Provider monkeypatch-bar (Tests)
        fn = getattr(sys.modules[__name__], f"_{name}", None)
        if not fn:
            continue
        try:
            return fn(prompt)
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
            logger.warning(f"llm provider {name} failed: {e}")
            errors.append(f"{name}: {e}")
    raise RuntimeError("all LLM providers failed: " + " | ".join(errors))
