"""Per-user configuration for the portable Windows companion."""
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from copy import deepcopy


def state_dir():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "MiniTooDesktopCompanionRC2"


def official_child_environment():
    """Run installed clients with their existing login and inherited network settings."""
    omitted = {"OPENAI_API_KEY", "CODEX_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY",
               "ANTHROPIC_API_KEY"}
    return {name: value for name, value in os.environ.items() if name.upper() not in omitted}


DEFAULT_PAGES = [
    dict(id=key, kind=key, enabled=key == "quota", seconds=45, item="", title="")
    for key in ("quota", "codex", "antigravity", "hardware", "clock")
]


def defaults():
    return dict(address="", codex="", agy="", codex_enabled=True, agy_enabled=True,
                agy_sources={"@future": False, "@gemini": True, "@claude": True},
                use_existing_ants_proxy=False, rotate=False, autostart=False,
                auto_connect=False, refresh=60, hardware_refresh=45, threshold=15,
                language="auto", configured=False, pages=deepcopy(DEFAULT_PAGES))


def load_settings(path):
    config = defaults()
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if not isinstance(stored, dict):
        return config
    for key, default in config.items():
        if key in stored and type(stored[key]) is type(default):
            config[key] = stored[key]
    if config["address"] and not re.fullmatch(r"[A-F0-9]{12}", config["address"]):
        config["address"] = ""
    if config["language"] not in ("auto", "en", "zh"):
        config["language"] = "auto"
    for key, lo, hi in (("refresh", 30, 3600), ("hardware_refresh", 10, 600), ("threshold", 0, 100)):
        config[key] = min(hi, max(lo, config[key]))
    config["agy_sources"] = {key: value for key, value in config["agy_sources"].items()
                             if type(value) is bool}
    ids = set()
    pages = []
    for page in config["pages"]:
        if (
            isinstance(page, dict) and type(page.get("id")) is str and page["id"] not in ids
            and page.get("kind") in {item["id"] for item in DEFAULT_PAGES} | {"image"}
            and type(page.get("item")) is str and type(page.get("title")) is str
            and type(page.get("enabled")) is bool
            and type(page.get("seconds")) is int and 10 <= page["seconds"] <= 600
        ):
            pages.append(page)
            ids.add(page["id"])
    config["pages"] = pages + [page for page in deepcopy(DEFAULT_PAGES) if page["id"] not in ids]
    return config


def save_settings(path, config):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp",
                            dir=path.parent, delete=False) as temporary:
        scratch = Path(temporary.name)
        json.dump(config, temporary, ensure_ascii=False, indent=2)
    try:
        scratch.replace(path)
    finally:
        scratch.unlink(missing_ok=True)


def group_gate(name):
    name = " ".join(name.casefold().split())
    if name == "gemini models":
        return "@gemini"
    if name == "claude and gpt models":
        return "@claude"
    return "@future"


def sources_enabled(config, provider):
    if provider == "codex":
        return config["codex_enabled"]
    return config["agy_enabled"] and any(config["agy_sources"].values())


def group_enabled(config, row):
    if row["provider"] == "Codex":
        return config["codex_enabled"]
    flags = config["agy_sources"]
    return config["agy_enabled"] and flags.get(row["group_id"], flags.get(group_gate(row["group"]), False))
