# Modified by Kaushal Chauhan (kaushal404), 2026-12-09.
# GPL-3.0-or-later; derived from the upstream link format.
MAX_BATCH = 100

def parse_ids(value, channel_id):
    parts = value.split("-")
    if len(parts) not in (2, 3) or parts[0] != "get":
        raise ValueError("Invalid file descriptor")
    divisor = abs(channel_id)
    ids = []
    for part in parts[1:]:
        if not part.isascii() or not part.isdigit() or len(part) > 30:
            raise ValueError("Invalid message ID")
        number = int(part)
        if not divisor or number % divisor:
            raise ValueError("Invalid message ID")
        msg_id = number // divisor
        if not 0 < msg_id <= 2147483647:
            raise ValueError("Invalid message ID")
        ids.append(msg_id)
    if len(ids) == 1:
        return ids
    if abs(ids[0] - ids[1]) + 1 > MAX_BATCH:
        raise ValueError("Too many files")
    step = 1 if ids[0] <= ids[1] else -1
    return list(range(ids[0], ids[1] + step, step))
