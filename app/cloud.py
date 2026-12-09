"""Cloud text providers (bring your own key) — shared with Manuscript Editor so both apps behave the same. Only the import of DATA_DIR and the
app name sent to OpenRouter differ.

Cloud text providers (bring your own key) and the call handling around them.

Keys live only in data/keys.json on this computer (never in the repo or the zips). Every cloud call goes
through `complete()`, which:
  * paces calls per provider (a minimum pause between back-to-back calls),
  * retries rate limits, overloads, server errors, timeouts and empty replies with growing waits
    (honouring the provider's Retry-After header when it sends one),
  * continues a reply that stopped at the output limit and stitches the pieces, removing any overlap,
  * adapts to providers that reject a parameter (max_tokens vs max_completion_tokens, temperature).
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time

import httpx

from .db import DATA_DIR

KEYS_PATH = DATA_DIR / "keys.json"

# kind: "openai" = OpenAI-compatible chat completions; "anthropic" = Anthropic Messages API
TEXT_PROVIDERS = {
    "google": {"name": "Google Gemini", "kind": "openai", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "key_url": "https://aistudio.google.com/apikey", "pause": 1.0},
    "anthropic": {"name": "Anthropic (Claude)", "kind": "anthropic", "base_url": "https://api.anthropic.com/v1",
                  "key_url": "https://console.anthropic.com/settings/keys", "pause": 1.0},
    "openai": {"name": "OpenAI", "kind": "openai", "base_url": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/api-keys", "pause": 0.5},
    "xai": {"name": "xAI Grok", "kind": "openai", "base_url": "https://api.x.ai/v1",
            "key_url": "https://console.x.ai", "pause": 0.5},
    "openrouter": {"name": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/settings/keys", "pause": 0.5},
    "deepseek": {"name": "DeepSeek", "kind": "openai", "base_url": "https://api.deepseek.com/v1",
                 "key_url": "https://platform.deepseek.com/api_keys", "pause": 0.5},
    "mistral": {"name": "Mistral AI", "kind": "openai", "base_url": "https://api.mistral.ai/v1",
                "key_url": "https://console.mistral.ai/api-keys", "pause": 0.5},
    "meta": {"name": "Meta (Muse Spark)", "kind": "openai", "base_url": "https://api.meta.ai/v1",
             "key_url": "https://dev.meta.ai", "pause": 0.5},
    "nvidia": {"name": "NVIDIA (build.nvidia.com)", "kind": "openai", "base_url": "https://integrate.api.nvidia.com/v1",
               "key_url": "https://build.nvidia.com/settings/api-keys", "pause": 1.6},  # free tier: about 40 requests a minute
    "groq": {"name": "Groq (fast)", "kind": "openai", "base_url": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys", "pause": 0.5},
}

RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}

# Sampling per model family: a starting point, adjusted per model by the user (Models → Text AI → model settings).
# None = don't send it (reasoning models reject temperature / top_p; most OpenAI-style servers have no top_k).
FAMILIES = [
    (r"^(o\d|gpt-5)|reasoner|thinking", {"temperature": None, "top_p": None, "top_k": None}),
    (r"gemini", {"temperature": 1.0, "top_p": 0.95, "top_k": None}),
    (r"claude", {"temperature": 1.0, "top_p": None, "top_k": None}),
    (r"grok", {"temperature": 0.8, "top_p": 0.95, "top_k": None}),
    (r"deepseek|qwen|llama|mistral|nemotron|kimi|glm", {"temperature": 0.7, "top_p": 0.95, "top_k": None}),
]
DEFAULT_SAMPLING = {"temperature": 0.7, "top_p": 0.95, "top_k": None}
TOKENS = {"long": 16000, "json": 8000, "general": 4096}  # output tokens asked for, by kind of task


def auto_reasoning(provider: str, m: str, purpose: str) -> str | None:
    """How much a model may think before answering, set per provider / model / task and kept low so the
    reasoning doesn't eat the output budget.
    purpose: "long" = prose (adaptation), "json" = structured (outlines, breakdowns, direction), "general" = short."""
    prose = purpose == "long"
    if provider in ("anthropic", "nvidia"):
        return None                                   # extended thinking stays off (any <think> text is stripped)
    if provider == "openrouter":
        if re.search(r"alpha|r1|reasoner|thinking|muse|spark", m):
            return "low"                              # heavy reasoning models
        return "low" if prose else "minimal"
    if "gemini" in m:
        if re.search(r"gemini-(3|[4-9])", m):
            return "low"                              # Gemini 3.x: always low
        if "2.5" in m:
            return "low"                              # 2.5: a small thinking budget
        return None                                   # older Gemini: no thinking config
    if re.search(r"^(o\d|gpt-5)", m):
        return "low" if prose else "minimal"
    if re.search(r"grok-3-mini|mini.*reason", m):
        return "low"
    if re.search(r"glm-5\.[2-9]|muse|spark", m):
        return "low"
    return None                                       # fast / non-reasoning models: send nothing


def sampling_for(provider: str, model: str, purpose: str = "general", overrides: dict | None = None) -> dict:
    """Temperature / top_p / top_k / max_tokens for this model and task: family defaults, then the user's
    settings for this exact model. Structured (JSON) tasks run cooler so the format holds."""
    m = (model or "").lower().split("/")[-1]
    prof = dict(DEFAULT_SAMPLING)
    for pat, vals in FAMILIES:
        if re.search(pat, m):
            prof = dict(vals); break
    prof["max_tokens"] = TOKENS.get(purpose, TOKENS["general"])
    if purpose == "json" and prof.get("temperature") is not None:
        prof["temperature"] = min(prof["temperature"], 0.4)
    prof["reasoning"] = auto_reasoning(provider, m, purpose)  # dialed down per provider / model / task
    for k, v in (overrides or {}).get(f"{provider}:{model}", {}).items():
        if k in ("temperature", "top_p", "top_k", "max_tokens", "reasoning") and v not in ("", None):
            prof[k] = v
        elif k in ("temperature", "top_p", "top_k") and v == "":
            prof[k] = None
    return prof
_lock = threading.Lock()
_last_call: dict[str, float] = {}


class ProviderError(RuntimeError):
    pass


# ------------------------------------------------------------------ keys
def _read_keys() -> dict:
    try:
        return json.loads(KEYS_PATH.read_text()) if KEYS_PATH.exists() else {}
    except Exception:
        return {}


def get_key(provider: str) -> str:
    return (_read_keys().get(provider) or "").strip()


def set_key(provider: str, key: str | None) -> None:
    keys = _read_keys()
    if key:
        keys[provider] = key.strip()
    else:
        keys.pop(provider, None)
    KEYS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEYS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(keys, indent=1))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, KEYS_PATH)


def key_status() -> dict:
    keys = _read_keys()
    return {p: {"set": bool(keys.get(p)), "hint": ("…" + keys[p][-4:]) if keys.get(p) else ""} for p in TEXT_PROVIDERS}


# ------------------------------------------------------------------ models
def _headers(provider: str) -> dict:
    spec = TEXT_PROVIDERS[provider]
    key = get_key(provider)
    if not key:
        raise ProviderError(f"No API key saved for {spec['name']}. Add it under Settings → API keys.")
    if spec["kind"] == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
    h = {"Authorization": f"Bearer {key}"}
    if provider == "openrouter":
        h.update({"HTTP-Referer": "http://localhost", "X-Title": "Book & Royalty Tracker"})
    return h


COST_NOTE = {  # what each provider's billing is, when its model list doesn't carry prices
    "nvidia": ("free", "Free developer tier (about 40 requests a minute)"),
    "google": ("check", "Some Gemini models have a free tier with daily limits; others are paid. Check your Google AI Studio plan."),
    "groq": ("check", "Groq has a free tier with rate limits; heavier use is paid. Check your Groq console."),
    "meta": ("check", "Billed on your Meta developer account; check its plan for any free allowance."),
}
VISION_RE = re.compile(r"vision|[-_.]vl\b|-vl-|multimodal|omni|pixtral|llava|vila|neva|gemma-?3|llama-?4|kimi-k2\.5|qwen3\.5|"
                       r"gpt-4o|gpt-4\.1|gpt-5|gemini|claude|grok-(2-vision|4)|muse-spark", re.I)


def list_models(provider: str) -> list[str]:
    return list_models_detailed(provider)[0]


def _money(per_token) -> str:
    m = float(per_token) * 1_000_000
    return f"${m:.2f}" if m >= 0.1 else f"${m:.3f}"


def list_models_detailed(provider: str) -> tuple[list[str], dict]:
    """Model ids plus, per model: cost ("free" / "paid" / "check"), a price note, and whether it reads images.
    Prices come only from the provider's own list (OpenRouter publishes them); nothing is guessed."""
    spec = TEXT_PROVIDERS[provider]
    try:
        r = httpx.get(f"{spec['base_url']}/models", headers=_headers(provider), timeout=20,
                      params={"limit": 200} if spec["kind"] == "anthropic" else None)
        r.raise_for_status()
        data = r.json().get("data") or r.json().get("models") or []
    except httpx.HTTPStatusError as e:
        raise ProviderError(f"{spec['name']} said {e.response.status_code}: {e.response.text[:200]}")
    except httpx.HTTPError as e:
        raise ProviderError(f"Couldn't reach {spec['name']} ({e.__class__.__name__}).")
    info: dict = {}
    for m in data:
        i = str(m.get("id") or m.get("name") or "").removeprefix("models/")
        if not i:
            continue
        if provider == "nvidia" and re.search(r"embed|rerank|reward|guard|safety|retriever|parse|ocr|clip|detector|deplot|paligemma|cosmos", i, re.I):
            continue  # NVIDIA's catalog also lists embedding, ranking, safety and other non-chat models
        d: dict = {"vision": bool(VISION_RE.search(i))}
        if provider == "openrouter":
            pr = m.get("pricing") or {}
            mods = ((m.get("architecture") or {}).get("input_modalities")) or []
            d["vision"] = "image" in mods
            try:
                pin, pout = float(pr.get("prompt") or 0), float(pr.get("completion") or 0)
                if i.endswith(":free") or (pin == 0 and pout == 0):
                    d.update(cost="free", note="Free on OpenRouter (rate-limited)")
                else:
                    d.update(cost="paid", note=f"{_money(pin)} in / {_money(pout)} out per million tokens")
            except (TypeError, ValueError):
                d.update(cost="check", note="Price not listed")
        elif provider in COST_NOTE:
            d["cost"], d["note"] = COST_NOTE[provider]
        else:
            d.update(cost="paid", note=f"Paid per use on your {spec['name']} account")
        info[i] = d
    return sorted(info), info


# ------------------------------------------------------------------ calls
def _pace(provider: str, pause: float) -> None:
    with _lock:
        wait = _last_call.get(provider, 0) + pause - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_call[provider] = time.time()


def _retry_after(r: httpx.Response | None) -> float | None:
    if r is None:
        return None
    v = r.headers.get("retry-after") or r.headers.get("x-ratelimit-reset-requests")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        m = re.match(r"(?:(\d+)m)?([\d.]+)s", v)  # "1m20s" / "6.5s" styles
        return (int(m.group(1) or 0) * 60 + float(m.group(2))) if m else None


def _one(provider: str, model: str, system: str, messages: list[dict], max_tokens: int, samp: dict,
         json_mode: bool, timeout: float, quirks: dict) -> tuple[str, bool]:
    """One request. Returns (text, cut_off)."""
    spec = TEXT_PROVIDERS[provider]
    url = spec["base_url"] + ("/messages" if spec["kind"] == "anthropic" else "/chat/completions")
    max_tokens = int(quirks.get("max_tokens_cap") or max_tokens)
    if spec["kind"] == "anthropic":
        body = {"model": model, "max_tokens": max_tokens, "messages": messages}
        if system:
            body["system"] = system
    else:
        body = {"model": model, "messages": ([{"role": "system", "content": system}] if system else []) + messages}
        body["max_completion_tokens" if quirks.get("max_completion_tokens") else "max_tokens"] = max_tokens
        if json_mode and not quirks.get("no_json_mode"):
            body["response_format"] = {"type": "json_object"}
    for k in ("temperature", "top_p", "top_k"):
        if samp.get(k) is not None and not quirks.get(f"no_{k}"):
            body[k] = float(samp[k]) if k != "top_k" else int(samp[k])
    _reasoning(provider, spec["kind"], body, samp.get("reasoning"), max_tokens, quirks)
    r = httpx.post(url, json=body, headers=_headers(provider), timeout=httpx.Timeout(timeout, connect=20))
    if r.status_code == 400:  # learn what this model rejects, then let the caller retry at once
        t = r.text.lower()
        if "max_tokens" in t and ("max_completion_tokens" in t or "not supported" in t) and not quirks.get("max_completion_tokens"):
            quirks["max_completion_tokens"] = True; raise _Adapt()
        for k, flag in (("reasoning_effort", "no_reasoning"), ("reasoning", "no_reasoning"), ("thinking", "no_reasoning")):
            if k in t and k in body and not quirks.get(flag):
                quirks[flag] = True; raise _Adapt()  # this model can't take a thinking setting
        for k in ("top_k", "top_p", "temperature"):  # a parameter this model doesn't take: drop it and retry
            if k in t and k in body and not quirks.get(f"no_{k}"):
                quirks[f"no_{k}"] = True; raise _Adapt()
        if re.search(r"max.?(output.?|completion.?)?tokens", t) and re.search(r"exceed|too large|maximum|at most|less than or equal", t) and max_tokens > 1024:
            quirks["max_tokens_cap"] = max_tokens // 2; raise _Adapt()  # asked for more than the model can write
        if "response_format" in t and not quirks.get("no_json_mode"):
            quirks["no_json_mode"] = True; raise _Adapt()
    r.raise_for_status()
    d = r.json()
    err = d.get("error") if isinstance(d, dict) else None
    if err and not d.get("choices"):
        # OpenRouter (and some others) can answer 200 with an error inside: an upstream provider failed,
        # a free model is overloaded, or a limit was hit. Report it instead of treating it as an empty reply.
        msg = err.get("message") if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else None
        raise ProviderError(_explain_text(provider, int(code) if str(code or "").isdigit() else 0, str(msg or err)))
    if spec["kind"] == "anthropic":
        text = "".join(b.get("text", "") for b in d.get("content") or [] if b.get("type") == "text")
        return text, d.get("stop_reason") == "max_tokens"
    ch = (d.get("choices") or [{}])[0]
    text = (ch.get("message") or {}).get("content") or ""
    if isinstance(text, list):  # some providers return content parts
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    return text, ch.get("finish_reason") in ("length", "max_tokens")


THINK_BUDGET = {"low": 2048, "medium": 8000, "high": 16000}  # Anthropic extended-thinking budgets (tokens)


def _reasoning(provider: str, kind: str, body: dict, level: str | None, max_tokens: int, quirks: dict) -> None:
    """Limit (or raise) a model's thinking, in each provider's own format. None leaves the model's default."""
    if not level or quirks.get("no_reasoning"):
        return
    if kind == "anthropic":
        if level == "off":
            return  # extended thinking is off unless asked for
        budget = min(THINK_BUDGET.get(level, 8000), max(1024, max_tokens - 1024))
        if level in ("minimal", "low") and not quirks.get("think_low_ok"):
            return  # Claude: low thinking = leave extended thinking off
        body["thinking"] = {"type": "enabled", "budget_tokens": budget}
        body["temperature"] = 1.0  # extended thinking requires temperature 1 and no top_k / top_p
        body.pop("top_k", None); body.pop("top_p", None)
        if body["max_tokens"] <= budget:
            body["max_tokens"] = budget + 4096
    elif provider == "openrouter":  # exclude: the reasoning text never comes back into the answer
        body["reasoning"] = {"enabled": False} if level == "off" else {"effort": level, "exclude": True}
    else:  # OpenAI-style reasoning_effort (OpenAI, Gemini, xAI, Groq …)
        if provider == "google":
            level = {"off": "none", "minimal": "low"}.get(level, level)  # Gemini takes none / low / medium / high
        elif provider == "openai":
            level = {"off": "minimal"}.get(level, level)
        else:
            level = {"off": "low", "minimal": "low"}.get(level, level)
        body["reasoning_effort"] = level


class _Adapt(Exception):
    pass


class ProviderCancelled(Exception):
    """The queue job was cancelled while waiting between attempts."""


def _sleep(seconds: float, cancelled=None) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if cancelled and cancelled():
            raise ProviderCancelled()
        time.sleep(min(0.5, end - time.time()))


def _visible(text: str) -> str:
    return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def _stitch(a: str, b: str) -> str:
    """Join a continuation onto what came before, dropping any repeated overlap at the seam."""
    b = b.lstrip("\n")
    for n in range(min(len(a), len(b), 400), 20, -1):
        if a.endswith(b[:n]):
            return a + b[n:]
    return a + ("" if a.endswith((" ", "\n")) or b.startswith((" ", "\n", ",", ".", ";")) else " ") + b


def complete(provider: str, model: str, system: str, messages: list[dict], *, max_tokens: int | None = None,
             purpose: str = "general", json_mode: bool = False, policy: dict | None = None, log=None, cancelled=None) -> str:
    """A cloud call with pacing, retries and continuation. Raises ProviderError with a plain-language message."""
    if provider not in TEXT_PROVIDERS:
        raise ProviderError(f"Unknown provider {provider}.")
    if not model:
        raise ProviderError(f"Choose a {TEXT_PROVIDERS[provider]['name']} model in Settings → Model routing.")
    p = policy or {}
    pause = float(p.get("pause_seconds") if p.get("pause_seconds") is not None else TEXT_PROVIDERS[provider]["pause"])
    tries = int(p.get("max_retries") or 5) + 1
    timeout = float(p.get("timeout_seconds") or 600)
    continues = int(p.get("continue_cutoffs") if p.get("continue_cutoffs") is not None else 3)
    say = log or (lambda m: None)
    samp = sampling_for(provider, model, "json" if json_mode else purpose, p.get("model_profiles"))
    max_tokens = int(max(max_tokens or 0, samp["max_tokens"]))
    quirks: dict = {}
    convo = list(messages)
    out = ""
    for part in range(continues + 1):
        text, cut = "", False
        attempt = 0
        while True:
            attempt += 1
            if cancelled and cancelled():
                raise ProviderCancelled()
            _pace(provider, pause)
            resp = None
            try:
                text, cut = _one(provider, model, system, convo, max_tokens, samp, json_mode, timeout, quirks)
                if not _visible(text) and attempt < tries:
                    if samp.get("reasoning") not in (None, "off", "minimal") and not ("gemini" in model and re.search(r"gemini-(3|[4-9])", model)):
                        samp["reasoning"] = "minimal"     # an empty reply usually means thinking ate the budget
                    max_tokens = min(int(max_tokens * 1.5), 65536)
                    raise ProviderError("empty reply")
                break
            except _Adapt:
                attempt -= 1
                continue
            except httpx.HTTPStatusError as e:
                resp = e.response
                if resp.status_code not in RETRY_STATUS or attempt >= tries:
                    raise ProviderError(_explain(provider, resp))
                why = f"{resp.status_code}"
            except (httpx.TimeoutException, httpx.TransportError) as e:
                if attempt >= tries:
                    raise ProviderError(f"{TEXT_PROVIDERS[provider]['name']} didn't answer in time after {attempt} tries ({e.__class__.__name__}).")
                why = e.__class__.__name__
            except ProviderError as e:
                if attempt >= tries:
                    raise
                why = str(e)
            # Retry-After if the provider sent one; otherwise exponential with up to 50% jitter, capped at 30 s
            # (60 s for rate limits, never under 10 s, so a burst of calls doesn't keep hitting the limit)
            limited = resp is not None and resp.status_code == 429
            base = min(60.0 if limited else 30.0, 2.0 * 2 ** (attempt - 1))
            wait = _retry_after(resp) or max(10.0 if limited else 0.0, base * random.uniform(1.0, 1.5))
            say(f"{TEXT_PROVIDERS[provider]['name']}: {why}, retry {attempt}/{tries - 1} in {wait:.0f}s")
            _sleep(wait, cancelled)
        text = re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).lstrip() if "<think>" in (text or "") else text
        out = _stitch(out, text) if out else text
        if not cut or json_mode or part == continues:
            if cut:
                say(f"{TEXT_PROVIDERS[provider]['name']}: reply still cut off at the output limit after {part} continuation(s)")
            break
        if cancelled and cancelled():
            raise ProviderCancelled()
        say(f"{TEXT_PROVIDERS[provider]['name']}: reply hit the output limit, asking it to continue ({part + 1}/{continues})")
        convo = list(messages) + [{"role": "assistant", "content": out},
                                  {"role": "user", "content": "Continue exactly where you stopped. Do not repeat anything or add commentary."}]
    return out


def _explain(provider: str, r: httpx.Response) -> str:
    try:
        j = r.json()
        e = j.get("error") if isinstance(j, dict) else None
        detail = (e.get("message") if isinstance(e, dict) else e) or r.text
        meta = (e.get("metadata") or {}) if isinstance(e, dict) else {}
        if meta.get("raw"):
            detail = f"{detail} {meta.get('raw')}"
    except Exception:
        detail = r.text
    return _explain_text(provider, r.status_code, str(detail))


def _explain_text(provider: str, s: int, detail: str) -> str:
    name = TEXT_PROVIDERS[provider]["name"]
    detail = (detail or "")[:300].replace("\n", " ")
    low = detail.lower()
    if provider == "openrouter":
        if s == 401 or "user not found" in low or "no auth" in low or "invalid api key" in low:
            return ("OpenRouter didn't accept the API key (401). Make a new key at openrouter.ai/settings/keys, "
                    "paste it under Settings → API keys, and click Test. Copy the whole key, starting with sk-or-.")
        if s == 402 or "credits" in low or "insufficient" in low:
            return ("OpenRouter says the account doesn't have enough credits for this model (402). Add credits at "
                    "openrouter.ai/settings/credits, or choose a model marked free in Settings → Model routing.")
        if "data policy" in low or "no endpoints found matching" in low:
            return ("OpenRouter has no provider for this model that matches your privacy settings. Free models usually "
                    "need it: open openrouter.ai/settings/privacy and allow the options for free models, or pick another model.")
        if "free-models-per-day" in low or ("free" in low and "per-day" in low):
            return ("You've hit OpenRouter's daily limit for free models. It resets each day, and is higher once the "
                    "account has bought some credits. Wait, add credits, or use a paid or local model for now.")
        if s == 429 or "rate limit" in low or "rate-limited" in low:
            return ("OpenRouter says this model is busy or rate-limited right now (429). Free models are shared by everyone "
                    "and fill up often. Wait a few minutes, raise the pause between calls in Settings, or pick another model.")
        if s == 404 or "no endpoints found" in low:
            return f"OpenRouter has no working provider for this model right now ({detail}). Pick another model in Settings."
        if "context length" in low or "context_length" in low or "maximum context" in low or "too many tokens" in low:
            return ("This chapter is too long for the model's memory (its context window). Pick a model with a bigger "
                    "context, or turn on Settings → Long chapters so it edits in parts.")
        if s in (502, 503) or "provider returned error" in low or "upstream" in low:
            return (f"The company OpenRouter sent this to had a problem ({s or 'error'}: {detail}). "
                    "That's usually temporary. Try again, or pick another model.")
    if s in (401, 403):
        return f"{name} rejected the API key ({s}). Check it under Settings → API keys."
    if provider == "nvidia" and (s == 404 or re.search(r"function|not found|not supported|inactive|unknown model", detail, re.I)):
        return (f"NVIDIA lists this model but doesn't host it for chat on your free key ({s}: {detail}). "
                "Pick another NVIDIA model (instruct/chat ones work best), and use Settings → Test to check it.")
    if s == 404:
        return f"{name} doesn't know that model ({detail}). Pick another in Settings."
    if s == 429:
        return f"{name} kept saying 'too many requests' after several retries. Wait a few minutes, or raise the pause between calls."
    if s == 400 and re.search(r"safety|blocked|content|policy", detail, re.I):
        return f"{name} refused this request on content grounds ({detail})."
    return f"{name} said {s or 'an error'}: {detail}"
