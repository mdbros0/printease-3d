"""The designer's own description from a 3MF (MakerWorld / Bambu / Printables files carry it as metadata), as
plain text, plus short hints picked out of it in several languages: glue or press-fit, no supports, no AMS."""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .threemf import root_model_path

MAX_TEXT = 6000

_NEG = r"(?:no|not|without|senza|non|sin|sans|ohne|kein\w*)"
_GLUE = r"(?:glue\w*|super\s*glue|cyanoacrylate|incoll\w*|colla|pegamento|peg(?:ar|an|ue)\w*|coller|colle|kleb\w*|leim\w*|接着|胶)"
_RULES: list[tuple[str, str, re.Pattern]] = [
    ("glue", "Glue the parts together", re.compile(_GLUE, re.I)),
    ("press_fit", "Parts press together, no glue",
     re.compile(rf"press[\s-]?fit|snap[\s-]?fit|friction[\s-]?fit|incastr\w*|encaj\w*|clipsabl\w*|steckverbind\w*|{_NEG}\s+(?:\w+\s+)?{_GLUE}", re.I)),
    ("assembly", "Needs assembly", re.compile(r"assembl\w*|montar|monter|montaggio|zusammen(?:bau|setzen|stecken)", re.I)),
    ("no_supports", "Designed to print without supports",
     re.compile(rf"{_NEG}[\s-]+(?:\w+\s+)?(?:supports?|supporti|soportes?|stütz\w*)\b|supports?\s+(?:are\s+)?not\s+(?:needed|required)|support[\s-]?free", re.I)),
    ("no_ams", "No multicolour unit needed (no AMS)",
     re.compile(rf"{_NEG}[\s-]+(?:\w+\s+)?ams\b|ams\s+(?:is\s+)?not\s+(?:needed|required)|non\s+serve\s+l['’]?\s*ams", re.I)),
]


def hints(text: str) -> list[dict]:
    found = {hid: (label, pat.search(text)) for hid, label, pat in _RULES}
    if found["press_fit"][1] and re.search(rf"{_NEG}\s+(?:\w+\s+)?{_GLUE}", text, re.I):
        found["glue"] = (found["glue"][0], None)        # "no glue needed" is a press-fit, not glue
    if found["glue"][1] or found["press_fit"][1]:
        found["assembly"] = (found["assembly"][0], None)  # implied
    return [{"id": hid, "label": label} for hid, (label, m) in found.items() if m]


def _plain(desc: str) -> str:
    if "&lt;" in desc:                                   # escaped twice (MakerWorld)
        desc = html.unescape(desc)
    s = re.sub(r"(?i)<br\s*/?>|</p\s*>|</li\s*>|</h\d\s*>|</div\s*>", "\n", desc)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    paras = [re.sub(r"[ \t]+", " ", p).strip() for p in s.split("\n")]
    return "\n\n".join(p for p in paras if p)[:MAX_TEXT]


def read_notes(path: Path) -> dict | None:
    """{title, designer, text, hints} from a 3MF's metadata, or None for a file that is not a readable 3MF."""
    if path.suffix.lower() != ".3mf" or not path.is_file():
        return None
    md: dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as z, z.open(root_model_path(z)) as f:
            for event, el in ET.iterparse(f, events=("start", "end")):
                tag = el.tag.rsplit("}", 1)[-1]
                if event == "start" and tag == "resources":
                    break                                   # metadata comes first; skip the meshes
                if event == "end" and tag == "metadata" and el.get("name"):
                    md[el.get("name")] = el.text or ""
    except Exception:
        return None
    text, title = _plain(md.get("Description", "")), md.get("Title", "").strip()
    return {"title": title, "designer": md.get("Designer", "").strip(), "text": text, "hints": hints(f"{title}\n{text}")}
