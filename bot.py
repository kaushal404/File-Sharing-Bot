# Based on CodeXBotz/File-Sharing-Bot (GPL-3.0-or-later).
# Reimplemented for Telegram Bot API by Kaushal Chauhan, 2026-12-09.
import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode, urlsplit
from aiohttp import ClientSession, ClientTimeout, web
from pymongo import MongoClient, ReturnDocument
from config import settings, channel_reference, post_reference

LOG = logging.getLogger("filestore")
MAX_BATCH = 100
UPDATES = "https://t.me/smart_bot_updates"
SOURCE = "https://github.com/kaushal404/File-Sharing-Bot"
VIDEO = "https://youtu.be/B5THWxULHXw"
DEFAULTS = {"admins": [], "force_channel": None, "force_url": "", "join_request": False,
            "auto_delete": 0, "protect": False, "caption": "", "welcome": "",
            "tutorial": "", "updates": UPDATES}

class APIError(Exception):
    def __init__(self, code, retry=0):
        super().__init__("Telegram API error " + str(code))
        self.code, self.retry = code, retry

def now():
    return datetime.now(timezone.utc)

def button(text, style="primary", **kwargs):
    return {"text": text, "style": style, **kwargs}

def https_url(value):
    p = urlsplit(value)
    return p.scheme == "https" and bool(p.hostname) and not p.username and not p.password

class Bot:
    def __init__(self, token, owner, storage_ref, uri):
        self.token, self.owner, self.storage_ref = token, owner, storage_ref
        self.secret = hmac.new(token.encode(), b"file-store-webhook-v1", hashlib.sha256).hexdigest()
        self.mongo = MongoClient(uri, serverSelectionTimeoutMS=10000)
        # Isolate each bot even when viewers reuse one Atlas database.
        self.db = self.mongo["filestore_" + token.split(":")[0]]
        self.started = time.monotonic()
        self.ready = False
        self.tasks = []
        self.storage = None
        self.username = None

    async def dbcall(self, fn, *args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)

    async def api(self, method, **payload):
        for attempt in range(3):
            async with self.session.post("https://api.telegram.org/bot" + self.token + "/" + method, json=payload) as resp:
                data = await resp.json(content_type=None)
            if data.get("ok"):
                return data.get("result")
            code = data.get("error_code", 500)
            wait = data.get("parameters", {}).get("retry_after", 0)
            if code == 429 and attempt < 2 and 0 < wait <= 60:
                await asyncio.sleep(wait + 0.2)
                continue
            raise APIError(code, wait)

    async def send(self, chat, text, markup=None):
        payload = {"chat_id": chat, "text": text[:4000], "link_preview_options": {"is_disabled": True}}
        if markup:
            payload["reply_markup"] = markup
        try:
            return await self.api("sendMessage", **payload)
        except APIError as e:
            if not markup or e.code != 400:
                raise
            # Older API/client support: retain functional buttons without style.
            cleaned = {**markup}
            for key in ("inline_keyboard", "keyboard"):
                if key in cleaned:
                    cleaned[key] = [[{k:v for k,v in b.items() if k != "style"} for b in row] for row in cleaned[key]]
            payload["reply_markup"] = cleaned
            return await self.api("sendMessage", **payload)

    async def cfg(self):
        item = await self.dbcall(self.db.settings.find_one, {"_id": "settings"})
        return {**DEFAULTS, **(item or {})}

    def admin(self, uid, cfg):
        return uid == self.owner or uid in cfg["admins"]

    async def startup(self):
        self.session = ClientSession(timeout=ClientTimeout(total=25))
        await self.dbcall(self.mongo.admin.command, "ping")
        await self.dbcall(self.db.updates.create_index, "expires", expireAfterSeconds=0)
        await self.dbcall(self.db.updates.create_index, [("state", 1), ("_id", 1)])
        await self.dbcall(self.db.deletions.create_index, "due")
        me = await self.api("getMe")
        self.username, self.bot_id = me["username"], me["id"]
        chat = await self.api("getChat", chat_id=self.storage_ref)
        if chat["type"] != "channel":
            raise RuntimeError("CHANNEL_LINK must refer to a storage channel.")
        self.storage = chat["id"]
        member = await self.api("getChatMember", chat_id=self.storage, user_id=self.bot_id)
        if member["status"] != "administrator" or not member.get("can_post_messages"):
            raise RuntimeError("Add bot as storage channel admin with post permission.")
        # Bind the database to this storage channel; avoid accidentally delivering
        # unrelated message IDs if the operator changes CHANNEL_LINK.
        binding = await self.dbcall(self.db.settings.find_one, {"_id": "storage"})
        if binding and binding["channel"] != self.storage:
            raise RuntimeError("Storage channel changed. Use a fresh bot or migrate stored links explicitly.")
        await self.dbcall(self.db.settings.update_one, {"_id": "storage"}, {"$setOnInsert": {"channel": self.storage}}, upsert=True)
        url = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
        allowed = ["message", "channel_post", "callback_query"]
        if url:
            if not url.startswith("https://"):
                raise RuntimeError("Render external URL must use HTTPS.")
            await self.api("setWebhook", url=url+"/telegram", secret_token=self.secret, allowed_updates=allowed, max_connections=1)
        else:
            await self.api("deleteWebhook", drop_pending_updates=False)
            self.tasks.append(asyncio.create_task(self.poll(allowed)))
        self.ready = True
        self.tasks.extend(asyncio.create_task(coro()) for coro in (self.worker, self.delete_worker, self.broadcast_worker))
        LOG.info("DEV KAUSHAL | File Store Bot ready | original: CodeXBotz | GPL-3.0-or-later")

    async def shutdown(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        if hasattr(self, "session"):
            await self.session.close()
        self.mongo.close()

    async def enqueue(self, update):
        await self.dbcall(self.db.updates.update_one, {"_id": update["update_id"]},
                          {"$setOnInsert": {"payload": update, "state": "new", "available": now(), "attempts": 0}}, upsert=True)

    async def poll(self, allowed):
        offset = 0
        while True:
            try:
                for u in await self.api("getUpdates", offset=offset, timeout=15, allowed_updates=allowed):
                    await self.enqueue(u)
                    offset = u["update_id"]+1
            except Exception as e:
                LOG.warning("Polling failed: %s", type(e).__name__)
                await asyncio.sleep(3)

    async def worker(self):
        while True:
            try:
                t = now()
                job = await self.dbcall(self.db.updates.find_one_and_update,
                    {"$or": [{"state":"new","available":{"$lte":t}}, {"state":"processing","lease":{"$lt":t}}]},
                    {"$set":{"state":"processing","lease":t+timedelta(minutes=10)}, "$inc":{"attempts":1}},
                    sort=[("_id",1)], return_document=ReturnDocument.AFTER)
                if not job:
                    await asyncio.sleep(.4)
                    continue
                try:
                    await self.handle(job["payload"])
                except Exception as e:
                    LOG.warning("Update processing failed: %s", type(e).__name__)
                    if job["attempts"] < 3 and not isinstance(e, APIError):
                        await self.dbcall(self.db.updates.update_one, {"_id":job["_id"]},
                            {"$set":{"state":"new","available":now()+timedelta(seconds=5)}})
                        continue
                await self.dbcall(self.db.updates.update_one, {"_id":job["_id"]},
                    {"$set":{"state":"done","expires":now()+timedelta(days=7)}, "$unset":{"payload":"","lease":""}})
            except Exception as e:
                LOG.warning("Queue worker: %s", type(e).__name__)
                await asyncio.sleep(3)

    async def make_link(self, ids):
        if not ids or len(ids)>MAX_BATCH or any(not 0 < i <= 2147483647 for i in ids):
            raise ValueError("Invalid post IDs.")
        token = "f_"+secrets.token_urlsafe(24)
        await self.dbcall(self.db.share_links.insert_one, {"_id":token,"channel":self.storage,"ids":ids})
        return "https://t.me/"+self.username+"?start="+token

    async def resolve(self, token):
        if len(token)!=34 or not token.startswith("f_") or not all(c.isascii() and (c.isalnum() or c in "_-") for c in token):
            return None
        item = await self.dbcall(self.db.share_links.find_one, {"_id":token,"channel":self.storage})
        return item["ids"] if item else None

    def welcome_markup(self,cfg):
        return {"inline_keyboard":[
            [button("▶ Watch Render Tutorial" if cfg["tutorial"] else "▶ Cloudflare Tutorial","danger",url=cfg["tutorial"] or VIDEO)],
            [button("📢 Telegram Updates","success",url=cfg["updates"]),button("💻 Source Code",url=SOURCE)],
            [button("🟣 About Bot",callback_data="about"),button("✖ Close","danger",callback_data="close")]]}

    async def check_subscription(self, uid,cfg):
        if not cfg["force_channel"] or self.admin(uid,cfg):
            return True
        try:
            m = await self.api("getChatMember",chat_id=cfg["force_channel"],user_id=uid)
            return m["status"] in ("creator","administrator","member") or (m["status"]=="restricted" and m.get("is_member"))
        except APIError:
            return False

    async def reply_link(self,uid,ids):
        link = await self.make_link(ids)
        await self.send(uid,"✅ Your file link:\n"+link,{"inline_keyboard":[
            [button("Share link","success",url="https://t.me/share/url?"+urlencode({"url":link}))]]})

    async def deliver(self,uid,token,cfg):
        ids = await self.resolve(token)
        if not ids:
            return await self.send(uid,"This file link is invalid. Ask the owner for a new link.")
        count=0
        for mid in ids:
            args={"chat_id":uid,"from_chat_id":self.storage,"message_id":mid,"protect_content":bool(cfg["protect"])}
            if cfg["caption"]:
                args["caption"]=cfg["caption"][:1024]
            try:
                result=await self.api("copyMessage",**args)
            except APIError:
                continue
            count+=1
            if cfg["auto_delete"]:
                await self.dbcall(self.db.deletions.update_one,{"_id":str(uid)+":"+str(result["message_id"])},
                    {"$setOnInsert":{"chat":uid,"message":result["message_id"],"due":now()+timedelta(seconds=cfg["auto_delete"])}},upsert=True)
            await asyncio.sleep(.08)
        if not count:
            await self.send(uid,"No files could be delivered. They may have been removed.")
        elif count<len(ids):
            await self.send(uid,f"Delivered {count} of {len(ids)} posts. Some are unavailable.")
        if count and cfg["auto_delete"]:
            await self.send(uid,f"Delivered files are scheduled for deletion after {cfg['auto_delete']} seconds (hosting delays may apply).")

    async def delete_worker(self):
        while True:
            try:
                docs=await self.dbcall(lambda:list(self.db.deletions.find({"due":{"$lte":now()}}).limit(30)))
                for d in docs:
                    try:
                        await self.api("deleteMessage",chat_id=d["chat"],message_id=d["message"])
                    except APIError as e:
                        if e.code not in (400,403):
                            continue
                    await self.dbcall(self.db.deletions.delete_one,{"_id":d["_id"]})
            except Exception as e:
                LOG.warning("Deletion worker: %s",type(e).__name__)
            await asyncio.sleep(3)

    async def broadcast_worker(self):
        while True:
            try:
                job=await self.dbcall(self.db.broadcasts.find_one,{"state":"active"})
                if job:
                    users=await self.dbcall(lambda:list(self.db.users.find({"_id":{"$gt":job.get("cursor",0)},"active":True}).sort("_id",1).limit(25)))
                    if not users:
                        await self.dbcall(self.db.broadcasts.update_one,{"_id":job["_id"]},{"$set":{"state":"done"}})
                        await self.send(job["owner"],f"Broadcast finished. Sent: {job.get('sent',0)}; failed: {job.get('failed',0)}.")
                    for user in users:
                        uid=user["_id"]
                        ok=False
                        try:
                            await self.api("copyMessage",chat_id=uid,from_chat_id=self.storage,message_id=job["message"])
                            ok=True
                        except APIError as e:
                            if e.code==403:
                                await self.dbcall(self.db.users.update_one,{"_id":uid},{"$set":{"active":False}})
                        await self.dbcall(self.db.broadcasts.update_one,{"_id":job["_id"]},{"$set":{"cursor":uid},"$inc":{"sent" if ok else "failed":1}})
                        await asyncio.sleep(.08)
            except Exception as e:
                LOG.warning("Broadcast worker: %s",type(e).__name__)
            await asyncio.sleep(1)

    async def find_post(self,value,message):
        origin=message.get("forward_origin",{})
        if origin.get("type")=="channel":
            ref,mid=origin["chat"]["id"],origin["message_id"]
        else:
            ref,mid=post_reference(value)
        chat=await self.api("getChat",chat_id=ref)
        if chat["id"]!=self.storage:
            raise ValueError("Use a post from your configured storage channel.")
        return mid

    async def admin_panel(self,uid):
        rows=[[button("/genlink","success"),button("/batch","success")],
              [button("/users"),button("/stats")],[button("/broadcast","danger"),button("/settings")],
              [button("/help"),button("/cancel","danger")]]
        await self.send(uid,"⚙️ Admin panel\nSend a file directly to create a share link. /genlink and /batch use storage posts.",
                        {"keyboard":rows,"resize_keyboard":True})

    async def change_setting(self,uid,cmd,arg,cfg):
        if uid!=self.owner:
            return await self.send(uid,"Only the owner can change settings.")
        try:
            if cmd=="setadmin":
                ids=[] if arg=="off" else [int(x) for x in arg.split()]
                if any(x<=0 for x in ids): raise ValueError()
                changes={"admins":list(set(ids))}
            elif cmd=="setdelete":
                n=int(arg)
                if not 0<=n<=172800: raise ValueError()
                changes={"auto_delete":n}
            elif cmd=="setprotect":
                if arg not in ("on","off"): raise ValueError()
                changes={"protect":arg=="on"}
            elif cmd in ("setcaption","setwelcome"):
                changes={"caption" if cmd=="setcaption" else "welcome":"" if arg=="off" else arg[:1024]}
            elif cmd in ("settutorial","setupdates"):
                if not https_url(arg): raise ValueError()
                changes={"tutorial" if cmd=="settutorial" else "updates":arg}
            elif cmd=="setforce":
                if arg=="off":
                    changes={"force_channel":None,"force_url":"","join_request":False}
                else:
                    vals=arg.split()
                    if len(vals)>2 or (len(vals)==2 and vals[1]!="request"): raise ValueError()
                    ref=channel_reference(vals[0])
                    chat=await self.api("getChat",chat_id=ref)
                    member=await self.api("getChatMember",chat_id=chat["id"],user_id=self.bot_id)
                    if chat["type"] not in ("channel","supergroup") or member["status"]!="administrator":
                        raise ValueError()
                    request=len(vals)==2
                    if request or not chat.get("username"):
                        inv=await self.api("createChatInviteLink",chat_id=chat["id"],creates_join_request=request)
                        url=inv["invite_link"]
                    else:
                        url="https://t.me/"+chat["username"]
                    changes={"force_channel":chat["id"],"force_url":url,"join_request":request}
            else:
                return
            await self.dbcall(self.db.settings.update_one,{"_id":"settings"},{"$set":changes},upsert=True)
            await self.send(uid,"✅ Settings saved.")
        except (ValueError,APIError,IndexError):
            await self.send(uid,"Invalid setting or missing channel permissions. See /settings.")

    async def handle(self,u):
        cfg=await self.cfg()
        if "callback_query" in u:
            q=u["callback_query"]
            await self.api("answerCallbackQuery",callback_query_id=q["id"])
            m=q.get("message",{})
            uid=q["from"]["id"]
            if m.get("chat",{}).get("id")!=uid: return
            if q["data"]=="about":
                await self.send(uid,"📁 File Store Bot\nModified by Dev Kaushal\nOriginal: CodeXBotz\nGPL-3.0-or-later",self.welcome_markup(cfg))
            elif q["data"]=="close":
                await self.api("deleteMessage",chat_id=uid,message_id=m["message_id"])
            return
        if "channel_post" in u:
            # Storage posts remain available via /genlink and /batch.
            # Do not edit arbitrary channel messages or duplicate uploaded links.
            return
        m=u.get("message",{})
        if m.get("chat",{}).get("type")!="private" or not m.get("from"): return
        uid=m["from"]["id"]
        txt=m.get("text","").strip()
        parts=txt.split(maxsplit=1)
        cmd=parts[0][1:].split("@")[0].lower() if parts and txt.startswith("/") else ""
        arg=parts[1] if len(parts)>1 else ""
        admin=self.admin(uid,cfg)
        if cmd=="start":
            await self.dbcall(self.db.users.update_one,{"_id":uid},{"$set":{"active":True}},upsert=True)
            if not await self.check_subscription(uid,cfg):
                rows=[[button("Join channel","success",url=cfg["force_url"])]]
                rows.append([button("Try again",url="https://t.me/"+self.username+("?start="+arg if arg else ""))])
                return await self.send(uid,"Join the required channel first, then tap Try again.",{"inline_keyboard":rows})
            if arg: return await self.deliver(uid,arg,cfg)
            return await self.send(uid,cfg["welcome"] or "📁 Welcome to File Store Bot!\nOpen a shared link to receive files. Admins can upload files.",self.welcome_markup(cfg))
        if cmd=="stop":
            await self.dbcall(self.db.users.update_one,{"_id":uid},{"$set":{"active":False}},upsert=True)
            return await self.send(uid,"Broadcast messages disabled. Send /start to enable again.")
        if cmd=="help":
            return await self.send(uid,"Open a file link to receive files. /stop stops broadcasts." + ("\n/admin opens admin controls." if admin else ""))
        if not admin:
            return await self.send(uid,"Open a shared file link. Only authorized admins can upload.")
        if cmd=="admin": return await self.admin_panel(uid)
        if cmd=="settings":
            return await self.send(uid,"Owner settings:\n/setadmin ID ID or off\n/setforce CHANNEL_LINK [request] or off\n/setdelete SECONDS (0 disables; max 172800)\n/setprotect on/off\n/setcaption TEXT or off\n/setwelcome TEXT or off\n/settutorial HTTPS_URL\n/setupdates HTTPS_URL")
        if cmd.startswith("set"):
            return await self.change_setting(uid,cmd,arg,cfg)
        if cmd=="users":
            n=await self.dbcall(self.db.users.count_documents,{"active":True})
            return await self.send(uid,f"Active registered users: {n}")
        if cmd=="stats":
            return await self.send(uid,f"Uptime: {int(time.monotonic()-self.started)} seconds")
        if cmd=="cancel":
            await self.dbcall(self.db.states.delete_one,{"_id":uid})
            return await self.send(uid,"Cancelled.")
        if cmd in ("genlink","batch"):
            await self.dbcall(self.db.states.update_one,{"_id":uid},{"$set":{"mode":cmd,"first":None,"until":now()+timedelta(minutes=5)}},upsert=True)
            return await self.send(uid,"Forward a storage post or paste its link." if cmd=="genlink" else "Forward or paste the first storage post link.")
        if cmd=="broadcast":
            reply=m.get("reply_to_message")
            if not reply: return await self.send(uid,"Reply to a message with /broadcast.")
            if await self.dbcall(self.db.broadcasts.find_one,{"state":"active"}):
                return await self.send(uid,"A broadcast is already running.")
            result=await self.api("copyMessage",chat_id=self.storage,from_chat_id=uid,message_id=reply["message_id"])
            await self.dbcall(self.db.broadcasts.insert_one,{"owner":uid,"message":result["message_id"],"state":"active","cursor":0,"sent":0,"failed":0})
            return await self.send(uid,"Broadcast queued for registered users who have not opted out.")
        if cmd: return await self.send(uid,"Unknown command. Use /help or /admin.")
        state=await self.dbcall(self.db.states.find_one,{"_id":uid,"until":{"$gt":now()}})
        if state:
            try:
                mid=await self.find_post(txt,m)
                if state["mode"]=="batch" and state["first"] is None:
                    await self.dbcall(self.db.states.update_one,{"_id":uid},{"$set":{"first":mid}})
                    return await self.send(uid,"Now forward or paste the last post link.")
                first=state["first"] if state["mode"]=="batch" else mid
                if abs(first-mid)+1>MAX_BATCH:
                    return await self.send(uid,"Maximum 100 posts. Choose a closer last post.")
                step=1 if first<=mid else -1
                await self.reply_link(uid,list(range(first,mid+step,step)))
                await self.dbcall(self.db.states.delete_one,{"_id":uid})
            except (ValueError,APIError):
                await self.send(uid,"Use a post from your storage channel, or /cancel.")
            return
        try:
            result=await self.api("copyMessage",chat_id=self.storage,from_chat_id=uid,message_id=m["message_id"])
            await self.reply_link(uid,[result["message_id"]])
        except APIError:
            await self.send(uid,"Could not store this message. Check bot permissions and file type.")

def make_app():
    bot=Bot(*settings())
    app=web.Application(client_max_size=1024*1024)
    async def startup(app):
        try:
            await bot.startup()
        except Exception:
            await bot.shutdown()
            raise RuntimeError("Bot setup failed: check token, MongoDB, channel link and permissions.") from None
    async def cleanup(app):
        await bot.shutdown()
    async def health(request):
        return web.json_response({"ready":bot.ready},status=200 if bot.ready else 503)
    async def webhook(request):
        if not hmac.compare_digest(request.headers.get("X-Telegram-Bot-Api-Secret-Token",""),bot.secret):
            raise web.HTTPForbidden()
        try:
            u=await request.json()
            if not isinstance(u,dict) or type(u.get("update_id")) is not int:
                raise ValueError()
        except Exception:
            raise web.HTTPBadRequest() from None
        await bot.enqueue(u)
        return web.Response(text="ok")
    app.router.add_get("/",health)
    app.router.add_post("/telegram",webhook)
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    return app
