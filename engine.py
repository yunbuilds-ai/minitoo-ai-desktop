"""Safety-gated single-owner transport, polling and static rotation."""
from contextlib import ExitStack, contextmanager
from datetime import datetime
import ctypes
import queue
import re
import threading
from time import monotonic

import win32api
import win32event
import win32con

from antigravity_quota import read_official_cli, locate_official_cli
from classic_inquiry import Device, discover_devices
from content import Hardware, card, render, expired, group_rows, tr, percent, image_signature
from minitoo import Display, DisplayError, DisplayImageError, UnconfirmedImage, rfcomm_pipe
from quota import quota_reader, QuotaError
from settings import sources_enabled, group_enabled


@contextmanager
def display_lock():
    mutex = win32event.CreateMutex(None, False, r"Local\MiniTooCompanionScreenV1")
    try:
        acquired = win32event.WaitForSingleObject(mutex, 0) in (0, win32con.WAIT_ABANDONED)
        if not acquired:
            raise DisplayError("Another companion instance owns the screen")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        win32api.CloseHandle(mutex)


def selected_address(value):
    if value:
        return value if classic_connected(value) else ""
    connected = [device["address"] for device in discover_devices() if device["connected"]]
    return connected[0] if len(connected) == 1 else ""


def classic_connected(address):
    if not re.fullmatch(r"[A-F0-9]{12}", address or ""):
        return False
    api = ctypes.WinDLL("bthprops.cpl")
    api.BluetoothGetDeviceInfo.argtypes = (ctypes.c_void_p, ctypes.POINTER(Device))
    api.BluetoothGetDeviceInfo.restype = ctypes.c_uint32
    device = Device()
    device.size = ctypes.sizeof(Device)
    device.address = int(address, 16)
    status = api.BluetoothGetDeviceInfo(None, ctypes.byref(device))
    name = device.name.casefold()
    return status == 0 and bool(device.connected) and "minitoo" in name and "audio" in name


class ScreenWorker(threading.Thread):
    """Control commands and coalesced images are consumed by one socket owner."""
    def __init__(self, report):
        super().__init__(daemon=True)
        self.report = report
        self.commands = queue.Queue(maxsize=40)
        self.pending = None
        self.sync = threading.Lock()
        self.sequence = 0
        self.shutdown = threading.Event()
        self.start()

    def command(self, name, value=None):
        if name == "exit":
            self.shutdown.set()
        else:
            try:
                self.commands.put_nowait((name, value))
            except queue.Full:
                self.report("transport_error", reason="命令队列繁忙，请稍后再试")

    def submit(self, key, clip, *, force=False):
        signature = image_signature(key, clip)
        with self.sync:
            if not force and self.pending and self.pending[3] == signature:
                return self.pending[2]
            self.sequence += 1
            self.pending = key, clip, self.sequence, signature, force
            return self.sequence

    def clear_pending(self):
        with self.sync:
            self.pending = None

    def run(self):
        link = ExitStack()
        display = None
        address = None
        paused = False
        retries = 0
        retry_at = None
        retry_cap = 0
        manual_stop = True
        blocked_image = None
        confirmed_image = None

        def close():
            nonlocal display, confirmed_image
            link.close()
            display = None
            confirmed_image = None
            self.clear_pending()

        def connect():
            nonlocal display, paused
            if not address or not classic_connected(address):
                raise DisplayError("请先在 Windows 手动连接 MiniToo-Audio")
            link.enter_context(display_lock())
            write, read, poll = link.enter_context(rfcomm_pipe(address, self.report))
            display = Display(write, read, self.report, poll=poll)
            paused = False
            self.report("state", value="connected")

        def failed(error, limit):
            nonlocal retry_at, retry_cap, manual_stop
            close()
            self.report("transport_error", reason=str(error) if isinstance(error, DisplayError) else f"Bluetooth error {error.errno}")
            if retries < limit and address and classic_connected(address):
                retry_cap = limit
                retry_at = monotonic() + (6 if limit == 1 or retries > 0 else 3)
                self.report("state", value="retry")
            else:
                retry_at = None
                manual_stop = True
                self.report("state", value="disconnected")

        try:
            while not self.shutdown.is_set():
                try:
                    action, value = self.commands.get(timeout=0.12)
                except queue.Empty:
                    action, value = None, None
                if action in ("connect", "reconnect", "wake"):
                    if action == "wake" and (manual_stop or paused):
                        continue
                    close()
                    retries = 0
                    retry_at = None
                    manual_stop = False
                    if action != "wake":
                        blocked_image = None
                    address = re.sub(r"[:-]", "", str(value)).upper()
                    try:
                        if not re.fullmatch(r"[A-F0-9]{12}", address):
                            raise DisplayError("蓝牙地址格式不正确")
                        connect()
                    except (OSError, DisplayError) as error:
                        failed(error, 0)
                    continue
                if action == "disconnect":
                    manual_stop = True
                    retry_at = None
                    close()
                    self.report("state", value="disconnected")
                    continue
                if action == "pause":
                    paused = True
                    retry_at = None
                    self.clear_pending()
                    self.report("state", value="paused")
                elif action == "resume":
                    paused = False
                    self.report("state", value="connected" if display else "disconnected")
                if retry_at is not None and monotonic() >= retry_at:
                    retry_at = None
                    retries += 1
                    try:
                        connect()
                    except (OSError, DisplayError) as error:
                        failed(error, retry_cap if not paused and not manual_stop else 0)
                if not display:
                    continue
                try:
                    display.health()
                    if paused:
                        continue
                    with self.sync:
                        selected, self.pending = self.pending, None
                    if selected:
                        key, clip, sequence, signature, force = selected
                        if signature == blocked_image:
                            self.report("image_skipped", page=key, sequence=sequence)
                            continue
                        if not force and signature == confirmed_image:
                            self.report("image_unchanged", page=key, sequence=sequence)
                            continue
                        self.report("transfer", page=key)
                        try:
                            display.upload(clip)
                        except DisplayImageError as error:
                            self.report("image_rejected", page=key, sequence=sequence, reason=str(error))
                            continue
                        except UnconfirmedImage as error:
                            blocked_image = signature
                            failed(error, 1 if not paused and not manual_stop else 0)
                            continue
                        self.report("presented", page=key, sequence=sequence)
                        blocked_image = None
                        confirmed_image = signature
                        retries = 0
                except (OSError, DisplayError) as error:
                    is_ambiguous = isinstance(error, DisplayError) and bool(
                        re.search(r"image request|ACK missing|chunk|time budget", str(error)))
                    if is_ambiguous:
                        manual_stop = True
                        with self.sync:
                            self.pending = None
                    failed(error, 2 if not paused and not manual_stop and not is_ambiguous else 0)
        finally:
            close()
            self.report("worker_exit")


class DataWorker:
    def __init__(self, settings, report):
        self.settings = settings
        self.report = report
        self.shutdown = threading.Event()
        self.threads = [
            threading.Thread(target=self.poll, args=(provider,), daemon=True)
            for provider in ("hardware", "codex", "antigravity")
        ]
        for thread in self.threads:
            thread.start()

    def is_alive(self):
        return any(thread.is_alive() for thread in self.threads)

    def collect(self, provider, config):
        if provider == "codex":
            with quota_reader(config["codex"] or None, timeout=15) as read:
                limits, stamp = read()
            return [dict(row, observed=stamp.isoformat()) for row in limits]
        cli = locate_official_cli(config["agy"])
        return read_official_cli(cli, allow_existing=config["use_existing_ants_proxy"])

    def poll(self, provider):
        hardware = Hardware() if provider == "hardware" else None
        previous = None
        due = 0
        while not self.shutdown.is_set():
            config = self.settings()
            active = hardware is not None or sources_enabled(config, provider)
            interval = config["hardware_refresh"] if hardware is not None else config["refresh"]
            inputs = (active, config.get("agy" if provider == "antigravity" else provider),
                      provider == "antigravity" and config["use_existing_ants_proxy"], interval)
            now = monotonic()
            if inputs != previous:
                due = now
                previous = inputs
            if active and now >= due:
                due = now + interval
                try:
                    values = hardware.sample() if hardware else self.collect(provider, config)
                    if hardware or sources_enabled(self.settings(), provider):
                        self.report(provider, values=values)
                except (OSError, RuntimeError, QuotaError, ValueError) as error:
                    reason = str(error) if not isinstance(error, OSError) else "Could not run the official client"
                    self.report("unavailable", provider=provider, reason=reason)
            self.shutdown.wait(0.35)


class Plan:
    """Use the same rotation and rendering for GUI, preview and device tests."""
    def __init__(self, settings):
        self.settings = settings
        self.data = {"codex": [], "antigravity": [], "hardware": {}}
        self.errors = {}
        self.selection = None
        self.deadline = 0
        self.checked_at = 0
        self.last = None
        self.alert = None
        self.alerted = {}
        self.manual_requested = False
        self.manual_emission = False

    def update(self, name, values):
        self.data[name] = values
        self.errors.pop(name, None)
        if name == "hardware":
            return
        now = datetime.now().astimezone()
        latest = {
            (row["group_id"], row["window"]): row for row in values
            if group_enabled(self.settings, row) and not expired(row, now)
            and 0 < self.settings["threshold"] and row["remaining"] <= self.settings["threshold"]
        }
        new = latest.keys() - self.alerted.get(name, set())
        if new and sum(page["enabled"] for page in self.settings["pages"]) > 1:
            self.alert = monotonic() + 8, latest[sorted(new)[0]]
        self.alerted[name] = set(latest)

    def slots(self):
        for page in self.settings["pages"]:
            if page["enabled"]:
                count = 1
                if page["kind"] in ("quota", "codex", "antigravity"):
                    count = max(1, (len(group_rows(self.settings, self.data, page["kind"])) + 2) // 3)
                for index in range(count):
                    yield (page["id"], index), page

    def select(self, key, index=0):
        page = next((page for page in self.settings["pages"] if page["id"] == key), None)
        if page:
            self.selection = key, index
            self.deadline = monotonic() + page["seconds"]
            self.last = None
            self.alert = None

    def request_refresh(self):
        self.last = None
        self.manual_requested = True

    def tick(self):
        self.manual_emission = False
        now = monotonic()
        slots = dict(self.slots())
        if not slots:
            return None
        keys = tuple(slots)
        if self.selection not in slots:
            self.select(*keys[0])
        elif self.settings["rotate"] and len(slots) > 1 and now >= self.deadline:
            self.select(*keys[(keys.index(self.selection) + 1) % len(keys)])
        if self.alert and now >= self.alert[0]:
            self.alert = None
            self.last = None
        if self.alert and group_enabled(self.settings, self.alert[1]):
            lang = self.settings["language"]
            row = self.alert[1]
            key = "alert"
            image = card(tr(lang, "Quota alert", "额度提醒"),
                         [(row["group"][:17], ""), (tr(lang, "Remaining", "剩余"), percent(row["remaining"]))])
        else:
            key, index = self.selection
            interval = self.settings["hardware_refresh"] if key == "hardware" else 1
            if self.last and now - self.checked_at < interval:
                return None
            image = render(self.settings, slots[self.selection], self.data, index)
        self.checked_at = now
        signature = image_signature(key, image)
        if signature == self.last:
            return None
        self.last = signature
        self.manual_emission = self.manual_requested
        self.manual_requested = False
        return key, image


