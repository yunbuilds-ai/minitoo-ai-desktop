"""Read live Codex account limits through the installed Codex app-server."""
from contextlib import contextmanager
from datetime import datetime
import json
from math import isfinite
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
from threading import Thread
from time import monotonic
from settings import official_child_environment

METHOD = "account/rateLimits/read"


class QuotaError(RuntimeError):
    pass


def rows_from(result):
    buckets = result.get("rateLimitsByLimitId") or {}
    if not isinstance(buckets, dict):
        raise QuotaError("Unsupported Codex quota format")
    fallback = result.get("rateLimits")
    if isinstance(fallback, dict):
        buckets = {fallback.get("limitId") or "codex": fallback, **buckets}
    rows = []
    for key, bucket in buckets.items():
        if not isinstance(bucket, dict):
            continue
        name = bucket.get("limitName") or ("Codex" if key == "codex" else str(key))
        windows = {}
        for slot in ("primary", "secondary"):
            window = bucket.get(slot) or {}
            if not isinstance(window, dict):
                continue
            minutes, used = window.get("windowDurationMins"), window.get("usedPercent")
            if (type(minutes) is not int or minutes <= 0 or type(used) not in (int, float)
                    or not isfinite(used) or used < 0):
                continue
            reset_epoch = window.get("resetsAt")
            try:
                reset = (datetime.fromtimestamp(reset_epoch).astimezone().isoformat()
                         if type(reset_epoch) is int and reset_epoch > 0 else None)
            except (ValueError, OverflowError, OSError):
                reset = None
            windows.setdefault(minutes, dict(
                provider="Codex", group=name, group_id=str(key), window=str(minutes),
                minutes=minutes, remaining=max(0, 100-used), reset=reset, source="App Server",
            ))
        rows.extend(windows.values())
    if not rows:
        raise QuotaError("No quota windows were reported by Codex")
    return rows


def codex_path(override=""):
    if override:
        path = Path(override)
        if not path.is_absolute() or not path.is_file() or path.suffix.casefold() != ".exe":
            raise QuotaError("Selected Codex executable does not exist")
        return str(path)
    if os.name == "nt":
        # Prefer the desktop package. It is the same release used by the signed-in app.
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        query = (
            "Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending | "
            "Select-Object -First 1 -ExpandProperty InstallLocation"
        )
        try:
            process = subprocess.run(
                [str(powershell), "-NoProfile", "-NonInteractive", "-Command", query],
                capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if process.returncode == 0 and process.stdout.strip():
                packaged = Path(process.stdout.strip()) / "app/resources/codex.exe"
                if packaged.is_file():
                    return str(packaged)
        except (OSError, subprocess.TimeoutExpired):
            pass
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates = list((Path(local) / "OpenAI/Codex/bin").glob("*/codex.exe"))
        if candidates:
            return str(max(candidates, key=lambda path: path.stat().st_mtime))
    exe = shutil.which("codex.exe")
    if exe:
        return exe
    appdata = os.environ.get("APPDATA")
    if appdata:
        npm = Path(appdata) / "npm/node_modules/@openai"
        for candidate in npm.glob("codex/node_modules/@openai/codex-win32-x64/vendor/*/codex/codex.exe"):
            if candidate.is_file():
                return str(candidate)
    raise QuotaError("Codex not found. Install the official desktop app or CLI.")


def safe_rpc_error(error):
    message = str(error.get("message", "")).lower()
    for needle, reason in (
        ("authentication required", "Sign in using the official Codex client"),
        ("only available for chatgpt", "ChatGPT login required"),
        ("not logged", "not logged in"), ("not authenticated", "not authenticated"),
        ("requires chatgpt", "ChatGPT login required"),
        ("401", "HTTP 401"), ("403", "HTTP 403"), ("429", "HTTP 429"),
        ("timed out", "network timeout"), ("error sending request", "network request failed"),
        ("method not found", "method unavailable"),
    ):
        if needle in message:
            return reason
    return "request failed"


@contextmanager
def quota_reader(executable=None, timeout=28):
    # Only initialize and read account limits. No inference turns,
    # login actions, or credit-reset methods are sent.
    process = subprocess.Popen(
        [codex_path(executable or ""), "app-server", "-c", 'model_provider="openai"'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        encoding="utf-8", text=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        env=official_child_environment(),
    )
    messages = Queue()

    def receive():
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if isinstance(message, dict) and "id" in message:
                    messages.put(message)
        finally:
            messages.put(None)

    worker = Thread(target=receive, daemon=True)
    worker.start()
    next_id = 0

    def send(message):
        try:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError) as error:
            raise QuotaError("Codex app-server input closed") from error

    def request(method, params=None):
        nonlocal next_id
        next_id += 1
        request_id = next_id
        message = {"id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        send(message)
        deadline = monotonic() + timeout
        while True:
            try:
                reply = messages.get(timeout=max(0, deadline - monotonic()))
            except Empty as error:
                raise QuotaError(f"{method} timed out") from error
            if reply is None:
                raise QuotaError(f"Codex app-server exited during {method}")
            if reply.get("id") != request_id or "method" in reply:
                continue
            if "error" in reply:
                failure = reply["error"]
                if not isinstance(failure, dict):
                    raise QuotaError(f"{method}: request failed")
                code = failure.get("code")
                suffix = f" (RPC {code})" if type(code) is int else ""
                raise QuotaError(f"{method}: {safe_rpc_error(failure)}{suffix}")
            if not isinstance(reply.get("result"), dict):
                raise QuotaError(f"{method} returned an invalid result")
            return reply["result"]

    try:
        request("initialize", {
            "clientInfo": {"name": "minitoo_desktop", "title": "MiniToo Desktop Companion", "version": "1.0.0"},
        })
        send({"method": "initialized"})
        yield lambda: (rows_from(request(METHOD)), datetime.now().astimezone())
    finally:
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        worker.join(timeout=2)
        process.stdout.close()


