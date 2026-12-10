# Original project: CodeXBotz/File-Sharing-Bot; GPL-3.0-or-later.
# Modified by Kaushal Chauhan, 2026-12-09.
import os
import re
from urllib.parse import urlsplit
from dotenv import load_dotenv

load_dotenv()

def required(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError("Missing required variable: " + name)
    return value

def channel_reference(value):
    value = value.strip()
    if re.fullmatch(r"-100[0-9]+", value):
        return int(value)
    if re.fullmatch(r"@[A-Za-z][A-Za-z0-9_]{3,31}", value):
        return value
    parsed = urlsplit(value if "://" in value else "https://" + value)
    if parsed.scheme != "https" or parsed.netloc.lower() not in ("t.me", "telegram.me"):
        raise ValueError("Use a t.me channel or post link.")
    parts = parsed.path.strip("/").split("/")
    if len(parts) == 3 and parts[0] == "c" and all(p.isdigit() for p in parts[1:]):
        if int(parts[1]) > 0 and int(parts[2]) > 0:
            return int("-100" + parts[1])
    if len(parts) in (1, 2) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", parts[0]) and (len(parts) == 1 or parts[1].isdigit()) and parts[0].lower() not in ("joinchat", "share"):
        return "@" + parts[0]
    raise ValueError("Private invite links are unsupported. Copy a private channel post link (t.me/c/...).")

def post_reference(value):
    p = urlsplit(value.strip())
    if p.scheme != "https" or p.netloc.lower() not in ("t.me", "telegram.me"):
        raise ValueError("Copy a Telegram post link.")
    parts = p.path.strip("/").split("/")
    if len(parts) not in (2, 3) or not parts[-1].isdigit() or int(parts[-1]) <= 0:
        raise ValueError("Copy a Telegram post link.")
    return channel_reference(value), int(parts[-1])

def settings():
    token = required("TG_BOT_TOKEN")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("Invalid TG_BOT_TOKEN format.")
    owner = int(required("OWNER_ID"))
    if owner <= 0:
        raise ValueError("OWNER_ID must be a positive numeric Telegram user ID.")
    return token, owner, channel_reference(required("CHANNEL_LINK")), required("DATABASE_URL")
