"""Small helpers about a fetched web page: title/image for the "can't show this site" card, and
whether the site lets other pages embed it in an iframe."""
import html as htmlmod
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse


class _HeadParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.title = ""
        self._in_title = False
        self._done = False

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        a = dict(attrs)
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").strip().lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "title":
            self._in_title = True
        elif tag == "body":
            self._done = True  # everything we want lives in <head>

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and len(self.title) < 300:
            self.title += data


def site_name(url):
    host = urlparse(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


def page_info(html, base_url):
    """Title, image and site name for a page. Never raises."""
    p = _HeadParser()
    try:
        p.feed(html[:512 * 1024])
        p.close()
    except Exception:
        pass
    m = p.meta
    title = m.get("og:title") or m.get("twitter:title") or p.title
    title = re.sub(r"\s+", " ", htmlmod.unescape(title or "")).strip()[:200]
    image = m.get("og:image") or m.get("og:image:url") or m.get("twitter:image") or ""
    image = urljoin(base_url, image) if image else None
    if image and urlparse(image).scheme not in ("http", "https"):
        image = None
    return {"title": title or None, "image": image,
            "site": (m.get("og:site_name") or "").strip()[:80] or site_name(base_url)}


def frame_policy(headers):
    """'blocked' when the site forbids being shown inside another site's page, else 'ok'.

    X-Frame-Options (DENY / SAMEORIGIN / ALLOW-FROM) always blocks us, because we are a different
    origin. A CSP frame-ancestors directive blocks us unless it allows any origin ('*')."""
    xfo = (headers.get("X-Frame-Options") or "").strip().lower()
    if xfo and xfo != "allowall":
        return "blocked"
    for csp in headers.getall("Content-Security-Policy", []) if hasattr(headers, "getall") else \
            [headers.get("Content-Security-Policy") or ""]:
        for directive in csp.split(";"):
            parts = directive.strip().split()
            if parts and parts[0].lower() == "frame-ancestors":
                sources = [s.lower() for s in parts[1:]]
                if "*" not in sources and "https:" not in sources:
                    return "blocked"
    return "ok"
