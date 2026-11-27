"""Tests: python -m unittest discover -s tests   (needs aiohttp + segno; no network access)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from multidict import CIMultiDict

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
os.environ.setdefault("KITCHEN_SECRET", "x" * 40)
os.environ.setdefault("FRAME_ANCESTORS", "https://ha.example.com")
os.environ.setdefault("HISTORY_MAX", "3")

from aiohttp.test_utils import AioHTTPTestCase  # noqa: E402

import app as kd  # noqa: E402
from pageinfo import frame_policy, page_info  # noqa: E402

RECIPE_HTML = """<html><head><title>Ignored</title>
<meta property="og:title" content="Best Chili">
<script type="application/ld+json">{"@type": "Recipe", "name": "Best Chili",
 "recipeIngredient": ["1 lb beef", "1 can beans"],
 "recipeInstructions": [{"@type": "HowToStep", "text": "Brown the beef."},
                        {"@type": "HowToStep", "text": "Add beans."}]}</script>
</head><body>x</body></html>"""
PLAIN_HTML = """<html><head><title>  A  &amp; B </title>
<meta property="og:image" content="/img/pic.jpg"><meta property="og:site_name" content="Some Site">
</head><body>no recipe</body></html>"""


class PageInfoTests(unittest.TestCase):
    def test_title_image_site(self):
        p = page_info(PLAIN_HTML, "https://www.example.com/a/b")
        self.assertEqual(p, {"title": "A & B", "image": "https://www.example.com/img/pic.jpg",
                             "site": "Some Site"})

    def test_site_falls_back_to_host(self):
        self.assertEqual(page_info("<html></html>", "https://www.foo.org/x")["site"], "foo.org")

    def test_frame_policy(self):
        def h(**kw):
            d = CIMultiDict()
            for k, v in kw.items():
                d.add(k.replace("_", "-"), v)
            return d
        self.assertEqual(frame_policy(h()), "ok")
        self.assertEqual(frame_policy(h(X_Frame_Options="SAMEORIGIN")), "blocked")
        self.assertEqual(frame_policy(h(X_Frame_Options="deny")), "blocked")
        self.assertEqual(frame_policy(h(Content_Security_Policy="default-src 'self'")), "ok")
        self.assertEqual(frame_policy(h(Content_Security_Policy="frame-ancestors 'self'")), "blocked")
        self.assertEqual(frame_policy(h(Content_Security_Policy="img-src *; frame-ancestors *")), "ok")
        self.assertEqual(frame_policy({"X-Frame-Options": "DENY"}), "blocked")  # plain dict


class AppTests(AioHTTPTestCase):
    pages = {}

    async def get_application(self):
        self.tmp = tempfile.TemporaryDirectory()
        kd.STATE_FILE = Path(self.tmp.name) / "state.json"
        kd.state.update({"id": 0, "url": None, "history": []})

        async def fake_fetch(session, url):
            if url not in self.pages:
                raise RuntimeError("site returned HTTP 403")
            html, headers = self.pages[url]
            return html, url, CIMultiDict(headers)
        kd.fetch_page = fake_fetch
        return kd.make_app()

    async def tearDownAsync(self):
        await super().tearDownAsync()
        self.tmp.cleanup()

    async def push(self, url, mode="Recipe view", secret=None):
        return await self.client.post("/api/set", json={"url": url, "mode": mode},
                                      headers={"Authorization": "Bearer " + (secret or kd.SECRET)})

    async def test_auth_required(self):
        r = await self.push("https://a.example/r", secret="wrong" * 10)
        self.assertEqual(r.status, 401)

    async def test_recipe_then_blocked_site_then_unreachable(self):
        self.pages = {"https://a.example/chili": (RECIPE_HTML, {"X-Frame-Options": "DENY"}),
                      "https://b.example/page": (PLAIN_HTML, {"X-Frame-Options": "SAMEORIGIN"}),
                      "https://c.example/open": (PLAIN_HTML, {})}
        r = await (await self.push("https://a.example/chili")).json()
        self.assertEqual((r["show"], r["frame"], r["error"]), ("recipe", "blocked", None))
        cur = await (await self.client.get("/api/current")).json()
        self.assertEqual(cur["recipe"]["name"], "Best Chili")
        self.assertNotIn("history", cur)

        r = await (await self.push("https://b.example/page")).json()  # no recipe -> site, blocked
        self.assertEqual((r["show"], r["frame"]), ("site", "blocked"))
        self.assertEqual(r["error"], "no recipe data found on the page")

        r = await (await self.push("https://c.example/open", mode="Full website")).json()
        self.assertEqual((r["show"], r["frame"], r["error"]), ("site", "ok", None))

        r = await (await self.push("https://d.example/cf")).json()  # fetch fails -> unknown
        self.assertEqual((r["show"], r["frame"]), ("site", "unknown"))
        cur = await (await self.client.get("/api/current")).json()
        self.assertEqual(cur["page"]["site"], "d.example")

        hist = await (await self.client.get("/api/history")).json()
        self.assertEqual([h["id"] for h in hist], [4, 3, 2])  # HISTORY_MAX=3, newest first
        self.assertEqual(hist[1]["name"], "A & B")

        e = await (await self.client.get("/api/entry/2")).json()
        self.assertEqual(e["url"], "https://b.example/page")
        self.assertEqual((await self.client.get("/api/entry/1")).status, 404)  # aged out

        q = await self.client.get("/api/qr/3.svg")
        self.assertEqual(q.status, 200)
        svg = await q.text()
        self.assertTrue(svg.lstrip().startswith("<svg"))
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', svg)  # needed when used as <img src>

        saved = json.loads(kd.STATE_FILE.read_text())
        self.assertEqual(saved["id"], 4)
        self.assertEqual(len(saved["history"]), 3)

    async def test_same_url_moves_to_top(self):
        self.pages = {"https://a.example/chili": (RECIPE_HTML, {}),
                      "https://c.example/open": (PLAIN_HTML, {})}
        await self.push("https://a.example/chili")
        await self.push("https://c.example/open")
        await self.push("https://a.example/chili")
        hist = await (await self.client.get("/api/history")).json()
        self.assertEqual([(h["id"], h["url"]) for h in hist],
                         [(3, "https://a.example/chili"), (2, "https://c.example/open")])

    async def test_headers(self):
        r = await self.client.get("/healthz")
        self.assertEqual((await r.json())["version"], kd.VERSION)
        self.assertEqual(r.headers["Content-Security-Policy"],
                         "frame-ancestors 'self' https://ha.example.com")
        self.assertNotIn("X-Frame-Options", r.headers)


class V1StateMigration(unittest.TestCase):
    def test_seeds_history(self):
        with tempfile.TemporaryDirectory() as d:
            kd.STATE_FILE = Path(d) / "state.json"
            kd.STATE_FILE.write_text(json.dumps({"id": 12, "url": "https://x.example/r", "mode": "recipe",
                                                 "show": "recipe", "recipe": {"name": "R"},
                                                 "error": None, "updated": "2026-11-17T00:00:00"}))
            kd.state.update({"history": []})
            kd.state.pop("history")
            kd.load_state()
            self.assertEqual(kd.state["history"][0]["id"], 12)
            self.assertEqual(kd.state["history"][0]["recipe"]["name"], "R")


if __name__ == "__main__":
    unittest.main()
