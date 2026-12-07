"""Static 160×128 canvases for the desktop preview and MiniToo LCD."""
from collections import OrderedDict
from datetime import datetime
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess
from time import time

from PIL import Image, ImageDraw, ImageFont, ImageOps
import psutil

from settings import group_enabled, group_gate, sources_enabled

SIZE = (160, 128)
QUOTA_TIMESTAMP_Y = 116


def image_signature(page, image):
    if page in ("quota", "codex", "antigravity"):
        image = image.crop((0, 0, image.width, QUOTA_TIMESTAMP_Y))
    return page, image.tobytes()
BG, INK, CYAN = "#101a25", "#ecf6ff", "#70d9ed"


@lru_cache(maxsize=24)
def font(size, bold=False, cjk=False):
    filename = ("msyhbd.ttc" if bold else "msyh.ttc") if cjk else ("segoeuib.ttf" if bold else "segoeui.ttf")
    system = os.environ.get("SystemRoot")
    if not system:
        return ImageFont.load_default(size)
    path = Path(system) / "Fonts" / filename
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size)


def zh_font(size, bold=False):
    return font(size, bold, True)


def tr(language, en, zh):
    return zh if language == "zh" else en


def expired(row, now):
    observed = datetime.fromisoformat(row["observed"])
    reset = datetime.fromisoformat(row["reset"]) if row["reset"] else None
    return (now - observed).total_seconds() > 300 or (reset is not None and reset <= now)


def percent(value):
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def window_label(value, language):
    if value in ("unknown", "未知"):
        return tr(language, "Unknown", "未知")
    if value == "weekly" or value == "10080":
        return tr(language, "Weekly", "每周")
    if value == "5h":
        value = "300"
    if value.isdigit():
        number = int(value)
        if number % 1440 == 0:
            return f"{number // 1440}" + tr(language, "d", " 天")
        if number % 60 == 0:
            return f"{number // 60}" + tr(language, "h", " 小时")
        return f"{number}" + tr(language, "m", " 分")
    return str(value)[:10]


def group_rows(config, data, kind):
    groups = OrderedDict()
    providers = ("codex", "antigravity") if kind == "quota" else (kind,)
    for provider in providers:
        for row in data[provider]:
            if group_enabled(config, row):
                key = row["provider"], row["group_id"]
                groups.setdefault(key, []).append(row)
    for provider, enabled, label in (
        ("codex", config["codex_enabled"], "Codex"),
        ("antigravity", sources_enabled(config, "antigravity"), "Antigravity"),
    ):
        if provider in providers and enabled and not data[provider]:
            groups[("Codex" if provider == "codex" else "Antigravity", label)] = []
    return [(key, rows[index:index+2]) for key, rows in groups.items()
            for index in range(0, max(1, len(rows)), 2)]


def card(title, lines, footer=""):
    image = Image.new("RGB", SIZE, BG)
    draw = ImageDraw.Draw(image)
    draw.text((10, 7), title, font=zh_font(15, True), fill=INK)
    for i, (left, right) in enumerate(lines[:4]):
        y = 34 + i * 17
        draw.text((10, y), left, font=zh_font(11), fill="#9bb1c6")
        draw.text((150, y), right, font=zh_font(11, True), fill=CYAN, anchor="rt")
    if footer:
        draw.text((10, 107), footer, font=zh_font(10), fill="#a9bfd4")
    return image


def quota_card(config, data, kind, index=0):
    language = config["language"]
    title = {
        "quota": tr(language, "AI quotas", "AI 额度"),
        "codex": tr(language, "Codex quotas", "Codex 额度"),
        "antigravity": "Antigravity",
    }[kind]
    groups = group_rows(config, data, kind)
    if not groups:
        return card(title, [(tr(language, "Sources", "数据源"), tr(language, "None selected", "未选择"))])
    total = (len(groups) + 2) // 3
    image = Image.new("RGB", SIZE, "#0B1424")
    draw = ImageDraw.Draw(image)
    draw.text((9, 5), title, font=zh_font(16, True), fill="#F0F6FF")
    if total > 1:
        draw.text((150, 9), f"{index + 1}/{total}", anchor="rt", font=font(10), fill="#A7BDCD")
    draw.line((8, 28, 151, 28), fill="#2C3C55")
    visible = groups[index * 3:index * 3 + 3]
    row_height = {1: 61, 2: 38, 3: 25}[len(visible)]
    now = datetime.now().astimezone()
    observed = []
    for i, ((provider, key), rows) in enumerate(visible):
        top = 32 + i * (row_height + 2)
        label = rows[0]["group"] if rows else key
        gate = group_gate(label)
        color = "#6FE8B9" if provider == "Codex" else "#FFD09E" if gate == "@claude" else "#9FBBFF"
        if gate == "@gemini":
            label = "Gemini"
        if gate == "@claude":
            label = "Claude / GPT"
        draw.rounded_rectangle((6, top, 153, top + row_height), radius=4, fill="#17253A")
        draw.rounded_rectangle((10, top + 4, 12, top + row_height - 4), radius=1, fill=color)
        size = 9 if len(visible) == 3 else 11
        label_font = zh_font(size, True)
        max_label = 52 if len(visible) == 3 else 128
        if gate == "@claude" and len(visible) == 3:
            label = "Claude"
            draw.text((17, top + 14), tr(language, "+ GPT shared", "+ GPT 共享"),
                      font=zh_font(7), fill="#B7C7D8", anchor="lt")
        while len(label) > 2 and draw.textlength(label, font=label_font) > max_label:
            label = label[:-2].rstrip() + "…"
        draw.text((17, top + 3), label, font=label_font, fill=INK, anchor="lt")
        if not rows:
            draw.text((105, top + 7), tr(language, "No data", "暂无数据"), anchor="mt",
                      font=zh_font(8), fill="#A7BDCD")
            continue
        ordered = sorted(rows, key=lambda row: row["window"] not in ("weekly", "10080"))
        if len(visible) == 1:
            x_values = (52, 113)
            y = top + 23
        elif len(visible) == 2:
            x_values = (70, 128)
            y = top + 12
        else:
            x_values = (91, 131)
            y = top + 1
        for x, row in zip(x_values, ordered):
            observed.append(datetime.fromisoformat(row["observed"]))
            is_old = expired(row, now)
            draw.text((x, y), window_label(row["window"], language), anchor="mt",
                      font=zh_font(7), fill="#B9CBDE")
            value = tr(language, "STALE", "已过期") if is_old else percent(row["remaining"])
            draw.text((x, y + 8), value, anchor="mt", font=zh_font(10, True), fill="#FFD09E" if is_old else color)
            if row["reset"] and not is_old:
                stamp = datetime.fromisoformat(row["reset"]).strftime("%m-%d %H:%M")
                draw.text((x, y + 18), stamp, anchor="mt", font=font(7), fill="#B9CBDE")
    if any(row.get("source") == "DEMO" for _, rows in visible for row in rows):
        draw.text((8, QUOTA_TIMESTAMP_Y), "DEMO", font=font(8, True), fill="#FFD09E", anchor="lt")
    elif observed:
        stamp = min(observed).strftime("%m-%d %H:%M")
        draw.text((8, QUOTA_TIMESTAMP_Y), tr(language, "Oldest ", "最早更新 ") + stamp,
                  font=zh_font(8), fill="#A7BDCD", anchor="lt")
    return image


@lru_cache(maxsize=10)
def photo(path, modified):
    with Image.open(path) as decoded:
        if decoded.width * decoded.height > 16_000_000:
            raise ValueError("Image exceeds 16 megapixels")
        converted = ImageOps.contain(ImageOps.exif_transpose(decoded).convert("RGBA"), SIZE, Image.Resampling.LANCZOS)
    frame = Image.new("RGBA", SIZE, BG)
    frame.alpha_composite(converted, ((160-converted.width)//2, (128-converted.height)//2))
    return frame.convert("RGB")


def render(config, page, data, index=0):
    kind = page["kind"]
    language = config["language"]
    if kind in ("quota", "codex", "antigravity"):
        return quota_card(config, data, kind, index)
    if kind == "hardware":
        return hardware_screen(data["hardware"], language)
    if kind == "clock":
        now = datetime.now()
        image = Image.new("RGB", SIZE, "#0B1424")
        draw = ImageDraw.Draw(image)
        draw.text((10, 9), tr(language, "Local time", "本地时间"), font=zh_font(13, True), fill=INK)
        draw.text((80, 45), now.strftime("%H:%M"), font=font(35, True), fill=CYAN, anchor="mt")
        draw.text((80, 98), now.strftime("%Y-%m-%d"), font=font(15), fill=INK, anchor="mt")
        return image
    try:
        path = Path(page["item"])
        return photo(str(path), path.stat().st_mtime_ns)
    except (OSError, ValueError):
        return card(tr(language, "Photo", "图片"), [(tr(language, "File", "文件"), tr(language, "Unavailable", "不可用"))])


class Hardware:
    def __init__(self):
        self.nvidia = shutil.which("nvidia-smi")
        psutil.cpu_percent(interval=None)

    def sample(self):
        reading = {
            "cpu": round(psutil.cpu_percent(interval=None)),
            "memory": round(psutil.virtual_memory().percent),
            "gpu": None, "gpu_temp": None, "cpu_temp": None,
            "uptime": int(time() - psutil.boot_time()),
        }
        if self.nvidia:
            try:
                result = subprocess.run(
                    [self.nvidia, "--query-gpu=utilization.gpu,temperature.gpu",
                     "--format=csv,noheader,nounits"], capture_output=True, text=True,
                    timeout=2, creationflags=subprocess.CREATE_NO_WINDOW,
                )
                if result.returncode == 0 and result.stdout.strip():
                    values = result.stdout.splitlines()[0].split(",")
                    reading["gpu"], reading["gpu_temp"] = (float(s) for s in values[:2])
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        if hasattr(psutil, "sensors_temperatures"):
            for key, sensors in psutil.sensors_temperatures().items():
                if key in ("coretemp", "k10temp") and sensors:
                    reading["cpu_temp"] = sensors[0].current
                    break
        return reading


def hardware_screen(reading, language):
    if not reading:
        return card(tr(language, "PC status", "电脑状态"), [(tr(language, "Hardware", "硬件"), "…")])
    format_value = lambda value, unit: f"{value:g}{unit}" if value is not None else "N/A"
    cpu = format_value(reading["cpu"], "%")
    if reading["cpu_temp"] is not None:
        cpu += " · " + format_value(reading["cpu_temp"], "°C")
    return card(tr(language, "PC status", "电脑状态"), [
        ("CPU", cpu),
        ("GPU", format_value(reading["gpu"], "%") + " · " + format_value(reading["gpu_temp"], "°C")),
        (tr(language, "Memory", "内存"), format_value(reading["memory"], "%")),
        (tr(language, "Uptime", "运行"), f'{reading["uptime"]//3600}h {(reading["uptime"]//60)%60}m'),
    ], datetime.now().astimezone().strftime("%m-%d %H:%M"))
