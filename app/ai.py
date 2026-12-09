"""AI for the tracker — same providers, keys file and local-server presets as Manuscript Editor.

  * Cloud: app/cloud.py (shared with Manuscript Editor). Keys in <data>/keys.json, never in the database or git.
  * Local: any OpenAI-compatible server (LM Studio, Ollama, MLX, llama.cpp) — same presets as the other apps.
  * One "provider + model" choice in Settings drives every AI feature here (they're all short, structured jobs).
"""
from __future__ import annotations

import json, os, re
from pathlib import Path

import httpx

from . import db, cloud

LOCAL_PRESETS = {  # same as Manuscript Editor's local.PRESETS
    "lmstudio": "http://127.0.0.1:1234/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "mlx_lm": "http://127.0.0.1:8080/v1",
    "llamacpp": "http://127.0.0.1:8081/v1",
}
PRESET_NAMES = {"lmstudio": "LM Studio", "ollama": "Ollama", "mlx_lm": "MLX (mlx_lm.server)", "llamacpp": "llama.cpp server"}


class AIError(Exception):
    pass


def settings(con) -> dict:
    preset = db.get_setting(con, "ai_local_preset", "lmstudio")
    return {"provider": db.get_setting(con, "ai_provider", ""), "model": db.get_setting(con, "ai_model", ""),
            "local": {"preset": preset, "base_url": db.get_setting(con, "ai_local_base_url", "") or LOCAL_PRESETS.get(preset, LOCAL_PRESETS["lmstudio"])}}


# ---------------------------------------------------------------- local server

def _offline(url: str) -> str:
    if ":1234" in url:
        return f"Can't reach LM Studio at {url}. In LM Studio, open the Developer tab and start the server."
    if ":11434" in url:
        return f"Can't reach Ollama at {url}. Open the Ollama app (or run `ollama serve`)."
    return f"No LLM server reachable at {url}."


def local_models(base_url: str) -> list[str]:
    try:
        r = httpx.get(base_url.rstrip("/") + "/models", headers={"Authorization": "Bearer local"}, timeout=8)
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))
    except httpx.ConnectError:
        raise AIError(_offline(base_url))
    except Exception as e:
        raise AIError(f"{_offline(base_url)} ({e.__class__.__name__})")


def _local_complete(base_url, model, system, user, max_tokens, json_mode):
    body = {"model": model, "max_tokens": max_tokens, "temperature": 0.3 if json_mode else 0.7,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    try:
        r = httpx.post(base_url.rstrip("/") + "/chat/completions", json=body, headers={"Authorization": "Bearer local"},
                       timeout=httpx.Timeout(300, connect=10))
    except httpx.ConnectError:
        raise AIError(_offline(base_url))
    except httpx.ReadTimeout:
        raise AIError("The local model stopped responding (timed out). A smaller model may help.")
    if r.status_code >= 400:
        raise AIError(f"The local server said {r.status_code}: {r.text[:300]}")
    msg = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return msg


# ---------------------------------------------------------------- one call for every feature

def complete(con, system: str, user: str, *, json_mode=False, max_tokens=1500) -> str:
    s = settings(con)
    if not s["provider"] or not s["model"]:
        raise AIError("AI isn't set up yet — choose a provider and model in Settings → AI models.")
    if s["provider"] == "local":
        text = _local_complete(s["local"]["base_url"], s["model"], system, user, max_tokens, json_mode)
    else:
        try:
            text = cloud.complete(s["provider"], s["model"], system, [{"role": "user", "content": user}],
                                  max_tokens=max_tokens, json_mode=json_mode, policy={"max_retries": 3, "timeout_seconds": 120})
        except cloud.ProviderError as e:
            raise AIError(str(e))
    return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def complete_json(con, system: str, user: str, max_tokens=1500) -> dict:
    text = complete(con, system + "\nReply with ONLY a JSON object: no prose, no code fences.", user,
                    json_mode=True, max_tokens=max_tokens)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise AIError("The model didn't return usable JSON. Try again, or pick a different model.")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        raise AIError("The model's JSON was malformed. Try again, or pick a different model.")


def all_models(con) -> dict:
    """Models from the local server plus every cloud provider with a saved key, with free/paid notes."""
    s = settings(con)
    out, errors = [], {}
    try:
        for m in local_models(s["local"]["base_url"]):
            out.append({"provider": "local", "model": m, "cost": "free", "note": f"Runs on your Mac ({PRESET_NAMES.get(s['local']['preset'], 'local server')})"})
    except AIError as e:
        errors["local"] = str(e)
    for p in cloud.TEXT_PROVIDERS:
        if not cloud.get_key(p):
            continue
        try:
            ids, info = cloud.list_models_detailed(p)
            for m in ids:
                if re.search(r"embed|whisper|tts|speech|transcri|audio|realtime|guard|moderation|rerank|image|dall|sora|veo|imagen|lyria|music|video", m, re.I):
                    continue
                d = info.get(m, {})
                out.append({"provider": p, "model": m, "cost": d.get("cost", "paid"), "note": d.get("note", "")})
        except cloud.ProviderError as e:
            errors[p] = str(e)
    out.sort(key=lambda x: (x["cost"] != "free", x["provider"] != "local", x["provider"], x["model"]))
    return {"models": out, "errors": errors}


# ---------------------------------------------------------------- import keys from the sibling apps

SIBLINGS = [
    ("Manuscript Editor", ["~/Documents/Manuscript Editor Data"]),
]


def import_from_siblings(con) -> dict:
    """Copy API keys and the local-server address from Manuscript Editor. Read-only for it."""
    got_keys, found, got_local = [], [], False
    for app_name, dirs in SIBLINGS:
        for d in dirs:
            data = Path(os.path.expanduser(d))
            if not data.is_dir():
                continue
            found.append(app_name)
            kp = data / "keys.json"
            if kp.exists():
                try:
                    for prov, key in json.loads(kp.read_text()).items():
                        if prov in cloud.TEXT_PROVIDERS and key and not cloud.get_key(prov):
                            cloud.set_key(prov, key)
                            got_keys.append(cloud.TEXT_PROVIDERS[prov]["name"])
                except Exception:
                    pass
            for fn in ("model_registry.json", "settings.json"):
                p = data / fn
                if not p.exists() or got_local:
                    continue
                try:
                    j = json.loads(p.read_text())
                    loc = (j.get("llm") or {}).get("settings") if fn == "model_registry.json" else j.get("local")
                    if loc and loc.get("base_url"):
                        db.set_setting(con, "ai_local_base_url", loc["base_url"])
                        db.set_setting(con, "ai_local_preset", loc.get("preset") or "lmstudio")
                        got_local = True
                except Exception:
                    pass
            break
    if not found:
        raise AIError("Couldn't find Manuscript Editor's data on this computer.")
    return {"found": found, "keys": sorted(set(got_keys)), "local": got_local}


# ---------------------------------------------------------------- features

def suggest_book(con, book: dict, existing_tags: dict) -> dict:
    system = ("You are a fiction marketing assistant for an indie author who publishes on Amazon KDP and serial platforms. "
              "Given a book's details, suggest metadata readers and Amazon search would use. Reuse the author's existing tag "
              "names when they fit, so the library stays consistent.")
    user = json.dumps({
        "title": book.get("title"), "subtitle": book.get("subtitle"), "series": book.get("series_title"),
        "pen_name": book.get("pen"), "current_genre": book.get("genre"), "current_subgenre": book.get("subgenre"),
        "blurb": (book.get("blurb") or "")[:5000], "notes": (book.get("notes") or "")[:1500],
        "existing_tags": existing_tags,
        "return_format": {"genre": "string", "subgenre": "string", "tropes": ["3-8 tropes"], "themes": ["2-5 themes"],
                          "heat": "one of: Closed door, Sweet, Steamy, Explicit, Dark",
                          "keywords": ["exactly 7 KDP backend keyword phrases, each under 50 characters, not repeating title words"]},
    }, ensure_ascii=False)
    out = complete_json(con, system, user)
    clean = lambda v: [str(x).strip() for x in (v if isinstance(v, list) else [v] if v else []) if str(x).strip()]
    return {"genre": str(out.get("genre") or "").strip(), "subgenre": str(out.get("subgenre") or "").strip(),
            "trope": clean(out.get("tropes"))[:10], "theme": clean(out.get("themes"))[:8],
            "heat": clean(out.get("heat"))[:1], "keyword": clean(out.get("keywords"))[:7]}


def suggest_category(con, vendor: str, description: str, amount, categories: list[str]) -> dict:
    system = "You categorize an indie author-publisher's business expenses for their tax records."
    user = json.dumps({"vendor": vendor, "description": description, "amount": amount, "categories": categories,
                       "return_format": {"category": "one value copied exactly from categories",
                                         "level": "business | book | series", "reason": "under 15 words"}})
    out = complete_json(con, system, user, 300)
    cat = out.get("category")
    if cat not in categories:
        low = {c.lower(): c for c in categories}
        cat = low.get(str(cat).lower(), "Other" if "Other" in categories else categories[0])
    lvl = out.get("level") if out.get("level") in ("business", "book", "series") else "business"
    return {"category": cat, "level": lvl, "reason": str(out.get("reason") or "")}
