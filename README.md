# Telegram File Store Bot — Dev Kaushal Edition

Deploy on Render with **only four environment variables**. No API ID, API hash or Telegram user session required.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2Fkaushal404%2FFile-Sharing-Bot)
[![Telegram Updates](https://img.shields.io/badge/Telegram-Updates-blue?logo=telegram)](https://t.me/smart_bot_updates)
[![YouTube](https://img.shields.io/badge/YouTube-Previous%20Cloudflare%20Tutorial-red?logo=youtube)](https://youtu.be/B5THWxULHXw)

## 1. Prepare your bot

1. Open [@BotFather](https://t.me/BotFather), send /newbot and copy its token.
2. Obtain your own numeric Telegram user ID.
3. Create a **private** Telegram storage channel. Add the bot as admin with post, edit and delete permissions. Post a test message in the channel, open its menu and choose Copy Link. Use the post link, not a private invite link.
4. Create a [MongoDB Atlas](https://www.mongodb.com/atlas) database user, copy its connection URI, and allow Render's outbound network access. Use a strong password and only grant access to the bot database (filestore_ followed by the numeric bot ID, the part of the token before the colon).

## 2. Deploy on Render without a GitHub account

1. Open [Render dashboard](https://dashboard.render.com/), create a New Web Service, and select Public Git Repository.
2. Paste https://github.com/kaushal404/File-Sharing-Bot and connect.
3. Choose **Python 3 (native runtime)** for a simple deployment without Docker.
4. Set the following service options:

| Render setting | Value |
|---|---|
| Name | telegram-file-store-bot (or any available name) |
| Language / Runtime | Python 3 |
| Branch | main |
| Root Directory | Leave blank |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python main.py` |
| Instance Type | Free ($0/month) |
| Health Check Path (Advanced) | / |

5. Enter the four environment variables below. Confirm the selected instance is Free and click Deploy Web Service.
6. Check the build and service logs for the startup banner and "File Store Bot ready", then test /start.

**Alternative: Docker.** Select Docker instead of Python, leave Root Directory blank, and use the included Dockerfile at the repository root. The build and start commands are defined by the Dockerfile. You can also fork the repository and deploy using the included Docker-based Render Blueprint. Both runtimes use the same four variables.

If Render shows "This action is not allowed" before creating the service, that is not a Python startup log. Try the other runtime to isolate the issue; check the failed request response (redact credentials), account permissions, billing and service limits, or contact Render support. Switching runtime is a diagnostic option, not a guaranteed fix.

| Key | Value |
|---|---|
| TG_BOT_TOKEN | Token from BotFather |
| OWNER_ID | Your numeric Telegram user ID |
| CHANNEL_LINK | A private channel post link such as https://t.me/c/1234567890/5 (example only), or a public channel link |
| DATABASE_URL | MongoDB connection URI |

Private invite links (t.me/+...) cannot identify a chat through the Bot API. A numeric channel ID or @username is also accepted. Render provides the external HTTPS URL and port automatically; the webhook is registered by the bot. No extra setup variables.

## 3. How the bot works

Press Start to see the colorful tutorial, updates and source-code buttons. Send /admin from the owner account. Send a document, photo, video or other supported message to the bot. It copies the message to your storage channel, creates a random token in MongoDB, and returns a Telegram share link. A recipient opening that link receives the requested files instead of the welcome menu.

| Command | What it does |
|---|---|
| /admin | Owner and authorized admins: control panel |
| /genlink | Forward a storage post or paste its link to generate a link |
| /batch | Supply first and last storage posts (up to 100) |
| /users | Count registered active users |
| /stats | Current process uptime |
| /broadcast | Reply to a message to send it to registered users who have not opted out |
| /settings | List owner settings |
| /cancel | Cancel a pending link-generation workflow |
| /stop | Opt out of broadcasts |
| /help | Help |

## 4. Optional settings — inside Telegram, not Render

The owner can use /setadmin ID ID (or off), /setforce CHANNEL_LINK (or off; append request for join requests), /setdelete SECONDS, /setprotect on/off, /setcaption TEXT (or off), /setwelcome TEXT (or off), /settutorial HTTPS_URL and /setupdates HTTPS_URL. Settings and new share links persist in MongoDB. Force-subscribe requires the bot to be an admin of the target channel; invite creation requires the relevant permission.

Once the new Render tutorial is published, use /settutorial with its URL. Until then the separately labeled Cloudflare tutorial is shown.

## Important

- Render Free can sleep after 15 minutes of inactivity. Incoming webhook traffic can wake it, but cold-start delays and Telegram retry behavior can delay replies. Always-on hosting is needed for reliable continuous service. [Render limits](https://render.com/docs/free).
- Auto-delete and broadcast jobs are stored in MongoDB; they resume when the service runs again. Deletion is subject to Telegram's time limits, permissions and hosting delays. Broadcast retries after an abrupt crash can occasionally duplicate a delivery.
- Share links grant access to anyone who possesses them and meets subscription requirements. They are not password-protected. Use only content you have permission to distribute.
- This migration uses a separate per-bot MongoDB database. Previous links, users and settings are not imported automatically. Regenerate old share links. Do not change the storage channel for an existing bot without a migration.
- Direct storage-channel posts can be linked with /genlink; automatic editing of every channel post is disabled. Captions are plain custom text, not filename templates. Unsupported Telegram message types cannot be copied.
- Native red, green and blue Telegram buttons are used when supported. Ordinary buttons are the fallback; purple is an emoji.
- Keep credentials private, including in tutorials. Test deployment and file retrieval from a separate account before sharing publicly.

## Credits and license

Original project: [CodeXBotz/File-Sharing-Bot](https://github.com/CodeXBotz/File-Sharing-Bot). Thanks to Dan and the Pyrogram contributors, the original support community, and Erich / InFoTel for the original tutorial.

Modified by [Kaushal Chauhan](https://github.com/kaushal404), 2026-12-09. Changes: Bot API webhook migration, four-variable setup, per-bot MongoDB, persistent settings and jobs, colored menus and Render deployment. Original GPL-3.0-or-later terms and [LICENSE](LICENSE) retained; earlier code remains in Git history.
