"""Regel 2b: "Wasser" in einem Artikel auf ksta.de.

RSS-Feed nach neuen Artikeln ueberwachen -> neue Artikel aufrufen und im
Volltext nach dem Wort "Wasser" suchen (case-insensitive, ganze Wortgrenze).
"""
import html as html_mod
import re
import xml.etree.ElementTree as ET

from .base import Collector, http_text

_WORD = re.compile(r"\bwasser\b", re.IGNORECASE)
_TAGS = re.compile(r"(?s)<[^>]+>")
_SCRIPT = re.compile(r"(?is)<(script|style).*?</\1>")


def _strip_html(page: str) -> str:
    page = _SCRIPT.sub(" ", page)
    return html_mod.unescape(_TAGS.sub(" ", page))


def _parse_rss(xml_text: str):
    """Liefert Liste (link, title) fuer RSS 2.0 oder Atom."""
    root = ET.fromstring(xml_text)
    items = []
    if root.tag.endswith("rss"):
        for item in root.iter("item"):
            link = (item.findtext("link") or "").strip()
            title = (item.findtext("title") or "").strip()
            if link:
                items.append((link, title))
    elif root.tag.endswith("{http://www.w3.org/2005/Atom}feed"):
        for entry in root:
            if entry.tag.endswith("entry"):
                link = title = ""
                for child in entry:
                    if child.tag.endswith("link"):
                        link = child.get("href", "")
                    elif child.tag.endswith("title"):
                        title = child.text or ""
                if link:
                    items.append((link, title.strip()))
    return items


class KstaCollector(Collector):
    name = "ksta"

    def __init__(self, cfg, demo=False):
        super().__init__(cfg, demo)
        self._seen = set()
        self.last_hit = None

    def _check_article(self, url):
        page = http_text(url, timeout=15)
        if _WORD.search(_strip_html(page)):
            return True
        return False

    def _fetch(self):
        items = _parse_rss(http_text(self.cfg["ksta_rss"]))
        new_items = [(l, t) for l, t in items if l not in self._seen]
        for link, _ in new_items:
            self._seen.add(link)
        self._seen = set(list(self._seen)[-500:])

        hits = []
        for link, title in new_items:
            try:
                if self._check_article(link):
                    hits.append({"title": title or link, "url": link})
            except Exception:
                continue  # Artikel nicht erreichbar -> ignorieren
        self.last_hit = hits[0] if hits else None
        return {"hit": bool(hits), "articles_checked": len(new_items),
                "hit_article": self.last_hit}

    def _demo(self):
        import random
        if random.random() < 0.08:
            self.last_hit = {"title": "Demo-Artikel über den Rhein-Wasserstand",
                             "url": "https://www.ksta.de/demo"}
            return {"hit": True, "articles_checked": 3, "hit_article": self.last_hit}
        return {"hit": False, "articles_checked": 3, "hit_article": None}
