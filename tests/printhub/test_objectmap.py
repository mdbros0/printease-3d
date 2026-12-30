from printhub.objectmap import parse_objects, objects_on_layer

KLIPPER = """; header
EXCLUDE_OBJECT_DEFINE NAME=cube_id_0_copy_0 CENTER=50,60 POLYGON=[[40,50],[60,50],[60,70],[40,70],[40,50]]
EXCLUDE_OBJECT_DEFINE NAME=ring_id_1_copy_0 CENTER=200,100 POLYGON=[[190,90],[210,90],[210,110],[190,110]]
;LAYER_CHANGE
;Z:0.2
EXCLUDE_OBJECT_START NAME=cube_id_0_copy_0
G1 X45 Y55 E1
EXCLUDE_OBJECT_END NAME=cube_id_0_copy_0
EXCLUDE_OBJECT_START NAME=ring_id_1_copy_0
G1 X195 Y95 E1
EXCLUDE_OBJECT_END NAME=ring_id_1_copy_0
;LAYER_CHANGE
;Z:0.4
EXCLUDE_OBJECT_START NAME=cube_id_0_copy_0
G1 X45 Y55 E1
EXCLUDE_OBJECT_END NAME=cube_id_0_copy_0
"""


def comment_gcode(n_objects=2):
    out = ["; header"]
    for layer in range(1, 4):
        out += [";LAYER_CHANGE", f";Z:{layer * 0.2}"]
        for i in range(n_objects):
            x0, y0 = 10 + (i % 10) * 20, 10 + (i // 10) * 20
            out += [f"; printing object part{i}.stl id:{i} copy 0",
                    f"G1 X{x0} Y{y0} E0.5", f"G1 X{x0 + 10} Y{y0} E0.5", f"G1 X{x0 + 10} Y{y0 + 10} E0.5",
                    f"G1 X{x0} Y{y0 + 10} E0.5", "G1 X0 Y0 F9000",  # a travel: ignored
                    f"; stop printing object part{i}.stl id:{i} copy 0"]
    return "\n".join(out)


def test_klipper_definitions_and_layers():
    r = parse_objects(KLIPPER)
    assert r["labelled"] is True and r["bed"] == [256, 256]
    cube, ring = r["objects"]
    assert cube["id"] == 1 and cube["name"] == "cube" and cube["center"] == [50, 60]
    assert cube["polygon"][0] == [40, 50] and len(cube["polygon"]) == 5
    assert cube["layers"] == [[1, 2]] and ring["layers"] == [[1, 1]]
    assert objects_on_layer(r, 1) == [1, 2] and objects_on_layer(r, 2) == [1] and objects_on_layer(r, 9) == []


def test_orca_comment_labels_get_a_hull_from_the_extrusion():
    r = parse_objects(comment_gcode(2))
    assert r["labelled"] and [o["name"] for o in r["objects"]] == ["part0.stl", "part1.stl"]
    a = r["objects"][0]
    assert a["center"] == [15, 15]  # travel to X0 Y0 is not counted
    assert sorted(map(tuple, a["polygon"]))[0] == (10, 10) and len(a["polygon"]) >= 4
    assert a["layers"] == [[1, 3]]


def test_many_objects():
    r = parse_objects(comment_gcode(40))
    assert len(r["objects"]) == 40 and [o["id"] for o in r["objects"]] == list(range(1, 41))
    assert len(objects_on_layer(r, 2)) == 40


def test_unlabelled_file_returns_empty_list():
    r = parse_objects("G28\n;LAYER_CHANGE\nG1 X10 Y10 E1\n")
    assert r == {"labelled": False, "bed": [256, 256], "total_layers": 1, "objects": []}


def test_empty_and_garbage_input():
    assert parse_objects("")["objects"] == []
    assert parse_objects("EXCLUDE_OBJECT_DEFINE NAME=x CENTER=a,b POLYGON=nope\n")["objects"][0]["polygon"] == []


def test_layer_ranges_merge_and_split():
    text = ("EXCLUDE_OBJECT_DEFINE NAME=a CENTER=1,1 POLYGON=[[0,0],[2,0],[2,2]]\n"
            + "".join(f";LAYER_CHANGE\nEXCLUDE_OBJECT_START NAME=a\nEXCLUDE_OBJECT_END NAME=a\n" if n != 3 else ";LAYER_CHANGE\n"
                      for n in range(1, 6)))
    assert parse_objects(text)["objects"][0]["layers"] == [[1, 2], [4, 5]]


def test_slices_ask_orca_for_object_labels(tmp_path, monkeypatch):
    from printhub.library import worker
    seen = {}
    monkeypatch.setattr(worker.orca, "slice_multicolor", lambda *a, **kw: seen.update(kw) or {})
    req = type("R", (), {"overrides": {}, "process": "P", "plate": 1, "plate_type": "textured"})()
    plan = type("Pl", (), {"filaments": [], "colours": [], "support_tool": None})()
    monkeypatch.setattr(worker, "to_orca", lambda *a: {"enable_support": "0"})
    worker._run_orca([], [], req, plan, tmp_path, 60, False)
    # labels only: Klipper EXCLUDE_OBJECT commands (exclude_object) are not known to be accepted by the stock firmware
    assert seen["overrides"] == {"gcode_label_objects": "1", "enable_support": "0"}


def test_copies_of_one_part_are_numbered():
    text = "\n".join(
        [";LAYER_CHANGE"] + [l for k in range(3) for l in (
            f"; printing object keyring.stl id:0 copy {k}", f"G1 X{10 + 30 * k} Y10 E1", f"G1 X{20 + 30 * k} Y20 E2",
            f"G1 X{20 + 30 * k} Y10 E3", f"; stop printing object keyring.stl id:0 copy {k}")]
        + ["; printing object lid.stl id:1 copy 0", "G1 X150 Y10 E1", "G1 X160 Y20 E2", "G1 X160 Y10 E3",
           "; stop printing object lid.stl id:1 copy 0"])
    objs = parse_objects(text)["objects"]
    assert [(o["name"], o.get("copy"), o.get("copies")) for o in objs] == [
        ("keyring.stl", 1, 3), ("keyring.stl", 2, 3), ("keyring.stl", 3, 3), ("lid.stl", None, None)]
