import asyncio
import os
import tempfile
from contextlib import asynccontextmanager
import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, StreamingResponse

try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

API_ID = int(os.environ.get("API_ID", "22620737"))
API_HASH = os.environ.get("API_HASH", "d9bb1f56afc148bfba0e5a5632e8ee62")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9171364315:AAEP943ntRFWPQ_j_EStFzO_jFYZFzi3pYM")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "2065836523"))
DB_CHANNEL = int(os.environ.get("DB_CHANNEL", "-1006047724021"))
BASE_URL = os.environ.get("BASE_URL", "https://stream-bot-b3y0.onrender.com").rstrip("/")
STREAMTAPE_LOGIN = os.environ.get("STREAMTAPE_LOGIN", "cc8b8f462b07cc0230af")
STREAMTAPE_KEY = os.environ.get("STREAMTAPE_KEY", "lx1OY9zpvvc7qJm")

BACKUP_LINKS: dict[int, str] = {}

bot = Client(
    "stream_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN,
    in_memory=True,
)


def is_admin(msg) -> bool:
    return bool(msg.from_user and msg.from_user.id == ADMIN_ID)


async def upload_to_streamtape(file_path: str) -> str | None:
    if not STREAMTAPE_LOGIN or not STREAMTAPE_KEY:
        return None
    async with aiohttp.ClientSession() as session:
        url_endpoint = (
            f"https://api.streamtape.com/file/ul"
            f"?login={STREAMTAPE_LOGIN}&key={STREAMTAPE_KEY}"
        )
        async with session.get(url_endpoint) as resp:
            data = await resp.json()
            if data.get("status") != 200:
                return None
            upload_url = data["result"]["url"]

        form = aiohttp.FormData()
        with open(file_path, "rb") as fh:
            form.add_field("file1", fh, filename=os.path.basename(file_path))
            async with session.post(upload_url, data=form) as resp:
                up_data = await resp.json()
                if up_data.get("status") == 200:
                    file_id = up_data["result"]["id"]
                    return f"https://streamtape.com/e/{file_id}"
    return None


@bot.on_message(filters.command("start") & filters.private)
async def start_cmd(_, msg):
    if not is_admin(msg):
        await msg.reply_text("यह बोट सिर्फ़ Admin के लिए है।")
        return
    await msg.reply_text(
        "नमस्ते! Stream Bot तैयार है।\n\n"
        "• कोई भी वीडियो या डॉक्यूमेंट (150 MB तक) भेजें — DB चैनल में सेव और Streamtape बैकअप बनेगा।\n"
        "• /help — सभी कमांड्स देखें\n"
        "• /status — कॉन्फ़िगरेशन और बैकअप काउंट चेक करें"
    )


@bot.on_message(filters.command("help") & filters.private)
async def help_cmd(_, msg):
    if not is_admin(msg):
        await msg.reply_text("यह बोट सिर्फ़ Admin के लिए है।")
        return
    await msg.reply_text(
        "कमांड्स:\n"
        "/start — बोट शुरू करें\n"
        "/help — मदद देखें\n"
        "/status — BASE_URL, DB चैनल और cached backup links देखें"
    )


@bot.on_message(filters.command("status") & filters.private)
async def status_cmd(_, msg):
    if not is_admin(msg):
        await msg.reply_text("यह बोट सिर्फ़ Admin के लिए है।")
        return
    streamtape_ok = "Enabled" if (STREAMTAPE_LOGIN and STREAMTAPE_KEY) else "Disabled"
    await msg.reply_text(
        f"Status: Online\n"
        f"BASE_URL: {BASE_URL}\n"
        f"DB_CHANNEL: {DB_CHANNEL}\n"
        f"Streamtape Backup: {streamtape_ok}\n"
        f"Cached Backup Links: {len(BACKUP_LINKS)}"
    )


@bot.on_message(filters.private & (filters.video | filters.document))
async def save_file(_, msg):
    if not is_admin(msg):
        await msg.reply_text("सिर्फ़ Admin फ़ाइल अपलोड कर सकता है।")
        return

    media = msg.video or msg.document
    if media.file_size > 150 * 1024 * 1024:
        await msg.reply_text("फ़िलहाल 150 MB तक की फ़ाइलें ही सपोर्टेड हैं।")
        return

    status_msg = await msg.reply_text("DB चैनल में सेव हो रहा है...")
    saved = await msg.copy(DB_CHANNEL)

    backup_url = ""
    if STREAMTAPE_LOGIN and STREAMTAPE_KEY:
        await status_msg.edit_text("Streamtape बैकअप तैयार हो रहा है...")
        with tempfile.TemporaryDirectory() as tmpdir:
            filename = getattr(media, "file_name", None) or "video.mp4"
            local_path = await bot.download_media(msg, file_name=os.path.join(tmpdir, filename))
            if local_path:
                uploaded = await upload_to_streamtape(local_path)
                if uploaded:
                    backup_url = uploaded
                    BACKUP_LINKS[saved.id] = uploaded

    watch_url = f"{BASE_URL}/watch/{saved.id}"
    rows = [[InlineKeyboardButton("Watch in Mini App", url=watch_url)]]
    if backup_url:
        rows.append([InlineKeyboardButton("Backup Mirror (Streamtape)", url=backup_url)])

    await status_msg.edit_text(
        f"तैयार है:\n{watch_url}",
        reply_markup=InlineKeyboardMarkup(rows),
    )


@asynccontextmanager
async def lifespan(_: FastAPI):
    await bot.start()
    try:
        yield
    finally:
        try:
            await bot.stop()
        except RuntimeError:
            pass


app = FastAPI(lifespan=lifespan)


@app.api_route("/", methods=["GET", "HEAD"])
async def root():
    return {"service": "stream-bot", "status": "running", "health": "/health"}


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/watch/{msg_id}", response_class=HTMLResponse)
async def watch(msg_id: int):
    fallback_url = BACKUP_LINKS.get(msg_id, "")
    stream_url = f"{BASE_URL}/stream/{msg_id}"
    return f"""<!doctype html>
<html>
<head>
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <style>
    body {{ margin:0; background:#000; color:#fff; font-family:sans-serif; display:flex; flex-direction:column; height:100vh; }}
    video, iframe {{ width:100%; height:100%; border:0; display:block; }}
    #bar {{ position:fixed; bottom:12px; left:12px; right:12px; display:flex; gap:8px; justify-content:center; z-index:10; }}
    button {{ padding:8px 14px; border:0; border-radius:6px; background:#222; color:#fff; }}
  </style>
</head>
<body>
  <video id="vid" src="{stream_url}" controls autoplay playsinline></video>
  <iframe id="fb" style="display:none" allowfullscreen></iframe>
  <div id="bar">
    <button onclick="manualReload()">Reload</button>
    <button id="fbBtn" style="display:none" onclick="switchFallback()">Switch to Backup</button>
  </div>
  <script>
    const FALLBACK = {fallback_url!r};
    const vid = document.getElementById("vid");
    const fb = document.getElementById("fb");
    const fbBtn = document.getElementById("fbBtn");
    let reloads = 0;

    function switchFallback() {{
      if (!FALLBACK) return;
      vid.pause();
      vid.style.display = "none";
      fb.src = FALLBACK;
      fb.style.display = "block";
    }}

    function manualReload() {{
      reloads += 1;
      if (reloads >= 2 && FALLBACK) {{
        switchFallback();
        return;
      }}
      vid.load();
      vid.play().catch(() => {{}});
    }}

    vid.addEventListener("error", () => {{
      if (FALLBACK) fbBtn.style.display = "inline-block";
      if (reloads >= 1 && FALLBACK) switchFallback();
    }});
  </script>
</body>
</html>"""


@app.get("/stream/{msg_id}")
async def stream(msg_id: int, request: Request):
    m = await bot.get_messages(DB_CHANNEL, msg_id)
    media = m.video or m.document
    size = media.file_size
    start, end = 0, size - 1
    if rng := request.headers.get("range"):
        s, e = rng.replace("bytes=", "").split("-")
        start = int(s)
        end = min(int(e), size - 1) if e else min(start + 2 * 1024 * 1024 - 1, size - 1)

    offset, limit = start // 1024, (end - start) // 1024 + 1
    headers = {
        "Content-Range": f"bytes {start}-{end}/{size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(end - start + 1),
    }
    return StreamingResponse(
        bot.stream_media(m, offset=offset, limit=limit),
        status_code=206,
        media_type=media.mime_type or "video/mp4",
        headers=headers,
    )
