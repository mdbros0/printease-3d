import pytest

from printhub.library.paint import PaintError, decode_states, remap_states


@pytest.mark.parametrize("code,states", [("4", {1}), ("8", {2}), ("0C", {3}), ("2C", {5}), ("0FC", {18}),
                                         ("40843", {0, 1, 2}), ("", set())])
def test_decode(code, states):
    assert decode_states(code) == states


def test_remap_simple():
    assert remap_states("8", {2: 1}) == "4"
    assert remap_states("4", {1: 3}) == "0C"
    assert remap_states("0C", {3: 1}) == "4"
    assert remap_states("40843", {2: 1}) == "40443"   # split node kept, child 2 -> 1, 0 untouched


def test_remap_identity_roundtrip():
    assert remap_states("40843", {}) == "40843"


def test_remap_extended_roundtrip():
    assert remap_states("4", {1: 18}) == "0FC"


@pytest.mark.parametrize("bad", ["G", "C", "4 4"])
def test_malformed_raises(bad):          # spec 5.2a req 9: never read garbage as "unpainted"
    with pytest.raises(PaintError):
        decode_states(bad)


@pytest.mark.parametrize("bad", ["3", "13", "23", "443", "44", "48", "0C4"])
def test_bad_tree_structure_raises(bad):   # truncated children / trailing junk
    with pytest.raises(PaintError):
        decode_states(bad)


def test_remap_negative_target_raises():
    with pytest.raises(PaintError):
        remap_states("4", {1: -1})


def test_split_leaves_reads_the_last_child_first():
    from printhub.library.paint import split_leaves
    # stream 1,4,8: a one-edge split; the first leaf read (state 1) is the LAST child, the second (state 2) child 0
    leaves = split_leaves("841", (0, 0, 0), (2, 0, 0), (0, 2, 0))
    assert [s for _, s in leaves] == [1, 2]
    assert leaves[1][0] == ((0, 0, 0), (2, 0, 0), (1, 1, 0))      # child 0: (v0, v1, midpoint of v2-v1)
    assert leaves[0][0] == ((1, 1, 0), (0, 2, 0), (0, 0, 0))      # child 1: (m12, v2, v0)


def test_split_leaves_extended_state_and_bad_codes():
    import pytest
    from printhub.library.paint import PaintError, split_leaves
    assert split_leaves("0c", (0, 0, 0), (1, 0, 0), (0, 1, 0))[0][1] == 3    # leaf "11" prefix + nibble 0 -> state 3
    for bad in ("1", "81", "zz"):
        with pytest.raises(PaintError):
            split_leaves(bad, (0, 0, 0), (1, 0, 0), (0, 1, 0))
