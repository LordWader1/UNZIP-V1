import os
import re
import shutil


def format_bytes(size: float) -> str:
    power = 2**10
    n = 0
    power_labels = {0: "B", 1: "KB", 2: "MB", 3: "GB", 4: "TB"}
    while size > power and n < 4:
        size /= power
        n += 1
    return f"{size:.2f} {power_labels[n]}"


def clean_up(path: str):
    if os.path.exists(path):
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.remove(path)
            except OSError:
                pass


def format_duration(seconds: int) -> str:
    if seconds <= 0:
        return "Disabled (0s)"
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)

    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if secs or not parts:
        parts.append(f"{secs}s")
    return " ".join(parts)


def parse_duration(text: str) -> int | None:
    """Parse duration like '30', '45s', '5m', '2h', '1d' into seconds."""
    cleaned = text.strip().lower().replace(" ", "")
    if not cleaned:
        return None
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)?", cleaned)
    if not match:
        return None

    try:
        value = float(match.group(1))
        unit = match.group(2) or "s"
        if unit.startswith("s"):
            multiplier = 1
        elif unit.startswith("m"):
            multiplier = 60
        elif unit.startswith("h"):
            multiplier = 3600
        elif unit.startswith("d"):
            multiplier = 86400
        else:
            multiplier = 1
        total = int(round(value * multiplier))
    except (OverflowError, ValueError):
        return None
    return max(0, total)


def format_free_limit(limit: int) -> str:
    if limit < 0:
        return "♾ Unlimited"
    if limit == 0:
        return "🚫 Disabled (0/day)"
    return f"{limit} ZIP{'s' if limit != 1 else ''}/day"
