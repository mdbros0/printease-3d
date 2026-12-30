"""Split into parts: a model whose pieces are one mesh becomes a new model with one part per loose piece."""
import re
import struct
import zipfile

import numpy as np
import pytest
from test_api_library import env  # noqa: F401
from painted import BLOCK, ENFORCE, tee_3mf
from threemf_build import Obj, Part, build_3mf

import printhub.library.split as split_mod
from printhub.library.parts import marked_pieces, plate_parts
from printhub.library.split import SplitError, split_plate
from printhub.library.threemf import read_3mf, read_stl

F = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])


def box(x, y, z, w, d, h, inside_out=False):
    v = np.array([(0, 0, 0), (w, 0, 0), (w, d, 0), (0, d, 0), (0, 0, h), (w, 0, h), (w, d, h), (0, d, h)], float) + (x, y, z)
    return v[F[:, ::-1] if inside_out else F]


def stl(path, *boxes):
    t = np.concatenate(boxes)
    path.write_bytes(b"\0" * 80 + struct.pack("<I", len(t)) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *tri.ravel(), 0) for tri in t))
    return path


def sizes(path):
    parts, _ = plate_parts(path, read_3mf(path), 1)
    return [(p.name, [round(p.bbox[k + 3] - p.bbox[k], 2) for k in range(3)]) for p in parts], parts


def no_arrange(*a, **k):
    raise AssertionError("pieces already on the bed must keep their places")


def test_loose_pieces_become_parts_in_place_largest_first(tmp_path, monkeypatch):
    monkeypatch.setattr(split_mod.orca, "arrange_3mf", no_arrange)
    src = stl(tmp_path / "kit.stl", box(0, 0, 0, 5, 5, 5), box(20, 0, 0, 30, 10, 8))
    r = split_plate(src, read_stl(src), 1, "Kit", "p", tmp_path / "w")
    got, parts = sizes(r.path)
    assert got == [("Kit 1", [30, 10, 8]), ("Kit 2", [5, 5, 5])] and r.pieces == 2 and r.arranged
    # where they stood before: the whole 50 mm wide model centred on the bed
    assert parts[0].bbox[0] == pytest.approx(123, abs=0.01) and parts[1].bbox[0] == pytest.approx(103, abs=0.01)
    assert all(p.bbox[2] == pytest.approx(0, abs=0.01) for p in parts)


def test_a_cavity_stays_with_its_piece(tmp_path):
    src = stl(tmp_path / "a.stl", box(0, 0, 0, 20, 20, 20), box(5, 5, 5, 5, 5, 5, inside_out=True), box(40, 0, 0, 5, 5, 5))
    r = split_plate(src, read_stl(src), 1, "A", "p", tmp_path / "w")
    _, parts = sizes(r.path)
    assert [p.tris for p in parts] == [24, 12]


def test_one_solid_piece_is_refused(tmp_path):
    src = stl(tmp_path / "a.stl", box(0, 0, 0, 20, 20, 20))
    with pytest.raises(SplitError, match="one solid piece"):
        split_plate(src, read_stl(src), 1, "A", "p", tmp_path / "w")


def test_raised_pieces_go_down_to_the_bed_and_are_arranged(tmp_path, monkeypatch):
    seen = {}

    def fake(model, vendor, machine, process, outdir, **k):
        seen["process"] = process
        _, parts = sizes(model)
        assert all(p.bbox[2] == pytest.approx(0, abs=0.01) for p in parts)
        return model
    monkeypatch.setattr(split_mod.orca, "arrange_3mf", fake)
    src = stl(tmp_path / "a.stl", box(0, 0, 0, 20, 20, 5), box(5, 5, 10, 5, 5, 5))
    r = split_plate(src, read_stl(src), 1, "A", "0.20", tmp_path / "w")
    assert r.arranged and seen == {"process": "0.20"}


def test_pieces_that_do_not_fit_one_plate_are_still_split(tmp_path, monkeypatch):
    def fail(*a, **k):
        raise split_mod.orca.OrcaError("no room")
    monkeypatch.setattr(split_mod.orca, "arrange_3mf", fail)
    src = stl(tmp_path / "a.stl", box(0, 0, 0, 20, 20, 5), box(5, 5, 10, 5, 5, 5))
    r = split_plate(src, read_stl(src), 1, "A", "p", tmp_path / "w")
    assert r.pieces == 2 and not r.arranged


def test_parts_already_separate_are_refused(tmp_path):
    src = build_3mf(tmp_path / "a.3mf", [Obj(1, "Red", 1, [Part(1)]), Obj(2, "Blue", 2, [Part(2)])],
                    plates=[[1, 2]], filaments=["#FF0000", "#0000FF"])
    with pytest.raises(SplitError, match="already separate"):
        split_plate(src, read_3mf(src), 1, "A", "p", tmp_path / "w")


def test_each_part_keeps_its_filament(tmp_path):
    made = build_3mf(tmp_path / "made.3mf", [Obj(1, "Red", 1, [Part(1), Part(3)]), Obj(2, "Blue", 2, [Part(2)])],
                     plates=[[1, 2]], filaments=["#FF0000", "#0000FF"])
    src = tmp_path / "a.3mf"
    with zipfile.ZipFile(made) as zi, zipfile.ZipFile(src, "w") as zo:   # Red's second body stands 40 mm to the side
        for n in zi.namelist():
            d = zi.read(n)
            if n.endswith("object_1.model"):
                head, tail = d.split(b'<object id="3"')
                d = head + b'<object id="3"' + tail.replace(b'x="10"', b'x="50"').replace(b'x="0"', b'x="40"')
            zo.writestr(n, d)
    r = split_plate(src, read_3mf(src), 1, "A", "p", tmp_path / "w")
    info = read_3mf(r.path)
    parts, _ = plate_parts(r.path, info, 1)
    assert {p.name: info.filaments[p.colours[0] - 1].colour for p in parts} == {"Red 1": "#FF0000", "Red 2": "#FF0000", "Blue": "#0000FF"}


def test_painted_and_cut_models_are_refused(tmp_path):
    src = build_3mf(tmp_path / "a.3mf", [Obj(1, "Fig", 1, [Part(1), Part(2, extruder=2)])], plates=[[1]], filaments=["#FF0000", "#0000FF"])
    with pytest.raises(SplitError, match="several colours"):
        split_plate(src, read_3mf(src), 1, "A", "p", tmp_path / "w")
    src = build_3mf(tmp_path / "b.3mf", [Obj(1, "Cut", 1, [Part(1), Part(2, subtype="negative_part")])], plates=[[1]], filaments=["#FF0000"])
    with pytest.raises(SplitError, match="cut-outs or modifiers"):
        split_plate(src, read_3mf(src), 1, "A", "p", tmp_path / "w")


def painted_faces(path):
    """{(corner 1, corner 2, corner 3 on the plate, code)}: a paint code counts from the first corner, so their order matters."""
    out = set()
    for p in marked_pieces(path, read_3mf(path), 1, (0, 0, 0)):
        v = np.array([[float(x) for x in m] for m in re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', p.mesh.decode())])
        m = np.array(p.transform)
        v = v @ m[:9].reshape(3, 3) + m[9:]
        for a, b, c, code in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)" paint_supports="([^"]+)"', p.mesh.decode()):
            out.add((*(tuple(np.round(v[int(i)], 2) + 0.0) for i in (a, b, c)), code))
    return out


@pytest.mark.parametrize("transform", ["1 0 0 0 1 0 0 0 1", "0 1 0 -1 0 0 0 0 1", "-1 0 0 0 1 0 0 0 1"], ids=["plain", "turned", "mirrored"])
def test_painted_supports_stay_on_the_same_faces(tmp_path, monkeypatch, transform):
    monkeypatch.setattr(split_mod.orca, "arrange_3mf", no_arrange)
    src = tee_3mf(tmp_path / "t.3mf", paint="48803", pair=30, transform=transform)   # a face only partly painted
    r = split_plate(src, read_3mf(src), 1, "Tee", "p", tmp_path / "w")
    assert r.pieces == 2 and read_3mf(r.path).plates[0].support_marks is True
    want = painted_faces(src)
    assert len(want) == 4 and painted_faces(r.path) == want
    before, after = plate_parts(src, read_3mf(src), 1)[0], plate_parts(r.path, read_3mf(r.path), 1)[0]
    lo = np.min([p.bbox[:2] for p in after], axis=0)
    assert lo == pytest.approx(before[0].bbox[:2], abs=0.01)


def test_unpainted_models_split_without_marks(tmp_path):
    src = tee_3mf(tmp_path / "t.3mf", paint=None, pair=30)
    r = split_plate(src, read_3mf(src), 1, "Tee", "p", tmp_path / "w")
    assert r.pieces == 2 and read_3mf(r.path).plates[0].support_marks is False


def test_paint_on_a_part_mirrored_against_the_rest_is_refused_unless_whole(tmp_path):
    def two(path, code):
        tee_3mf(path, paint=code, pair=30)
        with zipfile.ZipFile(path) as z:
            files = {n: z.read(n) for n in z.namelist()}
        files["3D/3dmodel.model"] = files["3D/3dmodel.model"].replace(
            b'<component objectid="2"/>', b'<component objectid="2"/><component objectid="2" transform="-1 0 0 0 1 0 0 0 1 50 0 0"/>')
        with zipfile.ZipFile(path, "w") as z:
            for n, b in files.items():
                z.writestr(n, b)
        return path
    bad = two(tmp_path / "bad.3mf", "48803")
    with pytest.raises(SplitError, match="painted supports"):
        split_plate(bad, read_3mf(bad), 1, "T", "p", tmp_path / "w")
    ok = two(tmp_path / "ok.3mf", ENFORCE)
    r = split_plate(ok, read_3mf(ok), 1, "T", "p", tmp_path / "w2")
    assert r.pieces == 4 and {frozenset(f[:3]) for f in painted_faces(r.path)} == {frozenset(f[:3]) for f in painted_faces(ok)}


def test_far_too_many_pieces_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(split_mod, "MAX_PIECES", 2)
    src = stl(tmp_path / "a.stl", *[box(10 * i, 0, 0, 5, 5, 5) for i in range(3)])
    with pytest.raises(SplitError, match="3 loose pieces"):
        split_plate(src, read_stl(src), 1, "A", "p", tmp_path / "w")


def test_api_adds_a_new_model_and_leaves_the_original(env):  # noqa: F811
    _app, c, tmp = env
    src = stl(tmp / "kit.stl", box(0, 0, 0, 5, 5, 5), box(20, 0, 0, 30, 10, 8))
    mid = c.post("/api/library/upload", files={"file": ("kit.stl", src.read_bytes())}).json()["model"]["id"]
    r = c.post(f"/api/library/models/{mid}/plates/1/split", json={"process": "0.20 Balanced – PrintEase"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["model"]["name"] == "kit – parts" and b["model"]["id"] != mid and b["pieces"] == 2 and b["arranged"] is True
    assert "kit" in b["model"]["notes"]
    assert c.get(f"/api/library/models/{mid}").status_code == 200
    one = stl(tmp / "one.stl", box(0, 0, 0, 5, 5, 5))
    mid = c.post("/api/library/upload", files={"file": ("one.stl", one.read_bytes())}).json()["model"]["id"]
    r = c.post(f"/api/library/models/{mid}/plates/1/split", json={"process": "x"})
    assert r.status_code == 422 and "one solid piece" in r.json()["detail"]
    assert c.post("/api/library/models/nope/plates/1/split", json={"process": "x"}).status_code == 404
    assert c.post(f"/api/library/models/{mid}/plates/9/split", json={"process": "x"}).status_code == 404
