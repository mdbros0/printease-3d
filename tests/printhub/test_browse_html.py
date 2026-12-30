from printhub.browse_html import MAX_BLOCKS, html_to_blocks

ok = lambda src: src if src.startswith("https://media.printables.com/") else None  # noqa: E731


def test_text_formatting_links_and_line_breaks():
    b = html_to_blocks('<p>An <strong>odd</strong> <a href="https://x.com/a">link</a><br>next <a href="javascript:x()">bad</a></p>')
    runs = b[0]["text"]
    assert {"text": "odd", "b": 1} in runs and {"text": "link", "href": "https://x.com/a"} in runs
    assert not any(r.get("href", "").startswith("javascript") for r in runs)
    assert {"text": "\n"} in runs


def test_headings_lists_quotes_tables_and_images():
    b = html_to_blocks('<h5>Tips</h5><ul><li>one<ul><li>nested</li></ul></li><li>two</li></ul><blockquote><p>q</p></blockquote>'
                       '<table><tr><td>a</td><td>b</td></tr></table><figure><img src="https://media.printables.com/x.png" alt="a"></figure>', ok)
    assert [x["type"] for x in b] == ["h", "list", "quote", "table", "img"]
    assert [(i["depth"], i["text"][0]["text"]) for i in b[1]["items"]] == [(0, "one"), (1, "nested"), (0, "two")]
    assert b[3]["rows"] == [["a", "b"]] and b[4]["src"] == "https://media.printables.com/x.png"


def test_scripts_foreign_images_and_junk_are_dropped_and_size_is_capped():
    b = html_to_blocks('<script>evil()</script><p>ok<img src="https://evil.example/a.png"></p><unknown>stray</unknown>', ok)
    assert [r["text"] for x in b for r in x["text"]] == ["ok", "stray"]
    assert len(html_to_blocks("<p>x</p>" * 1000)) <= MAX_BLOCKS
    assert html_to_blocks("") == [] and html_to_blocks("<p><b></p></i>") is not None


def test_picture_sizing_helpers():
    from printhub.browse import _mw_sized, _pr_sized
    big = "https://media.printables.com/media/prints/9/images/1_abc/cover.jpg"
    assert _pr_sized(big, "640x480") == "https://media.printables.com/media/prints/9/images/1_abc/thumbs/cover/640x480/jpg/cover.jpg"
    assert _pr_sized("https://media.printables.com/media/prints/9/images/1_abc/3.PNG", "1280x960") == "https://media.printables.com/media/prints/9/images/1_abc/thumbs/cover/1280x960/png/3.png"
    assert _pr_sized("https://media.printables.com/media/prints/x.png", "640x480") == "https://media.printables.com/media/prints/x.png"
    assert _pr_sized("https://evil.example/images/a/b.jpg", "640x480") == "https://evil.example/images/a/b.jpg"
    assert _mw_sized("https://makerworld.bblmw.com/a.gif", 640) == "https://makerworld.bblmw.com/a.gif?x-oss-process=image/resize,w_640"
    assert _mw_sized(None, 640) is None
