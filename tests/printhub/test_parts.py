import gzip
import json
import struct
from pathlib import Path

import numpy as np
import pytest

from printhub.library import parts as P
from printhub.library.threemf import ThreeMFError, read_3mf, read_stl
from threemf_build import Obj, Part, build_3mf

MODELS = Path(__file__).resolve().parents[2] / "models" / "spike3mf"
PASTA = MODELS / "Pasta+Playset_Pasta+Box,+Noodles,+Bowl+&+Funny+Fork.3mf"


def read_parts_file(path):
    d = gzip.decompress(Path(path).read_bytes())
    n = struct.unpack_from("<I", d)[0]
    head = json.loads(d[4:4 + n])
    off = 4 + n + (-(4 + n)) % 4
    total = sum(p["count"] for p in {p["offset"]: p for p in head["parts"]}.values())
    pos = np.frombuffer(d, dtype="<f4", count=9 * total, offset=off)
    col = np.frombuffer(d, dtype=np.uint8, count=total, offset=off + 36 * total)
    assert len(d) == off + 36 * total + total
    return head, pos, col


def write_stl(path, tris):
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
        for t in tris:
            f.write(struct.pack("<12fH", 0, 0, 0, *np.asarray(t, dtype=np.float32).ravel(), 0))
    return path


def test_stl_single_part(tmp_path):
    src = write_stl(tmp_path / "cube.stl", [((10, 10, 5), (20, 10, 5), (10, 20, 5)),
                                            ((10, 10, 5), (10, 10, 15), (20, 10, 5))])
    info = read_stl(src)
    ps, origin = P.plate_parts(src, info, 1)
    assert origin == (0.0, 0.0)
    assert len(ps) == 1 and ps[0].id == "1#0" and ps[0].tris == 2
    assert ps[0].transform == P._to4(P.IDENT12)
    x0, y0, z0, x1, y1, z1 = ps[0].bbox
    assert z0 == 0 and (x0 + x1) / 2 == pytest.approx(128) and (y0 + y1) / 2 == pytest.approx(128)
    with pytest.raises(ThreeMFError):
        P.plate_parts(src, info, 2)


def test_multi_instance_ids(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "box", 1, [Part(1)])], plates=[[1]], filaments=["#FF0000"])
    text = src.read_bytes()
    import zipfile
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    root = files["3D/3dmodel.model"].decode()
    root = root.replace('<item objectid="1"/>', '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 50 50 0"/>'
                        '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 50 0"/>')
    files["3D/3dmodel.model"] = root.encode()
    ms = files["Metadata/model_settings.config"].decode()
    ms = ms.replace('<metadata key="instance_id" value="0"/></model_instance>',
                    '<metadata key="instance_id" value="0"/></model_instance><model_instance>'
                    '<metadata key="object_id" value="1"/><metadata key="instance_id" value="1"/></model_instance>')
    files["Metadata/model_settings.config"] = ms.encode()
    with zipfile.ZipFile(src, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    info = read_3mf(src)
    ps, _ = P.plate_parts(src, info, 1)
    assert [p.id for p in ps] == ["1#0", "1#1"]
    assert ps[0].transform[12:15] == [50.0, 50.0, 0.0] and ps[1].transform[12] == 100.0
    head, pos, _ = read_parts_file(_write(src, info, tmp_path / "o.bin.gz"))
    assert [p["offset"] for p in head["parts"]] == [0, 0]   # instances share one mesh


def _write(src, info, dest, plate=1, **kw):
    P.write_parts_file(src, info, plate, dest, **kw)
    return dest


def test_modifier_volumes_excluded(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "o", 1, [Part(1), Part(2, subtype="modifier_part")])],
                    plates=[[1]], filaments=["#FF0000"])
    info = read_3mf(src)
    ps, _ = P.plate_parts(src, info, 1)
    assert len(ps) == 1 and ps[0].tris == 4


def test_bambu_parts_per_plate_and_budget():
    if not PASTA.is_file():
        pytest.skip("spike model not present")
    info = read_3mf(PASTA)
    ps, origin = P.plate_parts(PASTA, info, 3)
    assert origin == pytest.approx((2 * 180 * 1.2, 0.0))
    assert [p.name for p in ps] == info.plate(3).objects or len(ps) == len(info.plate(3).objects)
    assert ps
    for p in ps:
        b = p.bbox
        assert -1 <= b[0] and b[3] <= 257 and -1 <= b[1] and b[4] <= 257, b
    other = {p.object_id for p in P.plate_parts(PASTA, info, 1)[0]}
    assert not other & {p.object_id for p in ps}


def test_budget_respected(tmp_path):
    n = 200                                          # 2 * n * n = 80 000 tris per grid -> 5 grids
    xs = np.linspace(0, 100, n + 1)
    gx, gy = np.meshgrid(xs, xs)
    z = np.sin(gx / 7) * np.cos(gy / 9) * 10
    verts = np.stack([gx.ravel(), gy.ravel(), z.ravel()], axis=1)
    idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    tris = np.concatenate([np.stack([a, b, c], 1), np.stack([b, d, c], 1)])
    tris = np.concatenate([tris, tris + len(verts), tris + 2 * len(verts), tris + 3 * len(verts),
                           tris + 4 * len(verts), tris + 5 * len(verts)])
    verts = np.concatenate([verts + [i * 0.01, 0, 0] for i in range(6)])
    assert len(tris) >= 400_000 - 1
    p, c = P.simplify(verts, tris, np.zeros(len(tris), np.uint8), 150_000)
    assert 0 < len(p) <= 150_000 and len(c) == len(p)
    small, _ = P.simplify(verts, tris, np.zeros(len(tris), np.uint8), 1000)
    assert 0 < len(small) <= 1000


def test_written_file_roundtrip(tmp_path):
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 1, [Part(1, paint=["", "8", "", ""])]), Obj(2, "b", 1, [Part(2)])],
                    plates=[[1, 2]], filaments=["#FF0000", "#00FF00"])
    info = read_3mf(src)
    head, pos, col = read_parts_file(_write(src, info, tmp_path / "o.bin.gz"))
    assert head["version"] == 1 and [p["id"] for p in head["parts"]] == ["1#0", "2#0"]
    assert len(pos) == 9 * 8 and len(col) == 8
    assert sorted(set(col.tolist())) == [0, 2]
    assert head["parts"][0]["colours"] == [1, 2]


def test_malformed_vertex_is_threemf_error(tmp_path):
    import zipfile
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "o", 1, [Part(1)])], plates=[[1]], filaments=["#FF0000"])
    info = read_3mf(src)
    with zipfile.ZipFile(src) as z:
        files = {n: z.read(n) for n in z.namelist()}
    name = "3D/Objects/object_1.model"
    files[name] = files[name].replace(b'<vertex x="10" y="0" z="0"/>', b'<vertex y="0" z="0"/>')
    with zipfile.ZipFile(src, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    with pytest.raises(ThreeMFError):
        P.plate_parts(src, info, 1)


def test_colours_include_every_state_of_a_subdivided_triangle(tmp_path):
    # "40843" paints one triangle with states 0, 1 and 2: the part uses colours 1, 2 and its own colour 3,
    # even though the preview shows the triangle in one colour
    src = build_3mf(tmp_path / "m.3mf", [Obj(1, "a", 3, [Part(1, paint=["40843"])])],
                    plates=[[1]], filaments=["#FF0000", "#00FF00", "#0000FF"])
    info = read_3mf(src)
    head, _, _ = read_parts_file(_write(src, info, tmp_path / "o.bin.gz"))
    assert head["parts"][0]["colours"] == [1, 2, 3]


def test_prusa_extruders_reach_the_part_colours(tmp_path):
    # object 1: extruder 2 (one volume on 3); object 2: unpainted on extruder 1
    src = build_3mf(tmp_path / "p.3mf", [Obj(1, "a", 2, [Part(1, extruder=3)]), Obj(2, "b", 1, [Part(2)])],
                    filaments=["#FF0000", "#00FF00", "#0000FF"], prusa=True)
    info = read_3mf(src)
    ps, _ = P.plate_parts(src, info, 1)
    assert {p.object_id: p.colours for p in ps} == {"1": [3], "2": [1]}
    assert sorted({c for p in ps for c in p.colours}) == info.plate(1).colours


def test_part_colours_match_the_plate_colours_for_every_fixture(tmp_path):
    fixtures = [build_3mf(tmp_path / "bambu.3mf", [Obj(1, "a", 1, [Part(1, paint=["", "8", "", ""])]), Obj(2, "b", 3, [Part(2)])],
                          plates=[[1, 2]], filaments=["#FF0000", "#00FF00", "#0000FF"]),
                build_3mf(tmp_path / "prusa.3mf", [Obj(1, "a", 2, [Part(1, extruder=3)]), Obj(2, "b", 1, [Part(2)])],
                          filaments=["#FF0000", "#00FF00", "#0000FF"], prusa=True)]
    for src in fixtures:
        info = read_3mf(src)
        for pl in info.plates:
            ps, _ = P.plate_parts(src, info, pl.index)
            assert sorted({c for p in ps for c in p.colours}) == pl.colours, src.name


def _same_scan(z, name, **kw):
    import zipfile as _zf  # noqa: F401
    fast_objs, fast_items = P._scan(z, name, **kw)
    slow_objs, slow_items = P._scan(z, name, fast=False)
    assert fast_items == slow_items and fast_objs.keys() == slow_objs.keys()
    for k, s in slow_objs.items():
        f = fast_objs[k]
        assert (f.name, f.components) == (s.name, s.components)
        assert (f.mesh is None) == (s.mesh is None)
        if s.mesh is not None:
            np.testing.assert_array_equal(f.mesh.verts, s.mesh.verts)
            np.testing.assert_array_equal(f.mesh.tris, s.mesh.tris)
            np.testing.assert_array_equal(f.mesh.col, s.mesh.col)
            assert f.mesh.states == s.mesh.states


ODD_MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
 xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06" xmlns:m="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
 <resources>
  <object id="1" name="plain" type="model"><mesh>
   <vertices><vertex x="0" y="0" z="0"/><vertex x="10.5" y="0" z="1e-3"/>
    <vertex x="0" y="10" z="0" /><vertex z="5" y="5" x="5"/></vertices>
   <triangles>
    <triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="1" v3="3" paint_color="8"/>
    <triangle v1="1" v2="2" v3="3" slic3rpe:mmu_segmentation="4"/>
    <triangle v1="0" v2="2" v3="3" paint_color="1C0"/>
    <triangle v3="3" v1="0" v2="1"/>
   </triangles></mesh></object>
  <object id="2" name="prefixed" type="model"><m:mesh>
   <m:vertices><m:vertex x="1" y="2" z="3"/><m:vertex x="4" y="5" z="6"/><m:vertex x="7" y="8" z="9"/></m:vertices>
   <m:triangles><m:triangle v1="0" v2="1" v3="2"/></m:triangles></m:mesh></object>
  <object id="5" name="spaced" type="model"><mesh>
   <vertices>
     <vertex x="1.5" y="-2" z="3e-2" />
     <vertex x="4" y="5" z="6" />
     <vertex x="7" y="8" z="9" />
   </vertices>
   <triangles>
     <triangle v1="0" v2="1" v3="2" />
     <triangle v1="2" v2="1" v3="0"/>
     <triangle v1="0" v2="2" v3="1" face_property="3" />
     <triangle v1="1" v2="0" v3="2" face_property="3" other="x"/>
   </triangles></mesh></object>
  <object id="6" name="painted" type="model"><mesh>
   <vertices>
     <vertex x="0" y="0" z="0" />
     <vertex x="2" y="0" z="0" />
     <vertex x="0" y="2" z="0" />
     <vertex x="2" y="2" z="1" />
   </vertices>
   <triangles>
     <triangle v1="0" v2="1" v3="2" paint_color="841" />
     <triangle v1="1" v2="3" v3="2" />
     <triangle v1="0" v2="1" v3="3" slic3rpe:mmu_segmentation="8" />
     <triangle v1="0" v2="3" v3="2" paint_color="841" face_property="2" />
     <triangle v1="2" v2="1" v3="0" paint_color="" slic3rpe:mmu_segmentation="4" />
   </triangles></mesh></object>
  <object id="3" name="empty" type="model"><mesh><vertices/><triangles/></mesh></object>
  <object id="4" name="group" type="model"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 5 5 0"/></components></object>
 </resources>
 <build><item objectid="4"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 50 0"/></build>
</model>"""


def test_bulk_mesh_reader_matches_the_element_reader_on_awkward_xml(tmp_path):
    import zipfile
    src = tmp_path / "odd.3mf"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", ODD_MODEL)
    with zipfile.ZipFile(src) as z:
        for chunk in (7, 64, 1 << 20):
            _same_scan(z, "3D/3dmodel.model", chunk=chunk)
        objs, _ = P._scan(z, "3D/3dmodel.model")
    assert objs["1"].mesh.tris.shape == (5, 3) and objs["1"].mesh.col.tolist()[0] == 0
    assert objs["2"].mesh.verts.tolist() == [[1, 2, 3], [4, 5, 6], [7, 8, 9]]
    assert len(objs["6"].mesh.tris) > 5 and objs["6"].mesh.states > {0}   # split faces were cut into their regions


@pytest.mark.parametrize("path", sorted(MODELS.glob("*.3mf"))[:6], ids=lambda p: p.name[:30])
def test_bulk_mesh_reader_matches_the_element_reader_on_real_files(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.endswith(".model")]
        for n in names:
            _same_scan(z, n, chunk=4096)
