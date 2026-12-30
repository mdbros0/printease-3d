"""Write src/printhub/setup/profiles.json: the OrcaSlicer profile files the CC2 needs, pinned to one release.

    python scripts/build_profile_manifest.py <profiles folder of that release> [tag]

The folder is only read to find which files the CC2 presets inherit from; every hash is checked against the
release on GitHub, so a locally edited file cannot end up in the list."""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

VENDORS = ("OrcaFilamentLibrary", "Elegoo")  # same order as orca._index: the vendor wins on equal names
OUT = Path(__file__).resolve().parents[1] / "src" / "printhub" / "setup" / "profiles.json"


def tree(tag: str) -> dict[str, str]:
    """path under resources/profiles -> git blob hash"""
    api = "https://api.github.com/repos/OrcaSlicer/OrcaSlicer/git/trees/"

    def get(ref: str, rec: str = "") -> list[dict]:
        with urllib.request.urlopen(api + ref + rec, timeout=30) as r:
            return json.load(r)["tree"]
    sha = next(e["sha"] for e in get(f"{tag}:resources") if e["path"] == "profiles")
    top = {e["path"]: e["sha"] for e in get(sha)}
    return {f"{v}/{e['path']}": e["sha"] for v in VENDORS for e in get(top[v], "?recursive=1") if e["type"] == "blob"}


def main(root: Path, tag: str) -> None:
    official = tree(tag)
    files: dict[str, dict] = {}
    for kind in ("machine", "process", "filament"):
        idx: dict[str, tuple[str, dict]] = {}
        for v in VENDORS:
            for f in (root / v / kind).rglob("*.json"):
                rel = f.relative_to(root).as_posix()
                if rel not in official:
                    continue
                data = json.loads(f.read_text(encoding="utf-8"))
                if data.get("name"):
                    idx[data["name"]] = (rel, data)
        for name, (_, d) in list(idx.items()):
            up = d  # the printers a preset fits are often only named in a file it inherits from
            while not up.get("compatible_printers") and up.get("inherits") in idx:
                up = idx[up["inherits"]][1]
            fits = "Carbon 2 " in name or any("Carbon 2 " in c for c in up.get("compatible_printers") or [])
            if d.get("instantiation") != "true" or not fits:
                continue
            while name:
                rel, d = idx[name]  # KeyError = an inherited file is missing: stop here, not on someone's PC
                raw = (root / rel).read_bytes()
                if hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest() != official[rel]:
                    raise SystemExit(f"{rel} differs from {tag}")
                files[rel] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
                name = d.get("inherits", "")
    OUT.write_text(json.dumps({"tag": tag, "files": dict(sorted(files.items()))}, indent=1) + "\n", encoding="utf-8")
    print(len(files), "files,", sum(f["size"] for f in files.values()), "bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "v2.5.2")
