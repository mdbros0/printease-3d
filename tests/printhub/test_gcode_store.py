import hashlib

from printhub.library.gcode_store import GcodeStore


def test_put_then_get_returns_path_and_hash(tmp_path):
    st = GcodeStore(tmp_path)
    p = st.put("a.gcode", b"G1 X1\n")
    got = st.get("a.gcode")
    assert got is not None and got[0] == p and got[0].read_bytes() == b"G1 X1\n"
    assert got[1] == hashlib.sha256(b"G1 X1\n").hexdigest()


def test_same_name_new_content_replaces(tmp_path):
    st = GcodeStore(tmp_path)
    st.put("a.gcode", b"old")
    st.put("a.gcode", b"new")
    assert st.get("a.gcode")[0].read_bytes() == b"new"
    assert st.get("a.gcode")[1] == hashlib.sha256(b"new").hexdigest()


def test_prunes_oldest_beyond_keep(tmp_path):
    st = GcodeStore(tmp_path, keep=2)
    for n in ("a", "b", "c"):
        st.put(f"{n}.gcode", n.encode())
    assert st.get("a.gcode") is None and st.get("c.gcode") is not None
    assert st.get("b.gcode") is not None


def test_get_unknown_is_none(tmp_path):
    assert GcodeStore(tmp_path).get("nope.gcode") is None
