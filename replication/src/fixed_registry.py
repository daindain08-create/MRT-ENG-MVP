"""Immutable full-content registry and separate snapshot view observations."""
from copy import deepcopy
import hashlib
import json

from l02 import ShapeError, demand, key


def frozen_bytes(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


class Conflict(ShapeError):
    def __init__(self, typed_key, original, incoming, original_bytes, incoming_bytes):
        super().__init__(incoming, "same fixed key, different canonical content")
        self.details = {"typed_key": dict(zip(("record_type", "id", "version"), typed_key)),
                        "original": original, "incoming": incoming,
                        "original_sha256": digest(original_bytes), "incoming_sha256": digest(incoming_bytes)}


class Registry:
    def __init__(self):
        self.rows = {}

    def register(self, record, location):
        k = key(record["ref"], location + "/ref")
        data = frozen_bytes(record)
        if k in self.rows:
            old, pos = self.rows[k]
            if data != old:
                raise Conflict(k, pos, location, old, data)
        else:
            self.rows[k] = (data, location)
        return k

    def resolve(self, reference, location):
        k = key(reference, location)
        demand(k in self.rows, location, "unresolved exact fixed key")
        return json.loads(self.rows[k][0])

    def records(self):
        return [json.loads(row[0]) for _, row in sorted(self.rows.items())]


def pre_evaluation_register(case):
    """Check input declarations before graph evaluation (in their original form)."""
    r = Registry()
    for group in ("claims", "scopes", "obligations", "supports"):
        for i, obj in enumerate(case.get(group, [])):
            r.register(obj, f"/{group}/{i}")
    for name in ("X0", "X1"):
        for i, e in enumerate(case[name]["evidence"]):
            r.register(e, f"/{name}/evidence/{i}")


def records_in(book):
    for kind, rows in book["records"].items():
        for i, record in enumerate(rows):
            yield kind, i, record


def cross_snapshot_projection(old, new, view0, view1):
    r, indices = Registry(), []
    for name, book in (("X0", old), ("X1", new)):
        seen = set()
        for kind, i, rec in records_in(book):
            seen.add(r.register(rec, f"/{name}/records/{kind}/{i}"))
        indices.append(seen)
    a = {key(v["ref"], "/view/ref"): v for v in view0["records"]}
    b = {key(v["ref"], "/view/ref"): v for v in view1["records"]}
    same = []
    for k in sorted(indices[0] & indices[1]):
        data, pos = r.rows[k]
        left = next(z for _, _, z in records_in(old) if key(z["ref"], pos) == k)
        right = next(z for _, _, z in records_in(new) if key(z["ref"], pos) == k)
        if data != frozen_bytes(left) or data != frozen_bytes(right):
            raise ShapeError(pos, "fixed resolution mismatch")
        av, bv = a.get(k), b.get(k)
        same.append({"ref": left["ref"], "fixed_sha256": digest(data), "fixed_bytes_equal": True,
                     "X0_view": av, "X1_view": bv,
                     "view_state_differs": (av or {}).get("state") != (bv or {}).get("state")})
    return {"registry": r.records(), "shared": same}


def view_key(snapshot, ref):
    return {"snapshot_id": snapshot["id"], "snapshot_version": snapshot["version"], **ref}


def observed_views(book, raw, snapshot):
    snapshot_ref = {"record_type": "Snapshot", "id": snapshot["snapshot_id"], "version": snapshot["version"]}
    current = {key(r, "/current_evidence") for r in book["current_evidence"]}
    source_records = {key(e["ref"], "/evidence"): e for e in snapshot["evidence"]}
    result = []
    for e in book["records"]["Evidence"]:
        r = e["ref"]
        k = key(r, "/view/evidence/ref")
        member = k in current
        value, reason = "U", "historical_only"
        if member:
            v = source_records[k]["integrity"]
            value = {"verified": "T", "failed": "F"}.get(v, "U")
            reason = {"T": "current_attested", "F": "adopted_excerpt_invalidated", "U": "integrity_unconfirmed"}[value]
        else:
            supersedes = snapshot.get("supersedes")
            if supersedes and supersedes["prior"] == r:
                incoming = source_records[key(supersedes["ref"], "/supersedes/ref")]
                if incoming["integrity"] == "failed":
                    value, reason = "F", "adopted_excerpt_invalidated"
        result.append({"ref": r, "view_key": view_key(snapshot_ref, r),
                       "state": {"membership": "current" if member else "historical_only",
                                 "current_use": member and value == "T", "evidence_validity": value, "reason": reason}})
    for s in raw["IR"]["Support"]:
        fields = ("fit", "fit_reason", "path_state", "evidence_validity", "exclusion_reasons",
                  "open_reasons", "dependencies")
        result.append({"ref": s["ref"], "view_key": view_key(snapshot_ref, s["ref"]),
                       "state": {f: s[f] for f in fields}})
    return {"snapshot": snapshot_ref, "records": result}


def registry_control(data):
    registry = Registry()
    editions = {}
    try:
        for i, edition in enumerate(data["editions"]):
            sp = f"/editions/{i}"
            snap = edition["snapshot"]
            id_ = key(snap, sp + "/snapshot", {"Snapshot"})[1]
            demand(id_ not in editions, sp + "/snapshot", "duplicate snapshot id")
            for j, row in enumerate(edition["registrations"]):
                registry.register(row, f"{sp}/registrations/{j}")
            editions[id_] = edition
    except Conflict as err:
        first = registry.resolve(err.details["typed_key"], err.details["original"])
        return {"status": "FAIL", "diagnostic": {"field_path": err.path,
                   "cause_path": err.path, "reason": err.reason, **err.details},
                "original_kept": digest(frozen_bytes(first)) == err.details["original_sha256"],
                "formal_judgment_emitted": False}

    def eligible(edition, ref):
        registry.resolve(ref, "/view/target")
        matches = [x for x in edition["evaluation_inputs"] if x["ref"] == ref]
        demand(len(matches) == 1, "/view/evaluation_inputs", "one declared adoption entry required")
        return ref in edition["active_refs"] and matches[0].get("adoption") == "current" and matches[0].get("current_adoption") != "withdrawn"

    views = []
    for edition in editions.values():
        for inp in edition["evaluation_inputs"]:
            r = inp["ref"]
            row = registry.resolve(r, "/view/ref")
            state = ({"eligible": eligible(edition, r)} if r["record_type"] == "Evidence"
                     else {"dependencies": [{"ref": p, "eligible": eligible(edition, p)}
                                            for p in inp["depends_on"]]})
            views.append({"view_key": view_key(edition["snapshot"], r), "ref": r, "state": state,
                          "fixed_sha256": digest(frozen_bytes(row))})
    observations = []
    for i, (snap, ref, mode) in enumerate(data["queries"]):
        row = registry.resolve(ref, f"/queries/{i}/1")
        obs = {"snapshot_id": snap, "mode": mode, "resolved_ref": row["ref"],
               "fixed_sha256": digest(frozen_bytes(row))}
        if mode == "current_use":
            obs["eligible"] = eligible(editions[snap], ref)
        else:
            demand(mode == "historical_exact", f"/queries/{i}/2", "unsupported lookup")
        observations.append(obs)
    return {"status": "ACCEPTED", "registry": registry.records(), "views": views,
            "queries": observations, "formal_judgment_emitted": False}
