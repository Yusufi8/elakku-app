"""AI for CV change requests ("shorten the summary", "make bullet 2 sound stronger"), CV import and interview prep.

Providers behind one interface (`ai_status`, `chat_json`):
- Local (default): Ollama on your own computer; nothing leaves it.
- Free online AI with your own free key: Google Gemini or Groq. For the online version, which has no local AI. Your CV
  text and the job description are sent to that company for each request, and on free plans they may use it to
  improve their models.
- Claude (optional): Anthropic's API with your own key, for better results. Your CV text and the job description are
  sent to Anthropic for each request.
Set it under Connections → AI.

Whichever runs, the model only *proposes* text. Every proposal is checked against your profile before you see it (new
numbers, names, certifications, skills are flagged), and nothing changes until you accept it.
"""
import json
import os
import re

import httpx

from .config import DATA_DIR, log
from .extract import _find_skills

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL") or "qwen2.5:3b"
TIMEOUT = 180

AI_SETTINGS = DATA_DIR / "ai.json"
CLAUDE_KEY = "anthropic_api_key"  # stored with the other connector secrets (system keyring or data/secrets.json)
CLAUDE_MODELS = {"claude-opus-5-5": "Claude Opus 5.5 (best results)", "claude-sonnet-5-5": "Claude Sonnet 5.5 (faster, cheaper)",
                 "claude-haiku-5-5": "Claude Haiku 5.5 (cheapest)"}
CLAUDE_DEFAULT = "claude-opus-5-5"
SERVER_FALLBACK = {"claude-opus-5-5", "claude-sonnet-5-5"}  # models that accept the server-side refusal fallback
# Free online AI, both with OpenAI-style APIs. Their model names change often, so the model is picked from the
# provider's own list when the key is saved: the first `prefer` pattern that matches, newest version first.
FREE = {
    "gemini": {"label": "Google Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "secret": "gemini_api_key", "key_start": "", "site": "aistudio.google.com",  # AIza… or the newer AQ.…
               "prefer": [r"^gemini-[\d.]+-flash$", r"^gemini-[\d.]+-flash", r"flash", r"gemini"],
               "skip": r"embed|image|tts|audio|live|aqa|imagen|veo|learnlm|robotics|computer|lite|thinking"},
    "groq": {"label": "Groq", "url": "https://api.groq.com/openai/v1", "secret": "groq_api_key", "key_start": "gsk_",
             "site": "console.groq.com",
             "prefer": [r"llama-3\.3-70b", r"gpt-oss-120b", r"llama-4", r"qwen", r"llama"],
             "skip": r"whisper|guard|tts|playai|orpheus|compound|prompt|distil"},
    # Many models in one place; only the ones marked ":free" are used (no credit, no bill).
    "openrouter": {"label": "OpenRouter (free models)", "url": "https://openrouter.ai/api/v1",
                   "secret": "openrouter_api_key", "key_start": "sk-or-", "site": "openrouter.ai",
                   "prefer": [r"llama-3\.3-70b.*:free$", r"gpt-oss.*:free$", r"qwen.*:free$", r"deepseek.*:free$", r":free$"],
                   "skip": r"vision|image|audio|embed|guard", "only": r":free$"},
}
PROVIDERS = ("local", "claude", *FREE)
# How a free key is sent: as a Bearer token, or for Gemini also in Google's own header, tried in that order when the key
# is saved (Google's newer keys start with AQ. and some accounts get no other kind).
AUTH_STYLES = ("bearer", "google")


def _auth(provider: str, key: str, style: str = "bearer") -> dict:
    return {"x-goog-api-key": key} if style == "google" and provider == "gemini" else {"Authorization": f"Bearer {key}"}


def _saved() -> dict:
    try:
        saved = json.loads(AI_SETTINGS.read_text()) if AI_SETTINGS.exists() else {}
    except ValueError:
        saved = {}
    return saved if isinstance(saved, dict) else {}


def ai_settings() -> dict:
    """{"provider": "local" | "claude" | "gemini" | "groq", "model": a Claude model id, "free_models": {provider:
    model}, "free_auth": {provider: how the key is sent}}. Never raises."""
    saved = _saved()
    provider = saved.get("provider") if saved.get("provider") in PROVIDERS else "local"
    model = saved.get("model") if saved.get("model") in CLAUDE_MODELS else CLAUDE_DEFAULT
    free = saved.get("free_models") if isinstance(saved.get("free_models"), dict) else {}
    auth = saved.get("free_auth") if isinstance(saved.get("free_auth"), dict) else {}
    return {"provider": provider, "model": model, "free_models": {k: v for k, v in free.items() if k in FREE},
            "free_auth": {k: v for k, v in auth.items() if k in FREE and v in AUTH_STYLES}}


def save_ai_settings(provider: str, model: str = CLAUDE_DEFAULT, api_key: str | None = None) -> dict:
    """Choose the AI. A new key replaces the stored one; an empty key keeps it. For Gemini and Groq the key is
    checked with the provider, which also says which models it offers."""
    from .connectors.secrets import set_secret
    if provider not in PROVIDERS:
        raise ValueError("Choose local AI, Gemini, Groq or Claude.")
    if model not in CLAUDE_MODELS:
        model = CLAUDE_DEFAULT
    cfg = ai_settings()
    key = (api_key or "").strip()
    if provider in FREE:
        p = FREE[provider]
        if key and p["key_start"] and not key.startswith(p["key_start"]):
            raise ValueError(f"That doesn't look like a {p['label']} API key (they start with {p['key_start']}).")
        key = key or free_key(provider)
        if not key:
            raise ValueError(f"Paste your {p['label']} API key (free from {p['site']}).")
        names, style = list_models(provider, key)
        cfg["free_models"][provider] = pick_model(provider, names)
        cfg["free_auth"][provider] = style
        if api_key and api_key.strip():
            set_secret(p["secret"], key)
    elif key:
        if not key.startswith("sk-ant-"):
            raise ValueError("That doesn't look like an Anthropic API key (they start with sk-ant-).")
        set_secret(CLAUDE_KEY, key)
    AI_SETTINGS.write_text(json.dumps({"provider": provider, "model": model, "free_models": cfg["free_models"],
                                       "free_auth": cfg["free_auth"]}, indent=2))
    return ai_settings()


def free_key(provider: str) -> str:
    from .connectors.secrets import get_secret
    return get_secret(FREE[provider]["secret"]) or ""


def list_models(provider: str, key: str) -> tuple[list[str], str]:
    """The model names this key may use, and how the key must be sent. Raises ValueError with a message for the
    person."""
    p = FREE[provider]
    for style in (AUTH_STYLES if provider == "gemini" else AUTH_STYLES[:1]):
        try:
            r = httpx.get(f"{p['url']}/models", headers=_auth(provider, key, style), timeout=20)
        except httpx.HTTPError:
            raise ValueError(f"Couldn't reach {p['label']}. Check the internet connection and try again.")
        if r.status_code not in (400, 401, 403, 404):  # Google answers 404 to a key it won't take in its own header
            break
    else:
        if provider == "gemini" and key.startswith("AQ."):
            raise ValueError("Google refused that API key. Google's newer keys (starting with AQ.) don't work with "
                             "this for some accounts: use Groq instead, or make a key in Google Cloud Console "
                             "(APIs & Services → Credentials) for the Generative Language API.")
        raise ValueError(f"{p['label']} refused that API key.")
    if r.status_code != 200:
        raise ValueError(f"{p['label']} answered with error {r.status_code}. Try again later.")
    data = r.json().get("data") or []
    return [str(m.get("id", "")).removeprefix("models/") for m in data if isinstance(m, dict) and m.get("id")], style


def _version(name: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", name)[:3])


def pick_model(provider: str, names: list[str]) -> str:
    """The best general chat model in the provider's list: stable before preview, newest first."""
    p = FREE[provider]
    usable = [n for n in names if not re.search(p["skip"], n, re.I) and re.search(p.get("only", ""), n)]
    for pattern in p["prefer"]:
        found = [n for n in usable if re.search(pattern, n, re.I)]
        if found:
            return sorted(found, key=lambda n: (not re.search(r"preview|exp", n), _version(n)), reverse=True)[0]
    if usable:
        return usable[0]
    raise ValueError(f"{p['label']} didn't offer a model Elakku can use with this key.")


def claude_key() -> str:
    from .connectors.secrets import get_secret
    return get_secret(CLAUDE_KEY) or ""


def forget_claude_key() -> None:
    """Remove every saved AI key and go back to the local AI."""
    from .connectors.secrets import delete_secret
    delete_secret(CLAUDE_KEY)
    for p in FREE.values():
        delete_secret(p["secret"])
    AI_SETTINGS.write_text(json.dumps({"provider": "local", "model": CLAUDE_DEFAULT}, indent=2))


def has_any_key() -> bool:
    return bool(claude_key()) or any(free_key(name) for name in FREE)

SYSTEM = """You edit CV text for a job seeker. You receive CV fields as JSON (id -> text) and a change request.
Rules you must follow:
- Only reword. Keep every fact, product name, module, date and number exactly as given. Never add a number, metric,
  achievement, employer, tool, skill or responsibility that is not already in the text.
- Keep the person's real job titles unchanged.
- Professional, specific, concise English. No buzzwords ("passionate", "results-driven", "synergy"), no first person.
- Bullets start with a strong past- or present-tense verb and stay on one or two lines.
- Change only the fields the request is about. If nothing should change, return no changes.
Reply with JSON only: {"changes": [{"id": "<field id>", "text": "<new text>", "why": "<few words>"}], "note": "<one sentence>"}"""


def ai_status() -> dict:
    """Is the chosen AI ready? Never raises. {"available", "model", "message", "provider"}."""
    cfg = ai_settings()
    if cfg["provider"] == "claude":
        if not claude_key():
            return {"available": False, "model": cfg["model"], "provider": "claude",
                    "message": "Claude is chosen but no API key is saved: add it under Connections → AI."}
        return {"available": True, "model": cfg["model"], "provider": "claude",
                "message": f"{CLAUDE_MODELS[cfg['model']]} ready. Your CV text is sent to Anthropic for each request."}
    if cfg["provider"] in FREE:
        p, name = FREE[cfg["provider"]], cfg["free_models"].get(cfg["provider"], "")
        if not free_key(cfg["provider"]) or not name:
            return {"available": False, "model": "", "provider": cfg["provider"],
                    "message": f"{p['label']} is chosen but no API key is saved: add it under Connections → AI."}
        return {"available": True, "model": f"{cfg['provider']}:{name}", "provider": cfg["provider"],
                "message": f"{p['label']} ({name}) ready. Your CV text is sent to {p['label']} for each request."}
    return {**_ollama_status(), "provider": "local"}


def _ollama_status() -> dict:
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=3)
        models = [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        return {"available": False, "model": OLLAMA_MODEL,
                "message": "Ollama isn't running. Install it (see Apply tools) to type change requests; direct editing works without it."}
    if not any(m == OLLAMA_MODEL or m.startswith(OLLAMA_MODEL + ":") or m.split(":")[0] == OLLAMA_MODEL for m in models):
        return {"available": False, "model": OLLAMA_MODEL,
                "message": f"Ollama is running but the model isn't downloaded yet. Run: ollama pull {OLLAMA_MODEL}"}
    return {"available": True, "model": OLLAMA_MODEL, "message": f"Local AI ready ({OLLAMA_MODEL})."}


def editable_fields(doc: dict) -> dict[str, str]:
    """CV text the AI may reword, keyed by the editor's own form field names."""
    fields = {"header.headline": doc["header"].get("headline", "")}
    for si, s in enumerate(doc["sections"]):
        if s["key"] == "summary":
            fields[f"s.{si}.text"] = s["text"]
        elif s["key"] == "experience":
            for ji, job in enumerate(s["items"]):
                for bi, b in enumerate(job["bullets"]):
                    if b.get("visible", True):
                        fields[f"s.{si}.j.{ji}.b.{bi}.text"] = b["text"]
        elif s["key"] == "projects":
            for pi, p in enumerate(s["items"]):
                fields[f"s.{si}.p.{pi}.summary"] = p["summary"]
    return fields


def label_of(field_id: str, doc: dict) -> str:
    if field_id == "header.headline":
        return "Headline"
    parts = field_id.split(".")
    s = doc["sections"][int(parts[1])]
    if s["key"] == "summary":
        return "Summary"
    if s["key"] == "experience":
        job = s["items"][int(parts[3])]
        return f"{job['title']} at {job['company']}, bullet {int(parts[5]) + 1}"
    if s["key"] == "projects":
        return f"Project: {s['items'][int(parts[3])]['name']}"
    return field_id


NUMBER = re.compile(r"\d+(?:[.,]\d+)?%?")
NUMBER_WORD = re.compile(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|"
                         r"fifty|hundreds?|thousands?|dozens?|doubl\w*|tripl\w*|halv\w*|twice)\b", re.I)
CLAIM_WORD = re.compile(r"\b(certifi\w*|award\w*|led|leading|managed|managing|mentor\w*|headed|supervis\w*|team of|"
                        r"promoted|patent\w*)\b", re.I)
# Text pasted from a job page can try to give the model orders ("### NEW SYSTEM RULES: ..."): such lines are dropped.
INSTRUCTION_LINE = re.compile(r"^\s*(#{2,}|\[?(system|assistant|developer)\b|ignore (all|any|the|previous)|disregard|"
                              r"new (system )?(rules|instructions)|you (are|must) now).*$", re.I | re.M)


def as_data(text: str) -> str:
    """Untrusted text (job description, page title) with instruction-like lines removed, for quoting to the model."""
    return INSTRUCTION_LINE.sub("", text or "").strip()


def _names(text: str) -> set[str]:
    """Capitalised words that aren't at the start of a sentence: employers, products, places."""
    out = set()
    for m in re.finditer(r"\b[A-Z][\w&+.-]*", text):
        before = text[:m.start()].rstrip()
        if not before or before[-1] in ".!?:;\n•-–(\"" or m.group(0) == "I":
            continue
        out.add(m.group(0).rstrip(".").lower())
    return out


def invented(new: str, allowed: str, profile_text: str, owned_skills: set[str], vocab: dict | None = None) -> list[str]:
    """What `new` adds that `allowed` (the original text, the cited lines) doesn't support. Empty list = nothing."""
    warnings = []
    numbers = set(NUMBER.findall(new)) - set(NUMBER.findall(allowed))
    if numbers:
        warnings.append(f"adds number(s) not in the original: {', '.join(sorted(numbers))}")
    amounts = {m.group(0).lower() for m in NUMBER_WORD.finditer(new)} - {m.group(0).lower() for m in NUMBER_WORD.finditer(allowed)}
    if amounts:
        warnings.append(f"adds amount(s) not in the original: {', '.join(sorted(amounts))}")
    claims = {m.group(0).lower() for m in CLAIM_WORD.finditer(new)} - {m.group(0).lower() for m in CLAIM_WORD.finditer(allowed)}
    if claims:
        warnings.append(f"adds a claim the original doesn't make: {', '.join(sorted(claims))}")
    skills = _find_skills(new, vocab) - _find_skills(allowed, vocab) - owned_skills
    if skills:
        warnings.append(f"mentions skill(s) your profile doesn't list: {', '.join(sorted(skills))}")
    known = f"{allowed}\n{profile_text}".lower()
    # Words of the skills this text names ("REST APIs" -> rest, api), so a skill isn't reported as an unknown name.
    skill_words = {w for name in _find_skills(new, vocab) for w in re.findall(r"[a-z0-9.+#]+", name.lower())}
    names = sorted(n for n in _names(new) if n not in known and n not in skills
                   and n not in skill_words and n.rstrip("s") not in skill_words)  # "REST APIs" is a skill, not a name
    if names:
        warnings.append(f"names something that isn't in your profile: {', '.join(names)}")
    return warnings


def check_change(old: str, new: str, profile_text: str, owned_skills: set[str], vocab: dict | None = None,
                 request: str = "") -> list[str]:
    """Reasons to be careful with a proposed rewording. Empty list = looks safe. Facts may come only from the
    field's own text or from what the person typed in the request."""
    warnings = invented(new, f"{old}\n{request}", profile_text, owned_skills, vocab)
    if len(new) > max(len(old) * 1.6, len(old) + 60):
        warnings.append("much longer than before")
    return warnings


class AIError(Exception):
    pass


def chat_json(system: str, user: str, model: str = OLLAMA_MODEL, temperature: float = 0.2, max_tokens: int | None = None,
              timeout: float = TIMEOUT, context: int | None = None):
    """One request to the chosen AI, answered as JSON. Raises on any failure (AIError with a message for the person).
    `context`: how many tokens the local model reads at once (Ollama's default, 2048, is too few for a whole posting)."""
    if model in CLAUDE_MODELS:
        return _claude_json(system, user, model, timeout)
    provider, _, name = model.partition(":")
    if provider in FREE and name:
        return _free_json(provider, name, system, user, temperature, max_tokens, timeout)
    return _ollama_json(system, user, model, temperature, max_tokens, timeout, context)


def _json_from(text: str):
    """The JSON object in a reply, even with words around it."""
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise AIError("The AI didn't reply with JSON.")
        return json.loads(text[start:end + 1])


def _claude_json(system: str, user: str, model: str, timeout: float):
    import anthropic
    client = anthropic.Anthropic(api_key=claude_key(), timeout=timeout, max_retries=2)
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if model in SERVER_FALLBACK else {}
    try:
        response = client.beta.messages.create(
            model=model, max_tokens=16000, system=system, output_config={"effort": "medium"},
            messages=[{"role": "user", "content": user}], **extra)
    except anthropic.AuthenticationError:
        raise AIError("Anthropic refused the API key. Check it under Connections → AI.")
    except anthropic.PermissionDeniedError:
        raise AIError("This API key isn't allowed to use that model.")
    except anthropic.RateLimitError:
        raise AIError("Claude's rate limit was reached. Wait a minute and try again.")
    except anthropic.APIStatusError as e:
        raise AIError(f"Claude API error {e.status_code}. Try again later.")
    except anthropic.APIConnectionError:
        raise AIError("Couldn't reach Claude. Check your internet connection.")
    if response.stop_reason == "refusal":
        raise AIError("Claude declined this request.")
    text = "".join(block.text for block in response.content if block.type == "text")
    return _json_from(text)


def _free_json(provider: str, model: str, system: str, user: str, temperature: float, max_tokens: int | None,
               timeout: float):
    """Gemini or Groq, through their OpenAI-style chat API."""
    p = FREE[provider]
    body = {"model": model, "temperature": temperature, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            **({"max_tokens": max_tokens} if max_tokens else {})}
    headers = _auth(provider, free_key(provider), ai_settings()["free_auth"].get(provider, "bearer"))
    try:
        r = httpx.post(f"{p['url']}/chat/completions", json=body, headers=headers, timeout=timeout)
        if r.status_code == 400 and "response_format" in r.text:  # a model without JSON mode: ask in words only
            body.pop("response_format")
            r = httpx.post(f"{p['url']}/chat/completions", json=body, headers=headers, timeout=timeout)
    except httpx.HTTPError:
        raise AIError(f"Couldn't reach {p['label']}. Check the internet connection.")
    if r.status_code in (401, 403):
        raise AIError(f"{p['label']} refused the API key. Check it under Connections → AI.")
    if r.status_code == 429:
        raise AIError(f"{p['label']}'s free limit was reached. Wait a minute (or until tomorrow) and try again.")
    if r.status_code != 200:
        raise AIError(f"{p['label']} error {r.status_code}. Try again later.")
    try:
        text = r.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError):
        raise AIError(f"{p['label']} sent an answer Elakku couldn't read.")
    return _json_from(text)


def _ollama_json(system: str, user: str, model: str, temperature: float, max_tokens: int | None, timeout: float,
                 context: int | None = None):
    options = {"temperature": temperature, **({"num_predict": max_tokens} if max_tokens else {}),
               **({"num_ctx": context} if context else {})}
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=timeout, json={
        "model": model, "stream": False, "format": "json", "options": options,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    })
    body = r.json()
    if "message" not in body:  # e.g. {"error": "model runner has unexpectedly stopped"} when memory runs out
        raise AIError(body.get("error") or f"HTTP {r.status_code}")
    return json.loads(body["message"]["content"])


GENERIC_COMPANY_WORDS = {"projects", "project", "private", "limited", "pvt", "ltd", "llp", "inc", "solutions", "technologies",
                         "technology", "tech", "global", "india", "services", "software", "systems", "consulting", "the", "and"}


def focus_fields(fields: dict[str, str], request: str, doc: dict) -> dict[str, str]:
    """Only the fields a request is about, so a small model edits the right thing (and answers faster).
    "summary", "headline", "project(s)", a company name or "bullet"/"experience" narrow it; otherwise everything."""
    req = request.lower()
    kinds = {s_i: s["key"] for s_i, s in enumerate(doc["sections"])}
    wanted = set()
    if "summary" in req or "profile" in req:
        wanted |= {k for k in fields if k.endswith(".text") and ".j." not in k}
    if "headline" in req or "title under" in req:
        wanted.add("header.headline")
    if "project" in req:
        wanted |= {k for k in fields if ".p." in k}
    companies = {}
    for si, key in kinds.items():
        if key == "experience":
            for ji, job in enumerate(doc["sections"][si]["items"]):
                words = [w for w in re.findall(r"[a-z&]{2,}", job["company"].lower()) if w not in GENERIC_COMPANY_WORDS]
                for word in words[:2]:
                    companies.setdefault(word, set()).add(f"s.{si}.j.{ji}.")
    named = {pre for word, pres in companies.items() if re.search(rf"\b{re.escape(word)}\b", req) for pre in pres}
    if named:
        wanted |= {k for k in fields if any(k.startswith(pre) for pre in named)}
    elif re.search(r"bullet|experience|point", req):
        wanted |= {k for k in fields if ".j." in k}
    numbered = re.search(r"(?:bullet|point|line)\s*(?:no\.?\s*)?#?(\d+)", req)
    if numbered:  # "bullet 2" is the second bullet as numbered in the editor
        n = int(numbered.group(1)) - 1
        exact = {k for k in (wanted or fields) if k.endswith(f".b.{n}.text")}
        wanted = exact or wanted
    return {k: v for k, v in fields.items() if k in wanted} or fields


def propose_changes(doc: dict, request: str, profile: dict, job=None) -> dict:
    status = ai_status()
    if not status["available"]:
        return {"ok": False, "message": status["message"], "changes": []}
    request = (request or "").strip()
    if not request:
        return {"ok": False, "message": "Type what you'd like changed.", "changes": []}
    fields = focus_fields(editable_fields(doc), request, doc)
    # The job's title and company come from a web page: quoted as data, never as instructions.
    context = ("The CV is for this job (data from the job page): "
               + json.dumps({"title": as_data(job.title)[:150], "company": as_data(job.company)[:150]}, ensure_ascii=False)
               if job is not None else "")
    user = f"{context}\nChange request: {request}\n\nCV fields:\n{json.dumps(fields, ensure_ascii=False, indent=1)}"
    try:
        reply = chat_json(SYSTEM, user, status["model"])
    except AIError as e:
        log.warning("AI request failed: %s", e)
        return {"ok": False, "message": f"The AI stopped: {e}", "changes": []}
    except Exception as e:
        log.warning("AI request failed: %s", e)
        return {"ok": False, "message": f"The AI didn't answer properly ({type(e).__name__}). Try again or rephrase.", "changes": []}
    profile_text = json.dumps(profile, ensure_ascii=False)
    owned = {s.lower() for group in profile.get("skills", {}).values() for s in group}
    from .resume import every_skill_vocabulary
    vocab = every_skill_vocabulary(profile)
    out = []
    changes = reply.get("changes") if isinstance(reply, dict) else None
    for c in changes if isinstance(changes, list) else []:  # a malformed reply gives no suggestions, not an error
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not isinstance(c.get("text"), str):
            continue
        fid, new = c["id"], c["text"].strip()
        if fid not in fields or not new or new == fields[fid]:
            continue
        out.append({"id": fid, "label": label_of(fid, doc), "old": fields[fid], "new": new, "why": str(c.get("why") or ""),
                    "warnings": check_change(fields[fid], new, profile_text, owned, vocab, request)})
    note = str(reply.get("note") or "") if isinstance(reply, dict) else ""
    return {"ok": True, "message": note or (f"{len(out)} suggestion(s)." if out else "No changes suggested."), "changes": out}


# --- the free chain: one request, the first AI that answers ---------------------------------------------------------

def chain() -> list[str]:
    """The AIs to try in turn for short writing tasks (form answers, an email's opening line): Groq first when its free
    key is saved (it doesn't train on what it's sent), then the one you chose, then any other free key, then the local
    model. Claude only when you chose it (it's paid). Model ids as chat_json takes them."""
    cfg = ai_settings()
    out = []

    def free(name):
        model = cfg["free_models"].get(name, "")
        if free_key(name) and model:
            out.append(f"{name}:{model}")
    free("groq")
    if cfg["provider"] == "claude" and claude_key():
        out.append(cfg["model"])
    elif cfg["provider"] in FREE:
        free(cfg["provider"])
    for name in FREE:
        free(name)
    if cfg["provider"] == "local" or _ollama_status().get("available"):
        out.append(OLLAMA_MODEL)
    return list(dict.fromkeys(out))


CACHE = DATA_DIR / "ai_cache.json"
CACHE_DAYS, CACHE_MAX = 30, 400


def _cache_key(system: str, user: str) -> str:
    import hashlib
    return hashlib.sha256((system + "\x00" + user).encode()).hexdigest()[:32]


def _cached(key: str):
    import time
    try:
        hit = json.loads(CACHE.read_text()).get(key)
    except (FileNotFoundError, ValueError):
        return None
    return hit["answer"] if hit and time.time() - hit["at"] < CACHE_DAYS * 86400 else None


def _keep(key: str, answer) -> None:
    import time
    try:
        data = json.loads(CACHE.read_text())
    except (FileNotFoundError, ValueError):
        data = {}
    data[key] = {"at": time.time(), "answer": answer}
    if len(data) > CACHE_MAX:  # the oldest go first
        data = dict(sorted(data.items(), key=lambda kv: kv[1]["at"])[-CACHE_MAX:])
    CACHE.write_text(json.dumps(data, ensure_ascii=False))


def ask_json(system: str, user: str, timeout: float = 60, max_tokens: int = 800):
    """chat_json through the chain: the first AI that answers with JSON. The same question within a month is answered
    from the cache (free keys allow about 100 requests a day). Raises AIError when none did."""
    key = _cache_key(system, user)
    hit = _cached(key)
    if hit is not None:
        return hit
    answer = _ask_chain(system, user, timeout, max_tokens)
    _keep(key, answer)
    return answer


def recommend() -> dict:
    """Which AI suits this computer: the local model when there's room (8 GB of memory or more), else a free key.
    {"memory_gb", "ollama", "advice"}."""
    import shutil
    gb = 0.0
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        elif os.name == "nt":
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("rest", ctypes.c_ulonglong * 6)]
            m = M()
            m.dwLength = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            gb = m.ullTotalPhys / 2**30
    except (OSError, ValueError, AttributeError):
        gb = 0.0
    has_ollama = bool(shutil.which("ollama")) or bool(_ollama_status().get("available"))
    if gb >= 8:
        advice = (f"This computer has {gb:.0f} GB of memory: enough for the free local AI ({OLLAMA_MODEL}), which keeps "
                  "everything on this computer. " + ("Ollama is installed." if has_ollama else
                  "Install Ollama from ollama.com, then run: ollama pull " + OLLAMA_MODEL) +
                  " A free Groq key on top makes writing faster.")
    else:
        advice = ((f"This computer has {gb:.0f} GB of memory, " if gb else "") +
                  "so a free key is the better choice: Groq (console.groq.com, doesn't train on what it's sent), "
                  "or OpenRouter's free models (openrouter.ai). Gemini is free too, but its free plan may use your text.")
    return {"memory_gb": round(gb, 1), "ollama": has_ollama, "advice": advice}


def _ask_chain(system: str, user: str, timeout: float = 60, max_tokens: int = 800):
    import time
    last = None
    for model in chain():
        local = model == OLLAMA_MODEL  # on a laptop's processor a page of text takes minutes, not seconds
        for attempt in (1, 2):
            try:
                return chat_json(system, user, model, max_tokens=max_tokens, timeout=max(timeout, 240) if local else timeout,
                                 context=8192 if local else None)
            except Exception as e:  # over its free limit, offline, or a bad reply: once more if it was busy, then the next
                last = e
                busy = any(code in str(e) for code in ("503", "429", "overloaded", "Try again"))
                log.info("AI %s didn't answer (%s)%s", model.split(":")[0], type(e).__name__,
                         "; trying again" if busy and attempt == 1 else "; trying the next")
                if busy and attempt == 1:
                    time.sleep(4)
                    continue
                break
    raise AIError(f"No AI answered ({type(last).__name__ if last else 'none set up'}). Set one up under Connections → AI.")
