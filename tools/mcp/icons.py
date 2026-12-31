"""The icon names, read from the app's own table so both always agree."""
import difflib
from pathlib import Path
import re

SOURCE = Path(__file__).resolve().parents[2] / "app/glyph.blood"
NAMES = re.findall(r'^    "([a-z][a-z0-9-]*)",\n    "[MO]', SOURCE.read_text(encoding="utf-8"), re.M)
# What people and assistants call them elsewhere.
SAME = {
    "home": "house", "cart": "shopping-cart", "close": "x", "edit": "pencil", "delete": "trash-2", "trash": "trash-2",
    "back": "arrow-left", "forward": "arrow-right", "next": "chevron-right", "previous": "chevron-left", "more": "ellipsis",
    "more-horizontal": "ellipsis", "help": "circle-question-mark", "help-circle": "circle-question-mark", "filter": "funnel",
    "profile": "user", "person": "user", "account": "user", "team": "users", "people": "users", "notification": "bell",
    "location": "map-pin", "pin": "map-pin", "gear": "settings", "cog": "settings", "share": "share-2", "message": "message-circle",
    "chat": "message-circle", "comment": "message-circle", "refresh": "refresh-cw", "sync": "refresh-cw", "grid": "layout-grid",
    "sliders": "sliders-horizontal", "sort": "arrow-up-down", "unlock": "lock-open", "shield": "shield-check", "login": "log-in",
    "logout": "log-out", "check-circle": "circle-check", "x-circle": "circle-x", "alert-circle": "circle-alert",
    "alert-triangle": "triangle-alert", "warning": "triangle-alert", "chart": "chart-column", "bar-chart": "chart-column",
    "bar-chart-3": "chart-column", "line-chart": "chart-line", "pie-chart": "chart-pie", "train": "train-front",
    "building": "building-2", "hotel": "building-2", "food": "utensils", "restaurant": "utensils", "book": "book-open",
    "battery": "battery-full", "scan": "scan-line", "ai": "sparkles", "file": "file-text", "document": "file-text",
    "clipboard": "clipboard-list", "volume": "volume-2", "time": "clock", "money": "wallet", "delivery": "truck", "water": "droplet",
    "run": "footprints", "running": "footprints", "gym": "dumbbell", "like": "thumbs-up", "pet": "paw-print", "add": "plus",
    "tick": "check", "like-heart": "heart", "weather": "sun", "photo": "image", "picture": "image", "alarm": "timer",
    "wrench": "settings", "tool": "settings", "tools": "settings",
    "check-square": "circle-check", "square-check": "circle-check", "list-checks": "clipboard-list", "list-todo": "clipboard-list", "plus-circle": "plus",
    "circle-plus": "plus", "play-circle": "play", "circle-play": "play", "key-round": "key", "droplets": "droplet", "glass-water": "droplet",
    "cup-soda": "coffee", "message-square": "message-circle", "rotate-ccw": "refresh-cw", "rotate-cw": "refresh-cw", "undo": "history",
    "layers": "layout-grid", "shield-alert": "triangle-alert", "shield-off": "lock-open", "hard-drive": "database", "gauge": "activity",
    "ban": "circle-x", "sunrise": "sun", "sunset": "sun", "bell-ring": "bell", "receipt-text": "receipt", "hard-drive-download": "download",
    "audio-lines": "mic", "audio-waveform": "mic", "languages": "globe", "file-output": "upload", "file-check": "file-text",
    "arrow-left-right": "arrow-up-down", "arrow-right-left": "arrow-up-down", "flask-conical": "pill", "github": "code", "rocket": "zap", "milk": "coffee", "glass": "coffee",
    "bottle": "droplet", "citrus": "leaf", "cpu": "server", "keyboard": "laptop", "braces": "code",
    "scissors": "copy", "archive": "folder", "files": "file-text", "webhook": "link", "radio": "activity", "split": "arrow-up-down", "fruit": "leaf",
}
COMMON = {"arrow", "circle", "square", "left", "right", "up", "down", "off", "alert", "check"}  # A shape or a mark, not what the icon is about.


def find(value):
    """Return (name, close ones). The name is empty when nothing is called that."""
    key = re.sub(r"[\s_]+", "-", value.strip().lower()) if isinstance(value, str) else ""
    key = re.sub(r"^(icon|lucide)-|-(icon|outline|line)$", "", key) if key not in NAMES else key
    if key not in NAMES and key not in SAME:
        plain = re.sub(r"-\d+$", "", key)  # Many sets number their variants: "bar-chart-2".
        key = next((n for n in (plain, plain + "-2") if n in NAMES or n in SAME), key)
    key = SAME.get(key, key)
    if key in NAMES:
        return key, []
    parts = {p for p in key.split("-") if not p.isdigit()}
    near = [n for n in NAMES if parts & set(n.split("-"))]
    near += [SAME.get(n, n) for n in difflib.get_close_matches(key, [*NAMES, *SAME], 5, .5)]
    return "", list(dict.fromkeys(near))[:6]


def alike(value):
    """An icon that means the same as far as its name tells, or "". Letters in common are no meaning: milk is no mail."""
    name, _ = find(value)
    if name or not isinstance(value, str):
        return name
    key = value.strip().lower()
    for part in re.split(r"[^a-z]+", key):
        if len(part) > 2 and part not in COMMON and (found := find(part)[0]):
            return found
    typed = difflib.get_close_matches(key, NAMES, 1, .85)
    return typed[0] if typed else ""


def nearest(value):
    """An icon in any case, for a place that looks broken without one: one that shares a word with the name asked for."""
    name, _ = find(value)
    if name or not isinstance(value, str) or not value.strip():
        return name
    parts = [p for p in re.split(r"[^a-z]+", value.lower()) if len(p) > 2]
    for part in parts:
        if found := find(part)[0]:
            return found
    return next((n for part in parts for n in NAMES if part in n.split("-")), "layout-grid")
