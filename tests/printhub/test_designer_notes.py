import html
import zipfile

from printhub.library.designer_notes import hints, read_notes


def _3mf(path, desc=None, title="Spiderman cute keychain", designer="DC93"):
    md = ""
    if desc is not None:   # Bambu stores the description as escaped HTML inside the XML
        md += f'<metadata name="Description">{html.escape(desc)}</metadata>'
    md += f'<metadata name="Title">{title}</metadata><metadata name="Designer">{designer}</metadata>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", '<?xml version="1.0"?><model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                   f'{md}<resources></resources><build/></model>')
    return path


def test_reads_the_description_as_plain_paragraphs(tmp_path):
    p = _3mf(tmp_path / "a.3mf", "<p>Un grande potere&hellip;</p><p>&nbsp;</p><p>Da assemblare e incollare, non serve l&#39;AMS.</p>")
    n = read_notes(p)
    assert n["title"] == "Spiderman cute keychain" and n["designer"] == "DC93"
    assert n["text"] == "Un grande potere…\n\nDa assemblare e incollare, non serve l'AMS."
    assert [h["id"] for h in n["hints"]] == ["glue", "no_ams"]   # "assemble" is implied by glue


def test_no_description_or_not_a_3mf(tmp_path):
    assert read_notes(_3mf(tmp_path / "b.3mf"))["text"] == ""
    stl = tmp_path / "c.stl"
    stl.write_bytes(b"solid x")
    assert read_notes(stl) is None
    assert read_notes(tmp_path / "missing.3mf") is None


def test_hints_in_several_languages():
    ids = lambda t: [h["id"] for h in hints(t)]
    assert ids("Glue the eyes in with superglue") == ["glue"]
    assert ids("Las piezas se pegan con pegamento") == ["glue"]
    assert ids("Press-fit, no glue needed") == ["press_fit"]
    assert ids("Snap fit parts, senza colla") == ["press_fit"]
    assert ids("Print without supports") == ["no_supports"]
    assert ids("Stampa senza supporti") == ["no_supports"]
    assert ids("No AMS needed") == ["no_ams"]
    assert ids("A nice dragon") == []


def test_double_escaped_description_and_hints_from_the_title(tmp_path):
    # MakerWorld files escape the HTML twice; "NO AMS" sits in the title
    p = _3mf(tmp_path / "d.3mf", html.escape("<p>Da incollare</p><p>&nbsp;</p><p>Fine</p>"), title="Keychain - NO AMS")
    n = read_notes(p)
    assert n["text"] == "Da incollare\n\nFine"
    assert [h["id"] for h in n["hints"]] == ["glue", "no_ams"]
