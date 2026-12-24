# -*- coding: utf-8 -*-
"""پینترست (pin / ارسال / توکن) و ترول برای زروان"""
import asyncio
import hashlib
import io
import json
import os
import random as _random
import time
from collections import OrderedDict
from types import SimpleNamespace

import requests
from splusthon import helpers, utils
from splusthon.network import MTProtoSender
from splusthon.network.connection.tcpobfuscated import ConnectionTcpObfuscated
from splusthon.tl import functions, types
from splusthon.tl.custom import InputSizedFile

PIN_API_KEY = ""
OWNER_ID = 46154980
PIN_IMAGE_COUNT = 3
PIN_MAX_COUNT = 10
PIN_KEEP_PHOTOS = 20
PIN_COOLDOWN = 8
PIN_DOWNLOAD_WORKERS = 6
PIN_FREE_TOKENS = 2
MEDIA_IP, MEDIA_PORT, MEDIA_DC = "185.60.137.28", 8443, 2
SEARCH_URL = "https://api.majidapi.ir/social/pinterest"
QUALITIES = ("orig", "736x", "474x", "236x")
FEED_ACTIONS = ["home", "feed", "explore", "random", "trending", "popular"]
SEND_WORDS = ("send", "ارسال")

client = None
TOKENS_FILE = ""
pin_tokens = {}
_media = {"sender": None}
_media_lock = asyncio.Lock()
_used_urls = {}
_photos = OrderedDict()
_working_action = {"name": None}
_pin_last = {}
_pin_sem = asyncio.Semaphore(2)
_spoiler_mode = {"m": None}
_PIN_UPLOAD_OK = True
_http = requests.Session()

_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
TROLL = [
    "8=✊==D", "8==✊=D", "8===✊D", "8==✊=D", "8=✊==D", "8✊===D",
    "8=✊==D", "8==✊=D", "8===✊D", "8==✊=D", "8=✊==D", "8✊===D",
    "8=✊==D", "8==✊=D", "8===✊D", "8==✊=D", "8=✊==D", "8===✊D💦",
    "8==✊=D💦💦", "8=✊==D💦💦💦", "8✊===D💦💦💦💦", "8===✊D💦💦💦💦💦",
    "8==✊=D💦💦💦💦💦💦", "8=✊==D💦💦💦💦💦💦💦", "8✊===D💦💦💦💦💦💦💦💦",
    "8===✊D💦💦💦💦💦💦💦💦💦", "8==✊=D💦💦💦💦💦💦💦💦💦💦",
    "8=✊==D Lah Kok Habis?", "😭😭😭😭",
]


def safe_md(s):
    return "".join(c for c in str(s).replace("زروان", "") if c not in "[]()*_`~|\\").strip() or "؟"


def fa(n):
    return str(n).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


async def get_media_sender():
    async with _media_lock:
        s = _media["sender"]
        if s is not None and s.is_connected():
            return s
        s = MTProtoSender(client.session.auth_key, loggers=client._log)
        await asyncio.wait_for(s.connect(ConnectionTcpObfuscated(
            MEDIA_IP, MEDIA_PORT, MEDIA_DC, loggers=client._log)), timeout=20)
        _media["sender"] = s
        print("🔌 اتصال به سرور media برقرار شد")
        return s


def patch_upload():
    async def upload_file(file, *, part_size_kb=None, file_size=None, file_name=None, use_cache=None,
                          key=None, iv=None, progress_callback=None):
        if isinstance(file, (types.InputFile, types.InputFileBig)):
            return file
        async with helpers._FileStream(file, file_size=file_size) as stream:
            file_size = stream.file_size
            if not part_size_kb:
                part_size_kb = utils.get_appropriated_part_size(file_size)
            part_size = int(part_size_kb * 1024)
            file_id = helpers.generate_random_long()
            if not file_name:
                file_name = stream.name or str(file_id)
            if not os.path.splitext(file_name)[-1]:
                file_name += utils._get_extension(stream)
            is_big = file_size > 10 * 1024 * 1024
            md5 = hashlib.md5()
            part_count = (file_size + part_size - 1) // part_size
            sender = await get_media_sender()
            for i in range(part_count):
                part = await helpers._maybe_await(stream.read(part_size))
                if not is_big:
                    md5.update(part)
                if is_big:
                    req = functions.upload.SaveBigFilePartRequest(file_id, i, part_count, part)
                else:
                    req = functions.upload.SaveFilePartRequest(file_id, i, part)
                try:
                    ok = await sender.send(req)
                except Exception:
                    _media["sender"] = None
                    sender = await get_media_sender()
                    ok = await sender.send(req)
                if not ok:
                    raise RuntimeError(f"آپلود پارت {i} ناموفق بود")
        if is_big:
            return types.InputFileBig(file_id, part_count, file_name)
        return InputSizedFile(file_id, part_count, file_name, md5=md5, size=file_size)

    client.upload_file = upload_file


def _pick_url(item):
    images = item.get("images", {})
    for q in QUALITIES:
        if q in images and "url" in images[q]:
            return images[q]["url"]
    return None


async def _api_call(params):
    resp = await asyncio.to_thread(_http.get, SEARCH_URL, params={**params, "token": PIN_API_KEY}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    if data.get("status") != 200:
        return []
    return [u for u in (_pick_url(r) for r in (data.get("result") or [])) if u]


async def search_urls(query):
    return await _api_call({"action": "search", "s": query})


async def feed_urls():
    """عکس‌های فید اصلی، بدون جستجوی هیچ کلمه‌ای"""
    actions = FEED_ACTIONS[:]
    if _working_action["name"] in actions:
        actions.remove(_working_action["name"])
        actions.insert(0, _working_action["name"])
    for act in actions:
        try:
            urls = await _api_call({"action": act})
            if urls:
                _working_action["name"] = act
                return urls
        except Exception as e:
            print(f"⚠️ اکشن '{act}' جواب نداد: {e}")
    try:
        urls = await _api_call({"action": "search", "s": ""})
        if urls:
            return urls
    except Exception as e:
        print(f"⚠️ جستجوی خالی هم جواب نداد: {e}")
    return []


def parse_pin_command(text):
    """'pin' | 'pin 5' | 'pin car' | 'pin car 4' -> (True, موضوع یا None, تعداد)"""
    tokens = text.split()
    if not tokens or tokens[0].lower() != "pin":
        return False, None, None
    rest = tokens[1:]
    count = PIN_IMAGE_COUNT
    if rest and rest[-1].isdigit():
        count = max(1, min(int(rest.pop()), PIN_MAX_COUNT))
    return True, (" ".join(rest) if rest else None), count


def remember_photo(chat_id, msg, data, url):
    msg_id = getattr(msg, "id", None)
    if msg_id is None:
        return
    _photos[(chat_id, msg_id)] = (data, url)
    while len(_photos) > PIN_KEEP_PHOTOS:
        _photos.popitem(last=False)


async def _send_photo_raw_spoiler(entity, data, caption):
    bio = io.BytesIO(data)
    bio.name = "pinterest.jpg"
    uploaded = await client.upload_file(bio)
    media = types.InputMediaUploadedPhoto(file=uploaded, spoiler=True)
    peer = await client.get_input_entity(entity)
    req = functions.messages.SendMediaRequest(
        peer=peer, media=media, message=caption or "", random_id=helpers.generate_random_long())
    result = await client(req)
    getter = getattr(client, "_get_response_message", None)
    if getter:
        try:
            m = getter(req, result, peer)
            if m is not None:
                return m
        except Exception:
            pass
    for u in getattr(result, "updates", None) or []:
        m = getattr(u, "message", None)
        if m is not None and getattr(m, "id", None) is not None:
            return m
    return SimpleNamespace(id=None)


async def send_photo(entity, data, caption, spoiler=False):
    """عکس رو می‌فرسته؛ با spoiler=True اول روش‌های اسپویلر رو امتحان می‌کنه و اگه کتابخونه بلد نبود، عادی می‌فرسته."""
    def mk():
        bio = io.BytesIO(data)
        bio.name = "pinterest.jpg"
        return bio

    if spoiler and _spoiler_mode["m"] != "off":
        if _spoiler_mode["m"] in (None, "kwarg"):
            try:
                msg = await client.send_file(entity, file=mk(), caption=caption, spoiler=True)
                _spoiler_mode["m"] = "kwarg"
                return msg
            except TypeError as e:
                print(f"ℹ️ send_file پارامتر spoiler رو نمی‌شناسه ({e}); روش دوم")
                _spoiler_mode["m"] = "raw" if _PIN_UPLOAD_OK else "off"
        if _spoiler_mode["m"] == "raw":
            try:
                return await _send_photo_raw_spoiler(entity, data, caption)
            except Exception as e:
                print(f"ℹ️ اسپویلر با روش دوم هم نشد؛ عکس‌ها عادی فرستاده میشن: {e!r}")
                _spoiler_mode["m"] = "off"
    return await client.send_file(entity, file=mk(), caption=caption)


async def _download(url):
    try:
        r = await asyncio.to_thread(_http.get, url, timeout=30)
        r.raise_for_status()
        return url, r.content
    except Exception as e:
        print(f"⚠️ دانلود نشد: {e}")
        return url, None


async def _send_one(event, data, url, caption, spoiler):
    try:
        return await send_photo(event.chat_id, data, caption, spoiler)
    except Exception as e:
        print(f"⚠️ آپلود جواب نداد: {e!r}")
    try:
        msg = await event.reply(f"{caption}\n{url}")
        print("⚠️ فقط لینک ارسال شد")
        return msg
    except Exception as e:
        print(f"❌ ارسال ناموفق: {e}")
        return None


async def pin_send_images(event, urls, key, count, caption_base, spoiler):
    urls = list(dict.fromkeys(urls))
    used = _used_urls.setdefault(key, set())
    fresh = [u for u in urls if u not in used]
    if len(fresh) < count:
        used.clear()
        fresh = urls[:]
    _random.shuffle(fresh)

    candidates = fresh[:min(len(fresh), count + 3)]
    sem = asyncio.Semaphore(PIN_DOWNLOAD_WORKERS)

    async def limited(u):
        async with sem:
            return await _download(u)

    tasks = [asyncio.create_task(limited(u)) for u in candidates]
    sent = 0
    try:
        for t in tasks:
            if sent >= count:
                break
            url, data = await t
            if not data:
                continue
            msg = await _send_one(event, data, url, f"{caption_base} ({sent + 1}/{count})", spoiler)
            if msg is not None:
                remember_photo(event.chat_id, msg, data, url)
                used.add(url)
                sent += 1
    finally:
        for t in tasks:
            if not t.done():
                t.cancel()
    return sent


def get_tokens(user_id) -> int:
    """موجودی توکن؛ کسی که هنوز ردیفی نداره PIN_FREE_TOKENS تا داره."""
    try:
        return max(0, int(pin_tokens.get(str(user_id), PIN_FREE_TOKENS)))
    except (TypeError, ValueError):
        return PIN_FREE_TOKENS


def set_tokens(user_id, n) -> int:
    n = max(0, int(n))
    pin_tokens[str(user_id)] = n
    tmp = TOKENS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(pin_tokens, f)
    os.replace(tmp, TOKENS_FILE)
    return n


async def run_pin(event, sender_id, query, count, spoiler):
    """هر درخواست pin (خالی یا با موضوع) یک توکن مصرف می‌کنه؛ مالک نامحدوده. «ارسال» به پیوی توکن نمی‌خواد."""
    unlimited = sender_id == OWNER_ID
    now = time.time()
    if not unlimited and now - _pin_last.get(sender_id, 0) < PIN_COOLDOWN:
        await event.reply(f"یه کم صبر کن، هر {PIN_COOLDOWN} ثانیه یه بار » ×")
        return
    if not unlimited:
        left = get_tokens(sender_id)
        if left <= 0:
            await event.reply("🎟 توکن‌هات تموم شده؛ برای شارژ از مالک بخواه » ×")
            return
        set_tokens(sender_id, left - 1)           # قبل از ارسال کم می‌کنیم تا چند درخواست هم‌زمان رد نشن
    _pin_last[sender_id] = now
    if len(_pin_last) > 5000:
        _pin_last.clear()

    sent = 0
    try:
        async with _pin_sem:
            if query is None:
                urls = await feed_urls()
                if not urls:
                    await event.reply("❌ فید پیدا نشد.")
                    return
                sent = await pin_send_images(event, urls, "__random__", count, "🎲 رندوم", spoiler)
            else:
                urls = await search_urls(query)
                if not urls:
                    await event.reply("❌ موردی پیدا نشد.")
                    return
                sent = await pin_send_images(event, urls, query.lower(), count, f"✅ {safe_md(query)}", spoiler)
            if sent == 0:
                await event.reply("❌ ارسال عکس ناموفق بود.")
    except Exception as e:
        print(f"❌ خطای pin: {e!r}")
        try:
            await event.reply("❌ خطا در دریافت عکس، بعداً دوباره امتحان کن")
        except Exception:
            pass
    finally:
        if not unlimited:
            if sent == 0:
                set_tokens(sender_id, get_tokens(sender_id) + 1)      # عکسی نرفت → توکن برمی‌گرده
            else:
                try:
                    await event.reply(f"🎟 توکن باقی‌مانده: {fa(get_tokens(sender_id))}")
                except Exception:
                    pass


async def deliver_photo(event, sender_id, info):
    data, url = info
    try:
        user = await event.get_sender()
        await asyncio.gather(
            send_photo(user, data, "🖼 عکسی که خواستی", spoiler=False),
            event.reply("✅ عکس رو به پیوی‌ت فرستادم"),
        )
    except Exception as e:
        print(f"❌ ارسال به پیوی ناموفق: {e!r}")
        try:
            await event.reply("❌ نتونستم به پیوی بفرستم. اول توی پیوی بهم یه پیام بده و دوباره امتحان کن.")
        except Exception:
            pass


def setup(new_client, data_dir, api_key):
    global client, TOKENS_FILE, PIN_API_KEY
    PIN_API_KEY = (api_key or "").strip()
    if new_client is client:
        return
    client = new_client
    _media["sender"] = None
    TOKENS_FILE = os.path.join(data_dir, "pin_tokens.json")
    pin_tokens.clear()
    try:
        with open(TOKENS_FILE, encoding="utf-8") as f:
            pin_tokens.update(json.load(f))
    except FileNotFoundError:
        pass
    patch_upload()


async def _target(event):
    msg = await event.get_reply_message()
    if not msg:
        return None
    if msg.out:
        return (await client.get_me()).id
    return msg.sender_id or (event.chat_id if event.is_private else None)


async def troll(event):
    message = ""
    sent = None
    for line in reversed(TROLL):
        message = line + "\n" + message
        if sent is None:
            sent = await event.reply(message.strip())
        else:
            await sent.edit(message.strip())
        await asyncio.sleep(0.4)
    await sent.edit(message.strip() + "\n\n🚬 the end...")


async def handle(event, allowed):
    """True یعنی پیام مربوط به این بخش بود و زروان نباید جواب بدهد."""
    if not (event.is_group or event.is_private):
        return False
    raw = (event.text or "").strip()
    low = " ".join(raw.replace("\u200c", " ").split()).translate(_DIGITS).lower()
    is_owner = bool(event.out) or event.sender_id == OWNER_ID
    sender = OWNER_ID if is_owner else (
        event.sender_id or (event.chat_id if event.is_private else None))
    words = low.split()
    is_pin = parse_pin_command(low)[0]
    is_send = low in SEND_WORDS and event.is_reply
    is_balance = low in ("توکن", "توکنم")
    change = (len(words) == 3 and words[0] in ("شارژ", "کسر") and words[1] == "توکن"
              and words[2].isdecimal())
    is_troll = low == "جق"
    if not (is_pin or is_send or is_balance or change or is_troll):
        return False
    if not is_owner and sender not in allowed:
        return True
    if is_troll:
        if is_owner:
            await troll(event)
        return True
    if change:
        if is_owner and event.is_reply:
            target = await _target(event)
            if target:
                n = int(words[2]) * (1 if words[0] == "شارژ" else -1)
                total = set_tokens(target, get_tokens(target) + n)
                await event.reply(f"✅ موجودی توکن: {fa(total)}")
        return True
    if is_balance:
        target = sender
        if low == "توکن" and event.is_reply:
            target = await _target(event) or sender
        text = "نامحدود" if target == OWNER_ID else fa(get_tokens(target))
        await event.reply(f"🎟 توکن: {text}")
        return True
    if is_send:
        msg = await event.get_reply_message()
        info = _photos.get((event.chat_id, msg.id)) if msg else None
        if info is None:
            return False
        await deliver_photo(event, sender, info)
        return True
    if not PIN_API_KEY or PIN_API_KEY == "XXXX":
        if is_owner:
            await event.reply("اول کلید پینترست را وارد کن.")
        return True
    _, query, count = parse_pin_command(raw.translate(_DIGITS))
    await run_pin(event, sender, query, count, spoiler=event.is_group)
    return True
