"""The built web app (src/printhub/static, from `npm run build`) must stay small: it loads over wifi
on a phone. Limits sit ~15% above the size when written; raise them on purpose, not by accident."""

from pathlib import Path

import pytest

ASSETS = Path(__file__).parent.parent.parent / "src" / "printhub" / "static" / "assets"
LIMIT_ENTRY_JS = 340_000     # index-*.js, what the first page needs (291 KB since the Library, Me and Setup screens load on their own, Dec 30; 545 KB before)
LIMIT_CSS = 65_000           # (was 52 KB)
LIMIT_TOTAL_JS = 1_150_000   # every .js chunk incl. three.js (was ~950 KB)


def _sizes(pattern):
    return {p.name: p.stat().st_size for p in ASSETS.glob(pattern)}


@pytest.fixture(scope="module")
def built():
    if not ASSETS.is_dir():
        pytest.skip("web app not built (run `npm run build` in web/)")


def test_entry_bundle_under_limit(built):
    sizes = _sizes("index-*.js")
    assert sizes and max(sizes.values()) <= LIMIT_ENTRY_JS, sizes


def test_css_under_limit(built):
    assert sum(_sizes("*.css").values()) <= LIMIT_CSS


def test_all_js_under_limit(built):
    assert sum(_sizes("*.js").values()) <= LIMIT_TOTAL_JS
