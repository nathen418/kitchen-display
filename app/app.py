"""Kitchen display: shows the latest recipe link chosen in Home Assistant.

GET  /                  display page (polls /api/current)
GET  /api/current       current link + parsed recipe
GET  /api/history       recent links (newest first, summaries)
GET  /api/entry/<id>    one recent link in full
GET  /api/qr/<id>.svg   QR code for a recent link (open it on a phone)
POST /api/set           {"url": "...", "mode": "recipe"|"site"}  (Authorization: Bearer <KITCHEN_SECRET>)
GET  /healthz

Home Assistant pushes to /api/set (rest_command); the app never connects to HA.
The display page never navigates away from the app: sites that allow embedding are shown in an
iframe, the rest get a card with a QR code. That keeps the page usable inside a Home Assistant
dashboard (webpage card) and means the panel never needs a reboot to get back.
"""
import asyncio
import hmac
import io
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import urlparse

import aiohttp
import segno
from aiohttp import web

from pageinfo import frame_policy, page_info, site_name
from recipe import extract_recipe

VERSION = "2.0.0"
log = logging.getLogger("kitchen")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
STATE_FILE = DATA / "state.json"
SECRET = os.environ.get("KITCHEN_SECRET", "")
# Which sites may embed the display page (CSP frame-ancestors), e.g. your Home Assistant origin.
FRAME_ANCESTORS = os.environ.get("FRAME_ANCESTORS", "").split()
HISTORY_MAX = max(1, int(os.environ.get("HISTORY_MAX", "12")))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36")
STATIC = Path(__file__).parent / "static"
MAX_PAGE = 6 * 1024 * 1024
HTTP = web.AppKey("http", aiohttp.ClientSession)
ENTRY_KEYS = ("id", "url", "mode", "show", "recipe", "page", "frame", "error", "updated")

state = {"id": 0, "url": None, "mode": "recipe", "show": "idle", "recipe": None, "page": None,
         "frame": None, "error": None, "updated": None, "history": []}
lock = asyncio.Lock()


def load_state():
    try:
        state.update(json.loads(STATE_FILE.read_text()))
    except FileNotFoundError:
        pass
    except Exception as e:  # corrupt file: start empty, keep the bad file for inspection
        log.error("state file unreadable (%s); starting empty", e)
        STATE_FILE.rename(STATE_FILE.with_suffix(".bad"))
    state.setdefault("history", [])
    # a v1 state file has no history yet: seed it with the current entry
    if state["url"] and not state["history"]:
        state["history"] = [entry(state)]


def save_state():
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE_FILE)


def entry(src):
    return {k: src.get(k) for k in ENTRY_KEYS}


def summary(e):
    page = e.get("page") or {}
    r = e.get("recipe") or {}
    return {"id": e["id"], "url": e["url"], "show": e["show"], "updated": e["updated"],
            "name": r.get("name") or page.get("title") or e["url"],
            "site": r.get("site") or page.get("site") or site_name(e["url"] or ""),
            "image": r.get("image") or page.get("image")}


def mode_from(value):
    v = (value or "").strip().lower()
    if v in ("site", "full website", "website", "full site"):
        return "site"
    return "recipe"


def valid_url(url):
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc) and len(url) <= 2048


async def fetch_page(session, url):
    """Returns (html, final_url, headers). Raises on network errors and HTTP >= 400."""
    headers = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
               "Accept-Language": "en-US,en;q=0.9"}
    async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=20),
                           max_redirects=10) as r:
        if r.status >= 400:
            raise RuntimeError(f"site returned HTTP {r.status}")
        chunks, size = [], 0
        async for chunk in r.content.iter_chunked(64 * 1024):  # read(n) may return a partial body
            chunks.append(chunk)
            size += len(chunk)
            if size >= MAX_PAGE:
                break
        return b"".join(chunks).decode(r.charset or "utf-8", errors="replace"), str(r.url), r.headers


async def set_link(app, url, mode, source):
    url = url.strip()
    if not valid_url(url):
        raise ValueError("not an http(s) URL")
    recipe, error, page, frame = None, None, None, "unknown"
    try:
        html, final_url, headers = await fetch_page(app[HTTP], url)
        frame = frame_policy(headers)
        page = page_info(html, final_url)
        if mode == "recipe":
            recipe = extract_recipe(html, final_url)
            if not recipe:
                error = "no recipe data found on the page"
    except Exception as e:
        error = str(e) or e.__class__.__name__
    if page is None:
        page = {"title": None, "image": None, "site": site_name(url)}
    # recipe view when we have a recipe; otherwise the site itself (embedded, or a QR card)
    show = "recipe" if recipe else "site"
    async with lock:
        state.update({"id": state["id"] + 1, "url": url, "mode": mode, "show": show,
                      "recipe": recipe, "page": page, "frame": frame, "error": error,
                      "updated": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        hist = [h for h in state["history"] if h.get("url") != url]
        state["history"] = [entry(state)] + hist[:HISTORY_MAX - 1]
        save_state()
        res = entry(state)
    log.info("set from %s: id=%s mode=%s show=%s frame=%s url=%s%s", source, res["id"], mode,
             show, frame, url, f" ({error})" if error else "")
    return res


def find_entry(entry_id):
    for e in state["history"]:
        if e["id"] == entry_id:
            return e
    return None


# ---------------- HTTP ----------------

@web.middleware
async def security_headers(request, handler):
    resp = await handler(request)
    resp.headers["Content-Security-Policy"] = "frame-ancestors 'self' " + " ".join(FRAME_ANCESTORS)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


async def index(request):
    return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


async def current(request):
    return web.json_response(entry(state), headers={"Cache-Control": "no-store"})


async def history(request):
    return web.json_response([summary(e) for e in state["history"]],
                             headers={"Cache-Control": "no-store"})


def entry_from(request):
    try:
        e = find_entry(int(request.match_info["id"]))
    except ValueError:
        e = None
    if not e:
        raise web.HTTPNotFound()
    return e


async def get_entry(request):
    return web.json_response(entry_from(request), headers={"Cache-Control": "no-store"})


async def qr(request):
    e = entry_from(request)
    buf = io.BytesIO()  # a standalone SVG document (with xmlns), so it works as an <img> source
    segno.make(e["url"], error="m").save(buf, kind="svg", scale=8, border=2, dark="#000",
                                         light="#fff", xmldecl=False)
    return web.Response(body=buf.getvalue(), content_type="image/svg+xml",
                        headers={"Cache-Control": "max-age=86400"})


async def api_set(request):
    auth = request.headers.get("Authorization", "")
    given = auth[7:] if auth.startswith("Bearer ") else request.headers.get("X-Kitchen-Secret", "")
    if not SECRET or not hmac.compare_digest(given.encode(), SECRET.encode()):
        return web.json_response({"error": "unauthorized"}, status=401)
    try:
        body = await request.json()
        res = await set_link(request.app, str(body.get("url", "")), mode_from(body.get("mode")), "api")
    except (ValueError, json.JSONDecodeError, AttributeError) as e:
        return web.json_response({"error": str(e)}, status=400)
    return web.json_response({"ok": True, "id": res["id"], "show": res["show"],
                              "frame": res["frame"], "error": res["error"]})


async def healthz(request):
    return web.json_response({"ok": True, "version": VERSION})


async def http_session(app):
    async with aiohttp.ClientSession() as session:
        app[HTTP] = session
        yield


def make_app():
    app = web.Application(client_max_size=64 * 1024, middlewares=[security_headers])
    app.router.add_get("/", index)
    app.router.add_get("/api/current", current)
    app.router.add_get("/api/history", history)
    app.router.add_get(r"/api/entry/{id:\d+}", get_entry)
    app.router.add_get(r"/api/qr/{id:\d+}.svg", qr)
    app.router.add_post("/api/set", api_set)
    app.router.add_get("/healthz", healthz)
    app.cleanup_ctx.append(http_session)
    return app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not SECRET or len(SECRET) < 32:
        raise SystemExit("KITCHEN_SECRET must be set (32+ chars)")
    DATA.mkdir(parents=True, exist_ok=True)
    load_state()
    log.info("kitchen display %s, frame-ancestors: 'self' %s", VERSION, " ".join(FRAME_ANCESTORS))
    web.run_app(make_app(), host="0.0.0.0", port=8080, access_log=None)


if __name__ == "__main__":
    main()
