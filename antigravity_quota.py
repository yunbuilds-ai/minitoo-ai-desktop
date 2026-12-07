"""Read real Antigravity account usage through the official CLI."""
import json
import math
import os
import shutil
import subprocess
import winreg
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.request import getproxies

import psutil
from settings import official_child_environment

def detect_desktop():
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    installations = [local / "Programs/Antigravity"]
    if program_files := os.environ.get("ProgramFiles"):
        installations.append(Path(program_files) / "Antigravity")
    if any((directory / "Antigravity.exe").is_file() for directory in installations):
        return True
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\Antigravity.exe") as key:
                if Path(winreg.QueryValueEx(key, "")[0]).is_file():
                    return True
        except OSError:
            continue
    return any((proc.info.get("name") or "").casefold() == "antigravity.exe"
               for proc in psutil.process_iter(["name"]))


def parse_summary(payload):
    wrapper = payload.get("response", payload)
    groups = wrapper.get("groups", [])
    results = []
    for group in groups:
        name = group.get("displayName") or group.get("name") or group.get("groupName") or group.get("label")
        group_id = group.get("id") or group.get("groupId") or name
        for bucket in group.get("buckets", []):
            raw = bucket.get("remainingFraction", bucket.get("remaining_fraction"))
            if (not name or type(raw) not in (int, float)
                    or not math.isfinite(raw) or not 0 <= raw <= 1):
                continue
            reset = bucket.get("resetTime", bucket.get("reset_time"))
            try:
                reset_time = datetime.fromisoformat(reset.replace("Z", "+00:00")) if reset else None
                # A full window can have the Unix epoch as an unset reset time.
                if reset_time is not None and (
                    reset_time.tzinfo is None or reset_time <= datetime(1970, 1, 1, tzinfo=timezone.utc)
                ):
                    reset_time = None
            except (AttributeError, ValueError):
                reset_time = None
            results.append({
                "group": name, "group_id": str(group_id),
                "window": str(bucket.get("window") or bucket.get("kind") or "未知"),
                "remaining": raw * 100,
                "reset": reset_time.astimezone().isoformat() if reset_time else None,
            })
    return results


def locate_official_cli(override=""):
    if override:
        p = Path(override)
        return p if p.is_absolute() and p.is_file() and p.suffix.casefold() == ".exe" else None
    choices = []
    explicit = os.environ.get("MINITOO_AGY_EXE")
    if explicit:
        choices.append(Path(explicit))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        choices.extend(Path(local) / path for path in ("agy/bin/agy.exe", "Programs/Antigravity/bin/agy.exe"))
    choices.append(Path.home() / ".gemini/antigravity-cli/bin/agy.exe")
    by_path = shutil.which("agy.exe")
    if by_path:
        choices.append(Path(by_path))
    return next((path for path in choices
                 if path.is_absolute() and path.is_file() and path.name.lower() == "agy.exe"), None)


def cli_environment(allow_existing=False):
    """Pass Windows proxy settings to the child without changing the system."""
    env = official_child_environment()
    proxies = getproxies()
    for kind in ("https", "http", "no"):
        if value := proxies.get(kind):
            env.setdefault(f"{kind.upper()}_PROXY", value)
    if any(value for key, value in env.items() if key.lower() in {"https_proxy", "all_proxy"}):
        return env
    if not allow_existing:
        return env

    ports = set()
    for proc in psutil.process_iter(["name", "exe", "cmdline"]):
        info = proc.info
        if (info["name"] or "").lower() != "privoxy.exe":
            continue
        path = Path(info["exe"] or "")
        if path.name.lower() != "privoxy.exe" or not any(
            "antigravity" in part.lower() for part in path.parts[:-1]
        ):
            continue
        if not any("antigravity" in arg.lower() for arg in (info["cmdline"] or [])[1:]):
            continue
        try:
            ports.update(entry.laddr.port for entry in proc.net_connections(kind="tcp4")
                         if entry.status == psutil.CONN_LISTEN and entry.laddr.ip == "127.0.0.1")
        except (OSError, psutil.Error):
            continue
    if len(ports) == 1:
        proxy = f"http://127.0.0.1:{ports.pop()}"
        env["HTTPS_PROXY"] = proxy
        env["HTTP_PROXY"] = proxy
        existing = env.get("NO_PROXY", "")
        env["NO_PROXY"] = ",".join(part for part in (existing, "127.0.0.1,localhost,::1") if part)
    return env


@lru_cache(maxsize=8)
def supports_usage_json(path, modified):
    result = subprocess.run(
        [str(path), "usage", "--help"], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=official_child_environment(),
    )
    return result.returncode == 0 and "--json" in result.stdout + result.stderr


def read_official_cli(path, timeout=25, allow_existing=False):
    """Use the CLI's account quota subcommand, never print/prompt mode."""
    if not path or not Path(path).is_file():
        raise RuntimeError("Antigravity CLI not found. Install the official Antigravity CLI.")
    try:
        if not supports_usage_json(path, Path(path).stat().st_mtime_ns):
            raise RuntimeError("This Antigravity CLI does not support usage --json. Update the official CLI.")
        result = subprocess.run(
            [str(path), "usage", "--json"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW, env=cli_environment(allow_existing),
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Antigravity quota request timed out") from error
    if result.returncode:
        detail = (result.stderr + result.stdout).lower()
        if any(term in detail for term in ("sign in", "login", "not authenticated", "authentication required")):
            raise RuntimeError("Sign in using the official Antigravity CLI")
        code = next((number for number in ("401", "403", "429", "503") if number in detail), None)
        reason = f"HTTP {code}" if code else "network request failed" if any(
            term in detail for term in ("connect", "error sending", "deadline", "network", "dns", "timeout")
        ) else f"exit code {result.returncode}"
        raise RuntimeError(f"Antigravity quota unavailable ({reason})")
    try:
        data = json.loads(result.stdout)
        command = data.get("command")
        if isinstance(command, dict):
            data = command.get("data", data)
        if isinstance(data.get("data"), dict):
            data = data["data"]
        if isinstance(data.get("quota"), dict):
            data = data["quota"]
        rows = parse_summary(data)
    except (ValueError, TypeError, AttributeError) as error:
        raise RuntimeError("Unsupported Antigravity quota response") from error
    if not rows:
        raise RuntimeError("No model groups were reported by Antigravity")
    stamp = datetime.now().astimezone().isoformat()
    return [dict(row, observed=stamp, source="Official CLI", provider="Antigravity") for row in rows]


