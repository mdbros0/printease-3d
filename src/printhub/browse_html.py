"""Turn a model page's HTML description into plain data the phone can draw without ever running the site's HTML.

Only a small set of tags is understood (paragraphs, headings, lists, quotes, code, tables, images, bold/italic/links);
everything else contributes just its text. Images are kept only when they come from the site's own media host.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urlparse

MAX_BLOCKS = 300
MAX_CHARS = 40_000
_WS = re.compile(r"\s+")
_HEADINGS = {"h1": 1, "h2": 1, "h3": 2, "h4": 3, "h5": 3, "h6": 3}


def _safe_link(href: str | None) -> str | None:
    u = urlparse((href or "").strip())
    return href.strip() if u.scheme in ("http", "https") and u.hostname else None


class _Conv(HTMLParser):
    def __init__(self, image_ok) -> None:
        super().__init__(convert_charrefs=True)
        self.image_ok = image_ok
        self.blocks: list[dict] = []
        self.chars = 0
        self.cur: list[dict] | None = None   # inline runs of the block being read
        self.kind = ""                       # p | h | quote | pre | li | cell
        self.level = 1
        self.fmt = {"b": 0, "i": 0, "code": 0}
        self.href: str | None = None
        self.lists: list[str] = []           # open ul/ol, innermost last
        self.items: list[dict] = []          # items of the outermost open list
        self.table: list[list[str]] | None = None
        self.row: list[str] | None = None
        self.skip = 0                        # inside <script> / <style>: their text is dropped

    # -- helpers
    def _emit(self, block: dict) -> None:
        if len(self.blocks) < MAX_BLOCKS and self.chars < MAX_CHARS:
            self.blocks.append(block)

    @staticmethod
    def _trim(runs: list[dict]) -> list[dict]:
        out = [dict(r) for r in runs if r["text"]]
        if out:
            out[0]["text"] = out[0]["text"].lstrip()
            out[-1]["text"] = out[-1]["text"].rstrip()
        return [r for r in out if r["text"]]

    def _start(self, kind: str, level: int = 1) -> None:
        self._flush()
        self.kind, self.level, self.cur = kind, level, []

    def _flush(self) -> None:
        runs, kind = self._trim(self.cur or []), self.kind
        self.cur, self.kind = None, ""
        if not runs:
            return
        self.chars += sum(len(r["text"]) for r in runs)
        if kind == "li":
            self.items.append({"depth": max(0, len(self.lists) - 1), "text": runs})
        elif kind == "cell":
            if self.row is not None:
                self.row.append("".join(r["text"] for r in runs))
        elif kind == "h":
            self._emit({"type": "h", "level": self.level, "text": runs})
        elif kind in ("quote", "pre"):
            self._emit({"type": kind, "text": runs})
        else:
            self._emit({"type": "p", "text": runs})

    # -- parser callbacks
    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        if tag in ("script", "style"):
            self.skip += 1
        elif self.skip:
            return
        elif tag == "p":
            if self.kind not in ("li", "cell", "quote"):
                self._start("p")
        elif tag in _HEADINGS:
            self._start("h", _HEADINGS[tag])
        elif tag == "blockquote":
            self._start("quote")
        elif tag == "pre":
            self._start("pre")
        elif tag in ("ul", "ol"):
            self._flush()
            self.lists.append(tag)
        elif tag == "li":
            self._flush()
            self.kind, self.cur = "li", []
        elif tag == "table":
            self._flush()
            self.table = []
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self._flush()
            self.kind, self.cur = "cell", []
        elif tag in ("strong", "b"):
            self.fmt["b"] += 1
        elif tag in ("em", "i"):
            self.fmt["i"] += 1
        elif tag == "code":
            self.fmt["code"] += 1
        elif tag == "a":
            self.href = _safe_link(a.get("href"))
        elif tag == "br":
            self._text("\n")
        elif tag == "img":
            src = self.image_ok(a.get("src") or "")
            if src and self.kind not in ("li", "cell"):
                kind, lvl = self.kind, self.level
                self._flush()
                self._emit({"type": "img", "src": src, "alt": (a.get("alt") or "")[:200]})
                if kind:
                    self.kind, self.cur, self.level = kind, [], lvl

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("p", "blockquote", "pre") or tag in _HEADINGS:
            if self.kind not in ("li", "cell") or tag != "p":
                self._flush()
        elif tag == "li":
            self._flush()
        elif tag in ("ul", "ol"):
            self._flush()
            if self.lists:
                self.lists.pop()
            if not self.lists and self.items:
                self._emit({"type": "list", "ordered": tag == "ol", "items": self.items})
                self.items = []
        elif tag in ("td", "th"):
            self._flush()
        elif tag == "tr":
            if self.table is not None and self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == "table":
            if self.table:
                self._emit({"type": "table", "rows": self.table[:40]})
            self.table = None
        elif tag in ("strong", "b"):
            self.fmt["b"] = max(0, self.fmt["b"] - 1)
        elif tag in ("em", "i"):
            self.fmt["i"] = max(0, self.fmt["i"] - 1)
        elif tag == "code":
            self.fmt["code"] = max(0, self.fmt["code"] - 1)
        elif tag == "a":
            self.href = None

    def _text(self, data: str) -> None:
        if self.cur is None:
            self.cur, self.kind = [], "p"
        if self.kind != "pre" and data != "\n":
            data = _WS.sub(" ", data)
        run = {"text": data}
        run.update({k: 1 for k, v in self.fmt.items() if v})
        if self.href:
            run["href"] = self.href
        self.cur.append(run)

    def handle_data(self, data: str) -> None:
        if data and not self.skip:
            self._text(data)

    def close(self) -> None:
        super().close()
        self._flush()


def html_to_blocks(html: str, image_ok=lambda src: None) -> list[dict]:
    """`image_ok(src)` returns the image URL to use, or None to drop it."""
    conv = _Conv(image_ok)
    try:
        conv.feed(html or "")
        conv.close()
    except Exception:  # noqa: BLE001 - a odd description must never break the page
        pass
    return conv.blocks
