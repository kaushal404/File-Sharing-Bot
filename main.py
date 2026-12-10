# Modified by Kaushal Chauhan, 2026-12-09; GPL-3.0-or-later.
import logging
import os
from aiohttp import web
from bot import make_app

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print("=== DEV KAUSHAL | TELEGRAM FILE STORE BOT ===", flush=True)
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "10000")), access_log=None)
