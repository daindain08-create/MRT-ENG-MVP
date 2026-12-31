"""G2-L02-OP48-profile@1 shape validator. No expected results."""
from datetime import datetime
import re

COMMON = {"Source", "Rule", "Snapshot", "Environment"}


class ShapeError(ValueError):
    def __init__(self, path, reason, field_path=None):
        self.path, self.reason = path, reason
        self.field_path = path if field_path is None else field_path
        super().__init__(path + ": " + reason)


def demand(ok, path, reason):
    if not ok:
        raise ShapeError(path, reason)


def key(v, p, allowed=None):
    demand(isinstance(v, dict) and set(v) == {"record_type", "id", "version"},
           p, "exact typed fixed reference required")
    t, i, w = (v[z] for z in ("record_type", "id", "version"))
    demand(isinstance(t, str) and isinstance(i, str) and bool(i.strip())
           and type(w) is int and w > 0 and (allowed is None or t in allowed), p, "invalid reference kind, identifier or version")
    return t, i, w


def record_sets(data, profile):
    index = set()
    for kind, rows in data["registries"].items():
        demand(kind in COMMON and isinstance(rows, list), "/registries/" + kind, "invalid registry")
        for i, row in enumerate(rows):
            k = key(row, f"/registries/{kind}/{i}", {kind})
            demand(k not in index, f"/registries/{kind}/{i}", "duplicate key")
            index.add(k)
    for kind, rows in data["records"].items():
        demand(kind in profile["required_fields"] and isinstance(rows, list), "/records/" + kind, "invalid record group")
        for i, row in enumerate(rows):
            p = f"/records/{kind}/{i}"
            demand(isinstance(row, dict) and "ref" in row, p + "/ref", "missing identity")
            k = key(row["ref"], p + "/ref", {kind})
            demand(k not in index, p + "/ref", "duplicate key")
            index.add(k)
    return index


def shape(data, profile):
    schemas = profile["required_fields"]
    refs = record_sets(data, profile)
    demand(set(data["records"]) == set(schemas), "/records", "all record groups must be declared")
    all_types = set(schemas) | COMMON

    def obj(v, p, fields):
        demand(isinstance(v, dict), p, "expected object")
        for k, t in fields.items():
            demand(k in v and v[k] is not None, p + "/" + k, "required field missing or null")
            check(t, v[k], p + "/" + k)

    def check(t, v, p):
        if t == "Text":
            demand(isinstance(v, str) and bool(v.strip()), p, "empty or not text")
        elif t == "Bit":
            demand(type(v) is int and v in (0, 1), p, "bit must be integer 0 or 1")
        elif t.startswith(("List<", "Set<", "NonemptyList<")):
            demand(isinstance(v, list), p, "expected array")
            if t.startswith("Nonempty"):
                demand(bool(v), p, "expected nonempty array")
            import json
            if t.startswith("Set"):
                demand(len(v) == len({json.dumps(x, sort_keys=True) for x in v}), p, "duplicate array-set member")
            inner = t[t.index("<") + 1:-1]
            for i, row in enumerate(v):
                check(inner, row, f"{p}/{i}")
        elif t.startswith("Ref<"):
            kinds = t[4:-1]
            allowed = set(schemas) if kinds == "IR" else all_types if kinds == "*" else set(kinds.split("|"))
            demand(key(v, p, allowed) in refs, p, "fixed reference not in declared registry")
        elif t.startswith("RefSlot<"):
            kinds = t[8:-1]
            demand(isinstance(v, dict), p, "missing RefSlot object")
            if v.get("tag") == "Located":
                demand(set(v) == {"tag", "ref"}, p, "invalid Located fields")
                try:
                    obj(v, p, {"ref": "Ref<" + kinds + ">"})
                except ShapeError as err:
                    raise ShapeError(err.path, err.reason, field_path=p) from None
            else:
                demand(v.get("tag") == "Unlocated" and set(v) == {"tag", "expected_type", "reason"}
                       and v.get("expected_type") == kinds, p, "invalid Unlocated encoding")
                check("Text", v["reason"], p + "/reason")
        elif t == "Kind":
            demand(v in profile["value_types"]["Kind"], p, "invalid guarantee kind")
        elif t == "Domain":
            demand(isinstance(v, dict) and bool(v) and all(k.strip() and x is not None for k, x in v.items()),
                   p, "nonempty declared domain required")
        elif t == "TextOrFormal":
            if isinstance(v, str):
                check("Text", v, p)
            else:
                obj(v, p, {"expression": "Text", "environment": "Ref<Environment>"})
        elif t == "Assessment":
            obj(v, p, {"value": "T|F|U", "reason": "Text", "refs": "Set<Ref<*>>"})
            if v["value"] != "U":
                demand(bool(v["refs"]), p + "/refs", "T/F requires grounded reference")
            if "target" in v:
                check("Ref<*>", v["target"], p + "/target")
        elif t == "Binder":
            obj(v, p, {"id": "Text", "type": "Text", "quantifier": "forall|exists|free", "depends_on": "List<Text>"})
        elif t == "Assumption":
            obj(v, p, {"proposition": "TextOrFormal", "binder_ids": "Set<Text>"})
        elif t == "Witness":
            obj(v, p, {"binder": "Text", "depends_on": "Set<Text>", "condition": "Text"})
        elif t == "Measure":
            obj(v, p, {"state": "declared|U|NA"})
            obj(v, p, {"domain": "whole|restricted", "description": "Text"} if v["state"] == "declared" else {"reason": "Text"})
        elif t in {"Ranges", "Anchor"}:
            demand(isinstance(v, dict), p, "range object required")
            if t == "Anchor":
                obj(v, p, {"evidence": "Ref<Evidence>", "kind": "Text"})
            demand(any(k in v for k in ("line_range", "byte_range")), p, "range required")
            for name, lo in (("line_range", 1), ("byte_range", 0)):
                if name in v:
                    pair = v[name]
                    demand(isinstance(pair, list) and len(pair) == 2 and all(type(x) is int for x in pair)
                           and pair[0] >= lo and pair[1] >= pair[0] + (name == "byte_range"),
                           p + "/" + name, "invalid range bounds")
        elif t == "HashOrUnknown":
            if isinstance(v, dict) and v.get("state") == "U":
                obj(v, p, {"reason": "Text"})
            else:
                obj(v, p, {"algorithm": "SHA-256", "target": "Text", "digest": "Text"})
                demand(bool(re.fullmatch("[0-9a-f]{64}", v["digest"])), p + "/digest", "invalid digest")
        elif t == "Acquisition":
            obj(v, p, {"from": "Text", "method": "Text", "timestamp": "TimeOrUnknown", "conversion": "Text"})
        elif t == "Integrity":
            obj(v, p, {"whole": "Assessment", "excerpt": "Assessment"})
        elif t == "Availability":
            obj(v, p, {"state": "acquired|missing|unobtainable", "reason": "Text"})
        elif t == "EnumerationBasis":
            obj(v, p, {"kind": "Kind", "permitted_paths": "Set<Ref<Support>>", "anchors": "NonemptyList<Anchor>"})
        elif t == "Coverage":
            obj(v, p, {"id": "Text", "state": "valid|excluded|unresolved|unassessed", "candidate": "RefSlot<Support>", "basis": "Set<Ref<*>>", "reason": "Text"})
            demand(v["state"] != "excluded" or bool(v["basis"]), p + "/basis", "exclusion basis missing")
            if "source" in v:
                check("RefSlot<Evidence>", v["source"], p + "/source")
        elif t == "Approval":
            obj(v, p, {"state": "approved|unapproved"})
            obj(v, p, {"responsible": "Text", "authorization_id": "Text"} if v["state"] == "approved" else {"reason": "Text"})
        elif t == "TimeOrUnknown":
            if isinstance(v, dict):
                obj(v, p, {"state": "U", "reason": "Text"})
            else:
                demand(isinstance(v, str) and bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", v)), p, "UTC timestamp required")
                try:
                    datetime.fromisoformat(v)
                except ValueError:
                    raise ShapeError(p, "invalid UTC timestamp") from None
        elif t in {"U", "SHA-256"} or "|" in t:
            demand(isinstance(v, str) and v in t.split("|"), p, "outside enumerated domain")
        else:
            raise ShapeError(p, "unsupported type descriptor " + t)

    for kind, rows in data["records"].items():
        for i, v in enumerate(rows):
            p = f"/records/{kind}/{i}"
            obj(v, p, schemas[kind])
            if kind == "Scope":
                seen = set()
                for n, b in enumerate(v["binders"]):
                    demand(b["id"] not in seen and set(b["depends_on"]) <= seen, f"{p}/binders/{n}", "invalid binder order/dependency")
                    seen.add(b["id"])
                for n, b in enumerate(v["assumptions"]):
                    demand(set(b["binder_ids"]) <= seen, f"{p}/assumptions/{n}", "undeclared binder")
                for n, b in enumerate(v["witnesses"]):
                    demand({b["binder"], *b["depends_on"]} <= seen, f"{p}/witnesses/{n}", "undeclared witness binder")
            if kind == "Completeness":
                demand(len({q["id"] for q in v["coverage"]}) == len(v["coverage"]), p + "/coverage", "duplicate coverage id")
            if kind == "Judgment":
                for label in ("E", "A", "M"):
                    demand("target" in v[label], p + "/" + label + "/target", "assessment target missing")
    return len(refs)
