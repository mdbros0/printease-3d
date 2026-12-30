"""TriangleSelector paint-code decoding and remapping (3MF `paint_color` strings).

Nibbles are read from the end of the string. A nibble whose low 2 bits are non-zero is a split
node (its children follow). Otherwise it is a leaf whose state is the upper 2 bits; state 3 is
extended: the following nibbles add to 3, and a nibble of 15 means "keep adding".
"""
from __future__ import annotations

_HEX = set("0123456789abcdefABCDEF")


class PaintError(ValueError):
    """Malformed paint code."""


def _nibbles(code: str) -> list[int]:
    code = code.strip()
    if any(c not in _HEX for c in code):
        raise PaintError(f"non-hex character in paint code: {code!r}")
    return [int(c, 16) for c in reversed(code)]


def _leaves(nib: list[int]):
    """Yield ('split', nibble) or ('leaf', state) items in reading order."""
    i = 0
    pending = 1  # nodes still expected; one paint string holds a single triangle's tree
    while i < len(nib):
        if pending == 0:
            raise PaintError("trailing nibbles after the paint tree is complete")
        c = nib[i]
        i += 1
        pending -= 1
        if c & 0b11:
            pending += (c & 0b11) + 1  # 1 -> 2 children, 2 -> 3, 3 -> 4
            yield "split", c
            continue
        st = c >> 2
        if st == 3:
            while True:
                if i >= len(nib):
                    raise PaintError("dangling extended state in paint code")
                n = nib[i]
                i += 1
                st += n
                if n != 15:
                    break
        yield "leaf", st
    if nib and pending:
        raise PaintError("paint tree is truncated: split children missing")


def decode_states(code: str) -> set[int]:
    return {v for kind, v in _leaves(_nibbles(code)) if kind == "leaf"}


def _encode_leaf(state: int) -> list[int]:
    if state < 3:
        return [state << 2]
    rest = state - 3
    return [12] + [15] * (rest // 15) + [rest % 15]


def remap_states(code: str, mapping: dict[int, int]) -> str:
    out: list[int] = []
    for kind, v in _leaves(_nibbles(code)):
        if kind == "split":
            out.append(v)
        else:
            target = mapping.get(v, v) if v != 0 else 0
            if target < 0:
                raise PaintError(f"negative target state {target}")
            out.extend(_encode_leaf(target))
    return "".join(f"{n:X}" for n in reversed(out))


def split_leaves(code: str, p0, p1, p2):
    """Tessellate one triangle by its paint code: [(corner points (3 x 3 floats), state)], in tree order.

    Leaves come back in stream order (last child first). Mirrors OrcaSlicer's TriangleSelector::perform_split: a node's corners are rotated so the special side
    comes first, then 1, 2 or 3 edges are split at their midpoints (2, 3 or 4 children). Raises PaintError."""
    nib = _nibbles(code)
    out: list = []
    pos = 0

    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)

    def node(tv) -> None:
        nonlocal pos
        if pos >= len(nib):
            raise PaintError("paint tree is truncated")
        c = nib[pos]
        pos += 1
        n = c & 0b11
        if not n:
            st = c >> 2
            if st == 3:   # "11" prefix: one nibble of state-3, or 0b1111 then state-18
                if pos >= len(nib):
                    raise PaintError("dangling extended state in paint code")
                k = nib[pos]
                pos += 1
                if k == 15:
                    if pos >= len(nib):
                        raise PaintError("dangling extended state in paint code")
                    k = nib[pos] + 15
                    pos += 1
                st = k + 3
            out.append((tv, st))
            return
        sp = 0 if n == 3 else c >> 2
        v0, v1, v2 = tv[sp % 3], tv[(sp + 1) % 3], tv[(sp + 2) % 3]
        if n == 1:
            m12 = mid(v2, v1)
            kids = [(v0, v1, m12), (m12, v2, v0)]
        elif n == 2:
            m01, m20 = mid(v1, v0), mid(v0, v2)
            kids = [(v0, m01, m20), (m01, v1, m20), (v1, v2, m20)]
        else:
            m01, m12, m20 = mid(v1, v0), mid(v2, v1), mid(v0, v2)
            kids = [(v0, m01, m20), (m01, v1, m12), (m12, v2, m20), (m01, m12, m20)]
        for k in reversed(kids):   # the stream lists the last child first
            node(k)

    node((tuple(p0), tuple(p1), tuple(p2)))
    if pos != len(nib):
        raise PaintError("trailing nibbles after the paint tree is complete")
    return out
