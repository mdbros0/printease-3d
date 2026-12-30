"""Projects: a named, ordered list of plates to print (e.g. every part of a set), with status worked out from History.

An item is Printing while a print of a slice of its model+plate runs, Done when enough of those prints completed since
the item was added (prints rated Problem don't count), else To print. A print belongs to a slice by `slice_id`, or by
`printer_filename` for prints started from Files with a file PrintEase 3D sent."""

from __future__ import annotations

from datetime import datetime

_PROJECT_FIELDS = {"name", "notes"}
_ITEM_FIELDS = {"position", "copies"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _name(v) -> str:
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= 80:
        raise ValueError("the name must be 1 to 80 characters")
    return v.strip()


def _notes(v) -> str:
    if not isinstance(v, str) or len(v) > 1000:
        raise ValueError("notes must be text of at most 1000 characters")
    return v


def _copies(v) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 99:
        raise ValueError("copies must be a whole number from 1 to 99")
    return v


class Projects:
    def __init__(self, db) -> None:
        self.db = db

    # ---- projects

    def _project(self, pid: int):
        r = self.db.execute("select id, name, notes, created from projects where id=?", (pid,)).fetchone()
        if r is None:
            raise KeyError(pid)
        return r

    def list(self) -> list[dict]:
        out = []
        for pid, name, notes, created in self.db.execute("select id, name, notes, created from projects order by created desc, id desc").fetchall():
            items = self._items(pid)
            out.append({"id": pid, "name": name, "notes": notes, "created": created, "total": len(items),
                        "done": sum(i["status"] == "done" for i in items)})
        return out

    def get(self, pid: int) -> dict:
        _, name, notes, created = self._project(pid)
        items = self._items(pid)
        return {"id": pid, "name": name, "notes": notes, "created": created, "items": items, "total": len(items),
                "done": sum(i["status"] == "done" for i in items)}

    def create(self, name, notes: str = "") -> dict:
        cur = self.db.execute("insert into projects (name, notes, created) values (?,?,?)", (_name(name), _notes(notes), _now()))
        return self.get(cur.lastrowid)

    def update(self, pid: int, **changes) -> dict:
        bad = set(changes) - _PROJECT_FIELDS
        if bad:
            raise ValueError(f"cannot change: {', '.join(sorted(bad))}")
        self._project(pid)
        if "name" in changes:
            self.db.execute("update projects set name=? where id=?", (_name(changes["name"]), pid))
        if "notes" in changes:
            self.db.execute("update projects set notes=? where id=?", (_notes(changes["notes"]), pid))
        return self.get(pid)

    def delete(self, pid: int) -> None:
        self._project(pid)
        self.db.execute("delete from project_items where project_id=?", (pid,))
        self.db.execute("delete from projects where id=?", (pid,))

    # ---- items

    def add_item(self, pid: int, model_id: str, plate: int, copies: int = 1) -> dict:
        self._project(pid)
        if self.db.execute("select 1 from models where id=?", (model_id,)).fetchone() is None:
            raise KeyError(model_id)
        if isinstance(plate, bool) or not isinstance(plate, int) or plate < 0:
            raise ValueError("plate must be a plate number")
        pos = self.db.execute("select coalesce(max(position), -1) + 1 from project_items where project_id=?", (pid,)).fetchone()[0]
        cur = self.db.execute("insert into project_items (project_id, model_id, plate, position, copies, added) values (?,?,?,?,?,?)",
                              (pid, model_id, plate, pos, _copies(copies), _now()))
        return self._item(pid, cur.lastrowid)

    def update_item(self, pid: int, iid: int, **changes) -> dict:
        bad = set(changes) - _ITEM_FIELDS
        if bad:
            raise ValueError(f"cannot change: {', '.join(sorted(bad))}")
        self._item(pid, iid)
        if "copies" in changes:
            self.db.execute("update project_items set copies=? where id=?", (_copies(changes["copies"]), iid))
        if "position" in changes:
            to = changes["position"]
            if isinstance(to, bool) or not isinstance(to, int):
                raise ValueError("position must be a whole number")
            ids = [r[0] for r in self.db.execute("select id from project_items where project_id=? order by position, id", (pid,))]
            ids.remove(iid)
            ids.insert(max(0, min(to, len(ids))), iid)
            for n, i in enumerate(ids):
                self.db.execute("update project_items set position=? where id=?", (n, i))
        return self._item(pid, iid)

    def delete_item(self, pid: int, iid: int) -> None:
        self._item(pid, iid)
        self.db.execute("delete from project_items where id=?", (iid,))

    def _item(self, pid: int, iid: int) -> dict:
        for i in self._items(pid):
            if i["id"] == iid:
                return i
        raise KeyError(iid)

    def _items(self, pid: int) -> list[dict]:
        rows = self.db.execute(
            "select i.id, i.model_id, i.plate, i.position, i.copies, i.added, m.name from project_items i "
            "left join models m on m.id = i.model_id where i.project_id=? order by i.position, i.id", (pid,)).fetchall()
        return [self._status(*r) for r in rows]

    def _status(self, iid, model_id, plate, position, copies, added, model_name) -> dict:
        slices = self.db.execute("select id, printer_filename, status from slices where model_id=? and plate=? order by created", (model_id, plate)).fetchall()
        ids = [s[0] for s in slices]
        files = [s[1] for s in slices if s[1]]
        latest = next((s[0] for s in reversed(slices) if s[2] == "done"), None)
        done = printing = 0
        if slices:
            q = (f"select p.ended, p.result, o.outcome from prints p left join print_outcomes o on o.print_id = p.id "
                 f"where p.started >= ? and (p.slice_id in ({','.join('?' * len(ids))})"
                 + (f" or (p.slice_id is null and p.printer_filename in ({','.join('?' * len(files))}))" if files else "") + ")")
            for ended, result, outcome in self.db.execute(q, (added, *ids, *files)):
                if ended is None:
                    printing += 1
                elif result == "completed" and outcome != "problem":
                    done += 1
        status = "printing" if printing else "done" if done >= copies else "to_print"
        return {"id": iid, "model_id": model_id, "model_name": model_name or "(deleted model)", "plate": plate,
                "position": position, "copies": copies, "done_count": done, "status": status, "added": added,
                "latest_slice_id": latest}
