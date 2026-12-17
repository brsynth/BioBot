"""OpenAI models used by BioBot: chosen by administrators, listed with their prices, refreshed daily."""
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from psycopg2.extras import Json

from config import get_db_connection

# Last-resort model fallbacks used only when no suitable catalog model is available.
ROLES = {
    "main": ("Main model", "gpt-5.6-sol",
             "Constrained protocol code generation, cross-validation, deck binding and device layouts"),
    "light": ("Light model", "gpt-4o-mini", "Classification, quick checks and general hardware lists"),
    "documentation": ("Documentation model", "gpt-6-luna", "Finding and reading official device documentation, extracting programming constraints"),
}
UPDATE_MODES = {"off", "cheaper", "always"}
ROLE_USE_CASES = {
    "main": "code_generation",
    "light": "classification",
    "documentation": "document_research",
}
WEB_SEARCH_ROLES = {"main", "documentation"}
CAPABILITY_LEVELS = {"fast": 1, "balanced": 2, "high": 3, "flagship": 4}
ROLE_MIN_CAPABILITY = {"main": "high", "light": "fast", "documentation": "balanced"}
PRICING_URL = "https://developers.openai.com/api/docs/pricing"
MODEL_CATALOG_URL = "https://developers.openai.com/api/docs/models/all.md"
REFRESH_EVERY = timedelta(days=1)
CATALOG_SCHEMA_VERSION = 9
_cache = {"at": 0.0, "models": {}, "catalog": {}, "key": None}


def init_settings_tables(cursor):
    cursor.execute("""CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value JSONB NOT NULL,
                      updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")


def _read(cursor, key):
    init_settings_tables(cursor)  # also for installations started before this table existed
    cursor.execute("SELECT value FROM app_settings WHERE key = %s", (key,))
    row = cursor.fetchone()
    return row[0] if row else None


def _write(cursor, key, value):
    cursor.execute("""INSERT INTO app_settings (key, value) VALUES (%s, %s)
                      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()""", (key, Json(value)))


def _refresh_cache():
    """Read the administrator settings at most once a minute, never failing a request."""
    if time.monotonic() - _cache["at"] <= 60:
        return
    try:
        conn = get_db_connection()
        try:
            with conn, conn.cursor() as cursor:
                _cache["models"] = _read(cursor, "models") or {}
                _cache["catalog"] = _read(cursor, "openai_catalog") or {}
                stored = _read(cursor, "system_api_key")
                _cache["key"] = _cipher().decrypt(stored["cipher"].encode()).decode() if stored else None
        finally:
            conn.close()
    except Exception:
        pass
    _cache["at"] = time.monotonic()


def model_for(role):
    """The explicitly saved model, or the same recommendation shown in Administration."""
    _refresh_cache()
    chosen = _cache["models"].get(role)
    if chosen:
        return chosen
    models = _cache.get("catalog", {}).get("models", [])
    choices = _role_model_choices(role, models)
    recommended, _ = _role_recommendation(role, choices, models)
    return recommended or ROLES[role][1]


def _cipher():
    """System API key encryption, bound to this installation's secret."""
    import base64, hashlib
    from cryptography.fernet import Fernet
    from config import get_flask_secret_key
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"biobot-system-api-key:{get_flask_secret_key()}".encode()).digest()))


def system_api_key():
    """The installation-wide OpenAI key set by an administrator, used when a user has none."""
    _refresh_cache()
    return _cache["key"]


def set_system_api_key(value, actor):
    """Store (encrypted) or clear the installation-wide key; it is never returned, only its last characters."""
    from admin_console import audit
    if not isinstance(value, str) or (value and not re.fullmatch(r"sk-[A-Za-z0-9_\-]{20,300}", value.strip())):
        raise ValueError("Enter an OpenAI API key (sk-…), or leave it empty to remove the stored key.")
    value = value.strip()
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            if value:
                _write(cursor, "system_api_key", {"cipher": _cipher().encrypt(value.encode()).decode(), "last4": value[-4:]})
            else:
                cursor.execute("DELETE FROM app_settings WHERE key = 'system_api_key'")
            audit(cursor, actor, "set_system_api_key", "system_api_key", {"set": bool(value)})
    finally:
        conn.close()
    _cache["at"] = 0.0


def settings():
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            chosen, catalog = _read(cursor, "models") or {}, _read(cursor, "openai_catalog") or {}
            stored_key = _read(cursor, "system_api_key")
            updates = _read(cursor, "model_updates") or {}
    finally:
        conn.close()
    models = catalog.get("models", [])
    roles = []
    for role, (label, default, detail) in ROLES.items():
        choices = _role_model_choices(role, models)
        recommended, recommendation_basis = _role_recommendation(role, choices, models)
        default = recommended or default
        current = chosen.get(role) or default
        current_info = next((item for item in models if item["id"] == current), {"id": current})
        selectable_ids = set(choices)
        selectable_ids.add(current)
        selectable = sorted(selectable_ids, key=lambda model_id: model_id.casefold())
        roles.append({"role": role, "label": label, "detail": detail, "default": default,
                      "model": current, "is_configured": role in chosen,
                      "auto_update": updates.get(role, "off"), "choices": selectable,
                      "recommended_model": recommended,
                      "recommendation_basis": recommendation_basis,
                      "model_class": _model_class(current_info)})
    # The shipped reference cache is display-only, never used for eligibility,
    # recommendations, prices or automatic updates. Live metadata takes priority.
    by_id = {model_id: {"id": model_id, **info} for model_id, info in _description_seed().items()}
    for model_id, info in catalog.get("model_descriptions", {}).items():
        if _has_official_description(info):
            by_id[model_id] = {"id": model_id, **info}
    for item in models:
        model_id = item["id"]
        cached_description = by_id.get(model_id, {})
        by_id[model_id] = {**cached_description, **item}
        if not _has_official_description(item) and _has_official_description(cached_description):
            by_id[model_id].update({key: cached_description[key] for key in ("description", "description_source")})
    descriptions = {model_id: _model_description(model_id, by_id)
                    for role in roles for model_id in role["choices"]}
    return {"roles": roles, "descriptions": descriptions,
            "catalog": catalog, "system_key": {"last4": stored_key["last4"]} if stored_key else None}


def set_models(data, actor):
    from admin_console import audit
    if not isinstance(data, dict) or not data or set(data) - set(ROLES) - {"updates"}:
        raise ValueError("Unsupported model settings.")
    selections = {key: value for key, value in data.items() if key in ROLES}
    updates = data.get("updates", {})
    if not isinstance(updates, dict) or set(updates) - set(ROLES) or any(
            not isinstance(mode, str) or mode not in UPDATE_MODES for mode in updates.values()):
        raise ValueError("Choose off, cheaper, or always for each model update policy.")
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            _lock_model_settings(cursor)
            known = {item["id"] for item in (_read(cursor, "openai_catalog") or {}).get("models", [])}
            existing = _read(cursor, "models") or {}
            for role, model in selections.items():
                if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,80}", model):
                    raise ValueError("Invalid model name.")
                if known and model not in known and model not in (ROLES[role][1], existing.get(role)):
                    raise ValueError(f"{model} is not among the available OpenAI models.")
            if selections:
                _write(cursor, "models", {**(_read(cursor, "models") or {}), **selections})
            if updates:
                _write(cursor, "model_updates", {**(_read(cursor, "model_updates") or {}), **updates})
            audit(cursor, actor, "set_models", "models", data)
    finally:
        conn.close()
    _cache["at"] = 0.0


def _lock_model_settings(cursor):
    cursor.execute("SELECT pg_advisory_xact_lock(hashtext('biobot-model-settings'))")


def _official_source(info, field):
    source = info.get(field)
    domain = info.get("official_domain")
    if not isinstance(source, str):
        return False
    parsed = urlparse(source)
    host = (parsed.hostname or "").lower()
    if not isinstance(domain, str):
        # Read older OpenAI catalog entries created before provider domains were stored.
        return parsed.scheme == "https" and (host == "openai.com" or host.endswith(".openai.com"))
    domain = domain.lower().lstrip(".")
    return parsed.scheme == "https" and (host == domain or host.endswith("." + domain))


def _official_model_use_cases(info):
    """Use task labels only when the catalog provider verifies an official source."""
    uses = info.get("use_cases")
    if not isinstance(uses, list) or not _official_source(info, "use_cases_source"):
        return set()
    return {use for use in uses if isinstance(use, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,40}", use)}


def _text_generation_model(info):
    model_type = info.get("model_type")
    if model_type and model_type != "text_generation":
        return False
    if model_type and _official_source(info, "model_type_source"):
        return True
    # Compatibility for the current OpenAI catalog until it is refreshed with canonical metadata.
    return bool(_chat_model(info["id"]))


def _official_choice_class(info):
    value = info.get("model_class")
    if (isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", value)
            and _official_source(info, "class_source")):
        return value
    return None


# Compatibility for pre-metadata OpenAI catalogs. These are naming conventions,
# not recommendations or fixed model versions. Official metadata takes precedence.
_LEGACY_GENERAL_CLASSES = {"sol", "mini", "nano", "terra", "tera", "luna", "astra", "pro"}


def _legacy_general_class(info, classes=None):
    name = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", info["id"].casefold())
    match = re.fullmatch(r"gpt-\d+(?:\.\d+|o)?(?:-([a-z]+))?", name)
    if match and (not match[1] or match[1] in (_LEGACY_GENERAL_CLASSES | (classes or set()))):
        return match[1] or ("sol" if int(re.match(r"gpt-(\d+)", name)[1]) < 6 else None)
    return None


def _model_class(info):
    return _official_choice_class(info) or _legacy_general_class(info)


def _unqualified_general_model(info, classes=None):
    """Recognize undifferentiated general aliases in older/incomplete catalogs."""
    if _official_model_use_cases(info) or info.get("use_cases"):
        return False
    return bool(_legacy_general_class(info, classes)
                or re.fullmatch(r"gpt-\d+(?:\.\d+|o)?", info["id"].casefold()))


def _model_generation(info):
    """Comparable major generation within a vendor's model family, not a tier."""
    # Standard versioned GPT aliases remain comparable even when only some
    # entries have been enriched. Other providers use their documented family.
    match = re.match(r"(?:chat)?gpt-(\d+)(?:[.o-]|$)", info["id"].casefold())
    if match and info.get("official_domain", "openai.com") == "openai.com":
        return ("openai.com", "gpt"), int(match[1])
    family, generation = info.get("model_family"), info.get("generation")
    if (isinstance(family, str) and family and _official_source(info, "generation_source")
            and (isinstance(generation, str) or type(generation) is int)):
        match = re.fullmatch(r"\d+(?:\.\d+)*", str(generation))
        if match:
            return (info.get("official_domain") or "openai.com", family.casefold()), int(str(generation).split(".")[0])
    return None


def _capability_rank(info):
    level = info.get("capability_level")
    if level in CAPABILITY_LEVELS and _official_source(info, "capability_source"):
        return CAPABILITY_LEVELS[level]
    return 0


def _has_official_description(info):
    return (isinstance(info.get("description"), str) and bool(info["description"].strip())
            and _official_source(info, "description_source"))


def _description_seed():
    """A dated provider reference snapshot bundled for offline installations."""
    try:
        data = json.loads(Path(__file__).with_name("model_description_seed.json").read_text(encoding="utf-8"))
        return {model_id: {"description": description, "description_source": data["source"]}
                for model_id, description in data["descriptions"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _model_description(model_id, models):
    """Use a short vendor-backed description, or summarize known metadata."""
    info = models.get(model_id, {"id": model_id})
    family_id = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model_id)
    family = models.get(family_id, info)
    for item in (info, family):
        if _has_official_description(item):
            return " ".join(item["description"].split())[:350]
    parts = []
    uses = _official_model_use_cases(info) or _official_model_use_cases(family)
    if "general" in uses:
        parts.append("General-purpose model")
    task_labels = {"code_generation": "coding and code review", "document_research": "document research",
                   "classification": "classification"}
    if uses - {"general"}:
        parts.append("Suited to " + ", ".join(task_labels.get(use, use.replace("_", " "))
                                              for use in sorted(uses - {"general"})))
    level = _capability_rank(info) or _capability_rank(family)
    if level:
        parts.append({1: "Fast tier", 2: "Balanced capability", 3: "High capability", 4: "Flagship capability"}[level])
    for item in (info, family):
        if isinstance(item.get("web_search"), bool) and _official_source(item, "web_search_source"):
            parts.append("Web search supported" if item["web_search"] else "No web search support")
            break
    if parts:
        return ". ".join(parts) + "."
    if _unqualified_general_model(info) or _unqualified_general_model(family):
        return "General-purpose text generation. Detailed capabilities not yet documented in the local catalog."
    return "No official model description in the local catalog."


def _model_choice_group(info, use_cases, classes=None):
    """Keep the newest alias per family, class and relevant specialization."""
    generation = _model_generation(info)
    model_class = _official_choice_class(info) or _legacy_general_class(info, classes) or info["id"]
    specializations = () if "general" in use_cases else tuple(sorted(use_cases))
    return (generation[0] if generation else info.get("official_domain", "openai.com"),
            model_class, specializations)


def _role_eligible_model(role, item, stable_only=False, classes=None):
    if (item.get("status") in ("preview", "deprecated")
            or (stable_only and (item.get("status") != "stable"
                                 or not _official_source(item, "status_source")))
            or not _text_generation_model(item)
            or re.search(r"(?:^|-)(?:preview|beta|experimental)(?:-|$)|\d{4}-\d{2}-\d{2}$", item["id"])):
        return False
    try:
        if datetime.strptime(item.get("released_at") or "", "%Y-%m-%d").date() > datetime.now(timezone.utc).date():
            return False
    except (TypeError, ValueError):
        pass
    uses = _official_model_use_cases(item)
    if not ("general" in uses or ROLE_USE_CASES[role] in uses or _unqualified_general_model(item, classes)):
        return False
    if role in WEB_SEARCH_ROLES:
        # Unknown support must not hide a potentially suitable alias from manual
        # choices, but automatic selection requires verified web search support.
        return item.get("web_search") is True if stable_only else item.get("web_search") is not False
    return True


def _role_model_choices(role, models):
    """Latest eligible generation, with its general and task-specific tiers."""
    classes = {value for item in models if "general" in _official_model_use_cases(item)
               and (value := _official_choice_class(item))}
    eligible = [item for item in models if _role_eligible_model(role, item, classes=classes)]
    latest = {}
    for item in eligible:
        generation = _model_generation(item)
        if generation:
            family, major = generation
            latest[family] = max(major, latest.get(family, major))
    newest = {}
    for item in eligible:
        generation = _model_generation(item)
        if generation and generation[1] < latest[generation[0]]:
            continue
        group = _model_choice_group(item, _official_model_use_cases(item), classes)
        if group not in newest or _newer(item, newest[group]):
            newest[group] = item
    return sorted({item["id"] for item in newest.values()}, key=str.casefold)


def _recommended_model(role, choices, models):
    """Recommend a task-suitable tier without assuming particular model names."""
    task = ROLE_USE_CASES[role]
    minimum = CAPABILITY_LEVELS[ROLE_MIN_CAPABILITY[role]]
    classes = {value for item in models if "general" in _official_model_use_cases(item)
               and (value := _official_choice_class(item))}
    candidates = [item for item in models if item["id"] in choices
                  and _role_eligible_model(role, item, classes=classes)
                  and (role not in WEB_SEARCH_ROLES or item.get("web_search") is True)
                  and _capability_rank(item) >= minimum]
    if not candidates:
        return None
    # Prefer the smallest sufficient capability tier, then task specialization,
    # then low cost for equivalent capability. Recency breaks remaining ties.
    best_rank = min(_capability_rank(item) for item in candidates)
    candidates = [item for item in candidates if _capability_rank(item) == best_rank]
    matching = [item for item in candidates if task in _official_model_use_cases(item)]
    if matching:
        candidates = matching
    priced = [item for item in candidates if type(item.get("input")) in (int, float)
              and type(item.get("output")) in (int, float)]
    if priced:
        cheapest = min(item["input"] + item["output"] for item in priced)
        candidates = [item for item in priced if item["input"] + item["output"] == cheapest]
    best = candidates[0]
    for item in candidates[1:]:
        if _newer(item, best):
            best = item
    return best["id"]


def _role_recommendation(role, choices, models):
    """One recommendation for display and the unconfigured runtime default."""
    verified = _recommended_model(role, choices, models)
    if verified:
        return verified, "documented"
    return _advisory_recommendation(role, choices, models, ROLES[role][1])


def _advisory_recommendation(role, choices, models, current):
    """Best-effort advice when documented suitability is incomplete.

    Use evidenced capability first, even if web-search metadata is missing.
    If capability is unknown, relative token prices are a rough proxy for tiers,
    not evidence of performance. Keep the distinction visible to administrators.
    """
    candidates = [item for item in models if item["id"] in choices]
    if not candidates:
        return None, None
    minimum = CAPABILITY_LEVELS[ROLE_MIN_CAPABILITY[role]]
    task = ROLE_USE_CASES[role]

    def best(items):
        matching = [item for item in items if task in _official_model_use_cases(item)]
        items = matching or items
        winner = min(items, key=lambda item: item["id"].casefold())
        for item in items:
            if _newer(item, winner):
                winner = item
        return winner["id"]

    def price(item):
        return (item["input"] + item["output"] if all(
            type(item.get(key)) in (int, float) and item[key] >= 0
            for key in ("input", "output")) else None)

    sufficient = [item for item in candidates if _capability_rank(item) >= minimum]
    if sufficient:
        rank = min(map(_capability_rank, sufficient))
        return best([item for item in sufficient if _capability_rank(item) == rank]), "partial_capability"

    unknown = [item for item in candidates if not _capability_rank(item)]
    if not unknown:
        # None meets the desired capability: advise the strongest available,
        # without presenting it as meeting the requirement.
        rank = max(map(_capability_rank, candidates))
        return best([item for item in candidates if _capability_rank(item) == rank]), "below_target"

    prices = sorted({price(item) for item in unknown if price(item) is not None})
    if prices:
        # Relative tier, not a model name or provider-specific price threshold.
        # Main: upper-middle; Documentation: lower-middle; Light: least expensive.
        position = (minimum - 1) / (max(CAPABILITY_LEVELS.values()) - 1)
        target = prices[round(position * (len(prices) - 1))]
        return best([item for item in unknown if price(item) == target]), "relative_price"

    # With no meaningful comparative data, prefer the built-in fallback's tier
    # if possible; otherwise suggest an eligible alias provisionally.
    if current in {item["id"] for item in unknown}:
        return current, "limited_metadata"
    current_info = next((item for item in models if item["id"] == current), {"id": current})
    current_class = _model_class(current_info)
    same_class = [item for item in unknown if current_class and _model_class(item) == current_class]
    return best(same_class or unknown), "limited_metadata"


def _newer(candidate, current):
    """Compare official release dates and provider-neutral release sequences."""
    dates = []
    for index, item in enumerate((candidate, current)):
        try:
            if not _official_source(item, "released_at_source"):
                dates.append(None)
                continue
            released = datetime.strptime(item.get("released_at", ""), "%Y-%m-%d").date()
            if index == 0 and released > datetime.now(timezone.utc).date():
                return False
            dates.append(released)
        except (TypeError, ValueError):
            dates.append(None)
    if all(dates) and dates[0] != dates[1]:
        return dates[0] > dates[1]
    def release_order(item):
        if not _official_source(item, "release_order_source"):
            return ()
        value = item.get("release_order")
        if type(value) in (int, float):
            return (float(value),)
        if isinstance(value, str):
            numbers = re.findall(r"\d+", value)
            return tuple(int(part) for part in numbers) if numbers else ()
        return ()
    candidate_order, current_order = release_order(candidate), release_order(current)
    if candidate_order and current_order:
        return candidate_order > current_order
    # Provider-neutral fallback for catalogs that expose version numbers in model identifiers.
    candidate_version = tuple(int(part) for part in re.findall(r"\d+", candidate["id"]))
    current_version = tuple(int(part) for part in re.findall(r"\d+", current["id"]))
    return bool(candidate_version and current_version and candidate_version > current_version)


def _no_more_expensive(candidate, current):
    pairs = [(candidate.get(key), current.get(key)) for key in ("input", "output", "cached_input")]
    if pairs[-1] == (None, None):
        pairs.pop()  # neither model advertises a cached-input rate
    return all(type(new) in (int, float) and type(old) in (int, float) and 0 <= new <= old
               for new, old in pairs)


def _auto_updates(chosen, policies, models):
    """Return only newer same-class, available, stable models suitable for each task."""
    catalog = {item["id"]: item for item in models}
    changes = {}
    for role in ROLES:
        mode = policies.get(role, "off")
        # Unconfigured roles already follow the recommendation dynamically.
        if mode not in ("cheaper", "always") or role not in chosen:
            continue
        current = catalog.get(chosen[role], {"id": chosen[role]})
        model_class = _model_class(current)
        if not model_class:
            continue
        best = current
        for item in models:
            if (not _role_eligible_model(role, item, stable_only=True)
                    or _model_class(item) != model_class or not _newer(item, current)
                    or _model_choice_group(item, _official_model_use_cases(item))[-1]
                    != _model_choice_group(current, _official_model_use_cases(current))[-1]):
                continue
            if role != "light" and item.get("web_search") is not True:
                continue
            if mode == "cheaper" and not _no_more_expensive(item, current):
                continue
            if _newer(item, best):
                best = item
        if best["id"] != current["id"]:
            changes[role] = best["id"]
    return changes


def _apply_auto_updates(cursor, catalog):
    from admin_console import audit
    _lock_model_settings(cursor)
    chosen = _read(cursor, "models") or {}
    policies = _read(cursor, "model_updates") or {}
    changes = _auto_updates(chosen, policies, catalog["models"])
    if changes:
        _write(cursor, "models", {**chosen, **changes})
        for role, model in changes.items():
            audit(cursor, None, "auto_update_model", role, {
                "from": chosen.get(role) or ROLES[role][1], "to": model, "policy": policies[role]})
        _cache["at"] = 0.0


def _chat_model(model_id):
    """Text-generation models only, without dated snapshots (their alias is listed)."""
    return (re.match(r"(gpt-|o\d|chatgpt-)", model_id) and not re.search(r"\d{4}-\d{2}-\d{2}$", model_id)
            and not re.search(r"audio|realtime|tts|transcribe|image|search|embedding|moderation", model_id))


def _model_prices(model_id, prices):
    """Match dated snapshots to the published prices for their model family."""
    family = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model_id)
    exact, base = prices.get(model_id) or {}, prices.get(family) or {}
    result = {}
    for key in ("input", "cached_input", "output"):
        value = exact.get(key)
        if value is None:
            value = base.get(key)
        result[key] = float(value) if type(value) in (int, float) and 0 <= value < 10000 else None
    return result


def _parse_official_descriptions(content, source):
    """Handle both Markdown and server-rendered HTML model indexes."""
    descriptions = {}
    def add(model_id, description):
        description = " ".join(description.split())
        if description and len(description) <= 350:
            descriptions[model_id] = {"description": description, "description_source": source}

    for match in re.finditer(r"^[ \t]*-[ \t]+\[[^\]\n]+\]\((?:https://developers\.openai\.com)?/api/docs/models/([A-Za-z0-9._-]+)\.md\):[ \t]*([^\r\n]+)",
                             content, re.MULTILINE):
        add(*match.groups())
    if descriptions:
        return descriptions

    from bs4 import BeautifulSoup
    soup = BeautifulSoup(content, "html.parser")
    for link in soup.find_all("a", href=True):
        href = urlparse(link["href"])
        if href.netloc and not _official_source({"url": link["href"]}, "url"):
            continue
        match = re.fullmatch(r"/api/docs/models/([A-Za-z0-9._-]+?)(?:\.md)?/?", href.path)
        if not match:
            continue
        paragraph = link.find("p")
        if paragraph is None and link.parent:
            # Some index layouts put the model title link and description in
            # the same card rather than wrapping both in the anchor itself.
            if len(link.parent.find_all("a", href=True)) == 1:
                paragraph = link.parent.find("p")
        if paragraph:
            add(match[1], paragraph.get_text(" ", strip=True))
    return descriptions


def _fetch_official_descriptions():
    """Fetch OpenAI's public model index without an API/model call."""
    import requests
    last_error = None
    for url, accept in ((MODEL_CATALOG_URL, "text/markdown, text/plain"),
                        (MODEL_CATALOG_URL.removesuffix(".md"), "text/html")):
        try:
            response = requests.get(url, timeout=15, headers={"Accept": accept})
            response.raise_for_status()
            if not _official_source({"url": response.url}, "url"):
                raise ValueError("The model index redirected outside the official domain.")
            descriptions = _parse_official_descriptions(response.text, url)
            if descriptions:
                return descriptions
            last_error = ValueError("No model descriptions found in the official index.")
        except Exception as error:
            last_error = error
    raise last_error


def refresh_catalog(api_key, force=False):
    """List the OpenAI models this key can use and their official prices; at most once a day unless forced."""
    from openai import OpenAI
    conn = get_db_connection()
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext('openai-catalog'))")
            if not cursor.fetchone()[0]:
                return None  # another worker is refreshing
            previous = _read(cursor, "openai_catalog") or {}
            checked = previous.get("checked_at")
            if (not force and previous.get("schema_version") == CATALOG_SCHEMA_VERSION and checked
                    and datetime.now(timezone.utc) - datetime.fromisoformat(checked) < REFRESH_EVERY):
                return previous
            client = OpenAI(api_key=api_key, timeout=180, max_retries=0)
            chosen = set((_read(cursor, "models") or {}).values()) | {default for _, default, _ in ROLES.values()}
            available = {model.id for model in client.models.list().data}
            ids = sorted({model_id for model_id in available if _chat_model(model_id)} | (chosen & available))
            # Fetch the official descriptions independently of the LLM pricing lookup.
            description_error = None
            descriptions = previous.get("model_descriptions", {}).copy()
            try:
                descriptions.update(_fetch_official_descriptions())
            except Exception as error:
                description_error = f"{type(error).__name__}: {str(error)[:160]}"
            # Prices need a model call; if it fails (e.g. no credits), keep the last known prices.
            known, price_error = {item["id"]: item for item in previous.get("models", [])}, None
            try:
                response = client.responses.create(model=model_for("main"), tools=[{"type": "web_search"}], input=[
                    {"role": "system", "content": (
                        f"Read OpenAI's official API pricing page ({PRICING_URL}). Return ONLY JSON: "
                        '{"models": {"<model id>": {"input": number, "cached_input": number or null, "output": number, '
                        '"description": "short paraphrase of official positioning and strengths, or null", "description_source": "official URL or null", '
                        '"model_class": "officially documented class or null", "class_source": "official URL or null", '
                        '"capability_level": "fast|balanced|high|flagship or null", "capability_source": "official URL or null", '
                        '"model_type": "text_generation or another canonical type", "model_type_source": "official URL or null", '
                        '"model_family": "versioned model family, excluding tier or specialization", "generation": "major generation number or null", "generation_source": "official URL or null", '
                        '"release_order": "official model version/order or null", "release_order_source": "official URL or null", '
                        '"released_at": "YYYY-MM-DD or null", "released_at_source": "official URL or null", '
                        '"status": "stable|preview|deprecated or null", "status_source": "official URL or null", '
                        '"web_search": true or false or null, "web_search_source": "official URL or null", '
                        '"use_cases": ["general", "code_generation", "classification", "document_research", or other official specialization tags], '
                        '"use_cases_source": "official URL or null"}}} '
                        "with Standard-tier USD prices per 1M tokens. Return metadata for every supplied id; include a price only when the official page lists it. "
                        "For dated snapshots, also consult the official model page to find their model family and its published prices. "
                        "Include model-family prices under their undated ids. Never estimate a price. "
                        "Use official vendor model pages and changelogs for description, type, class, release order/date, stability, capability and web-search support. "
                        "For each model provide a concise one- or two-sentence English description (at most 35 words) explaining what it is best suited for, "
                        "including relevant strengths such as coding, web research, document understanding, reasoning, speed or visual use when documented. "
                        "Paraphrase the official model page and cite it in description_source. Do not invent capabilities. "
                        "Assign capability_level from official descriptions: fast for low-latency/simple tasks, balanced for routine work, "
                        "high for demanding code or research, and flagship only for the most complex reasoning. Cite capability_source; "
                        "never infer capability from price or recency. "
                        "For use_cases, mark broad-purpose models as general. Add task specialization tags only when official sources explicitly describe them; "
                        "represent constrained code generation, code review and cross-validation as code_generation, classification as classification, "
                        "and web research, reading manuals and extracting technical constraints as document_research; "
                        "Classify domain-specific models (e.g. clinical or healthcare models) as specialized unless explicitly documented as general-purpose. "
                        "Use the same model_family and major generation for tiers of one generation; report every general-purpose tier separately. "
                        "mark general only when the vendor describes broad general-purpose use, not merely because the model can answer unrelated prompts. "
                        "Use concise lowercase snake_case tags and cite the official source in use_cases_source. Never infer specialization from a model name. "
                        "Include metadata even when prices are unavailable. Keep named tiers separate. Only classify a differently named "
                        "model as equivalent when an official source establishes the equivalence; otherwise use null. Never infer release dates from knowledge cutoffs.")},
                    {"role": "user", "content": "Model ids: " + json.dumps(ids)},
                ])
                match = re.search(r"\{[\s\S]*\}", response.output_text or "")
                if not match:
                    raise ValueError("No model catalog returned by the pricing lookup.")
                prices = json.loads(match[0]).get("models")
                if not isinstance(prices, dict) or not prices or any(not isinstance(item, dict) for item in prices.values()):
                    raise ValueError("The model catalog lookup returned invalid data.")
            except Exception as error:
                prices, price_error = known, f"{type(error).__name__}: {str(error)[:160]}"
            # Partial lookup responses must not erase previously recorded metadata.
            prices = {
                model_id: {**known.get(model_id, {}), **(prices.get(model_id) or {})}
                for model_id in set(ids) | set(prices)
            }
            for model_id in ids:
                if model_id in descriptions:
                    prices[model_id].update(descriptions[model_id])
                elif not (prices[model_id].get("description") and _official_source(prices[model_id], "description_source")):
                    previous_info = known.get(model_id, {})
                    if previous_info.get("description") and _official_source(previous_info, "description_source"):
                        prices[model_id].update({key: previous_info[key] for key in ("description", "description_source")})
            models = [{"id": model_id, "official_domain": "openai.com", **_model_prices(model_id, prices),
                       **{key: (prices.get(model_id) or {}).get(key)
                          for key in ("description", "description_source", "model_class", "class_source", "capability_level", "capability_source",
                                      "model_type", "model_type_source", "model_family", "generation", "generation_source", "release_order", "release_order_source",
                                      "released_at", "released_at_source", "status", "status_source",
                                      "web_search", "web_search_source",
                                      "use_cases", "use_cases_source")}} for model_id in ids]
            use_case_metadata_complete = all(
                isinstance((prices.get(model_id) or {}).get("use_cases"), list)
                and "use_cases_source" in (prices.get(model_id) or {})
                and "description" in (prices.get(model_id) or {})
                and "description_source" in (prices.get(model_id) or {})
                and "capability_source" in (prices.get(model_id) or {})
                and "model_type_source" in (prices.get(model_id) or {})
                and "generation_source" in (prices.get(model_id) or {})
                and "release_order_source" in (prices.get(model_id) or {})
                and "released_at_source" in (prices.get(model_id) or {})
                and "status_source" in (prices.get(model_id) or {})
                and "web_search_source" in (prices.get(model_id) or {}) for model_id in ids)
            # Preserve the last successful lookup time; automatic attempts are scheduled separately.
            catalog = {"checked_at": previous.get("checked_at") if price_error else datetime.now(timezone.utc).isoformat(),
                       "schema_version": (CATALOG_SCHEMA_VERSION if use_case_metadata_complete and not price_error
                                          else previous.get("schema_version", 1)),
                       "source": PRICING_URL, "models": models, "price_error": price_error,
                       "model_descriptions": descriptions, "description_error": description_error}
            _write(cursor, "openai_catalog", catalog)
            if not price_error:
                _apply_auto_updates(cursor, catalog)
            _cache["at"] = 0.0
            return catalog
    finally:
        conn.close()


def start_daily_refresh(get_key):
    """Refresh the model list and prices once a day in the background when a server key is configured."""
    from daily_tasks import start_daily_task
    start_daily_task('openai-catalog', refresh_catalog, get_key)
