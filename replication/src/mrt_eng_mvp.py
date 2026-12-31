"""OP49 single-pass launcher. Each result is independently checkable, never scored here."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prior_engine as core
from l02 import ShapeError, demand, key, shape
from fixed_registry import (Conflict, cross_snapshot_projection, observed_views,
                            pre_evaluation_register, registry_control)

R = core.ref
TYPES = sorted(core.TYPES)


def slot(value):
    return {"tag": "Located", "ref": value}


def unseen(kind, reason):
    return {"tag": "Unlocated", "expected_type": kind, "reason": reason}


def unknown(reason):
    return {"state": "U", "reason": reason}


def assessment(value, reason, refs=(), target=None):
    x = {"value": value, "reason": reason, "refs": unique(refs)}
    if target is not None:
        x["target"] = target
    return x


def unique(items):
    index = {tuple(key(r, "/internal/ref")): r for r in items}
    return [index[k] for k in sorted(index)]


class FixedRequirementEvaluation(core.Evaluation):
    def __init__(self, case, *args):
        super().__init__(case, *args)
        for identity, row in self.claims.items():
            if "scope_id" in row:
                self.scope[identity] = row["scope_id"]

    def obligation(self, k, target, origin):
        declared = self.obligations[k]
        state = super().obligation(k, target, origin)
        row = self.obligation_ir[k]
        row["required_claim"] = declared["required_claim"]
        row["required_scope"] = declared["required_scope"]
        row["missing"] = []
        return state


core.Evaluation = FixedRequirementEvaluation


def pre_projection(case):
    claims = {key(x["ref"], "/claims/ref", {"Claim"}): x for x in case["claims"]}
    scopes = {key(x["ref"], "/scopes/ref", {"Scope"}): x for x in case.get("scopes", [])}
    paths = {key(x["ref"], "/supports/ref", {"Support"}): x for x in case["supports"]}
    for i, o in enumerate(case["obligations"]):
        p = f"/obligations/{i}"
        for k, kind, registry in (("required_claim", "Claim", claims),
                                   ("required_scope", "Scope", scopes), ("origin", "Support", paths)):
            demand(k in o and o[k] is not None, p + "/" + k, "required field missing or null")
            demand(key(o[k], p + "/" + k, {kind}) in registry, p + "/" + k, "unresolved fixed reference")
        c = claims[key(o["required_claim"], p + "/required_claim")]
        demand(c.get("scope_id") == o["required_scope"], p + "/required_scope", "required Claim scope mismatch")
        # The frozen input supplies only an unresolved obligation, not a verified discharge procedure.
        status = o.get("discharge_status", {})
        demand(status.get("value") == "U" and isinstance(status.get("reason"), str)
               and not o.get("discharge_basis"), p + "/discharge_status",
               "resolved discharge not supported by this synthetic projection")
        s = o.get("evidence_slot", {})
        demand(s.get("tag") == "Unlocated" and s.get("expected_type") == "Evidence"
               and set(s) == {"tag", "expected_type", "reason"} and bool(s["reason"]),
               p + "/evidence_slot", "invalid absence encoding")


def project(case, result, snapshot, prior, packet_hash):
    raw = result["IR"]
    book = {t: [] for t in TYPES}
    snap = R("Snapshot", snapshot["snapshot_id"], snapshot["version"])
    historical = R("Snapshot", prior["snapshot_id"], prior["version"])
    source = R("Source", "MRT-ENG-INPUT-v2", 2)
    rules = unique(R("Rule", s["rule"]["id"], 1) for s in raw["Support"])
    registry = {"Source": [source], "Rule": rules, "Snapshot": unique([snap, historical]), "Environment": []}
    qtarget = case["target"]
    input_claims = {key(c["ref"], "/claims/ref"): c for c in case["claims"]}
    named_scopes = {key(s["ref"], "/scopes/ref"): s for s in case.get("scopes", [])}
    obligations = {key(o["ref"], "/obligations/ref"): o for o in case["obligations"]}
    historical_evidence = {key(e["ref"], "/evidence/ref"): e for e in prior["evidence"]}
    current_evidence = {key(e["ref"], "/evidence/ref"): e for e in snapshot["evidence"]}
    bundle = {**historical_evidence, **current_evidence}
    anchor_by_ref = {}
    for k, row in sorted(bundle.items()):
        er = row["ref"]
        content = row["body"].encode("utf-8")
        anchor_by_ref[k] = {"evidence": er, "line_range": [1, 1],
                             "kind": "line within declared synthetic inline body"}
        status = core.STATUS.get(row["integrity"], "U")
        book["Evidence"].append({"ref": er, "source_version": source,
            "path": "MRT-ENG-INPUT-v2.json#" + row["anchor"],
            "ranges": {"line_range": [1, 1]},
            "raw_hash": {"algorithm": "SHA-256", "target": "entire frozen input packet", "digest": packet_hash},
            "snippet_hash": {"algorithm": "SHA-256", "target": "declared inline body UTF-8 bytes", "digest": core.sha(content)},
            "acquisition": {"from": "OP48 frozen input", "method": "declared synthetic inline record",
                            "timestamp": unknown("no distinct source acquisition time"),
                            "conversion": "UTF-8 encoding of JSON string without added LF"},
            "integrity": {"whole": assessment("T", "fixed packet hash checked at the launcher", [source]),
                          "excerpt": assessment(status, "adoption-integrity status supplied by fixture", [er])},
            "availability": {"state": "acquired", "reason": "present in frozen synthetic packet"}})

    def anchor(er):
        return deepcopy(anchor_by_ref[key(er, "/evidence/anchor", {"Evidence"})])

    for item in raw["Claim"]:
        identity = key(item["ref"], "/ir/claim")
        original = input_claims[identity]
        scope_ref = item["scope_ref"]
        s_key = key(scope_ref, "/ir/scope")
        is_declared_requirement = s_key in named_scopes
        if is_declared_requirement:
            scope = deepcopy(named_scopes[s_key])
            proposition = original["proposition"]
        else:
            domain = item["scope"]
            required = ("edition", "phase", "coordinate", "slots", "quantifier", "guarantee")
            demand(all(k in domain for k in required), "/scope/domain", "declared record scope incomplete")
            demand(domain["quantifier"] in ("all",), "/scope/quantifier", "outside synthetic scope subset")
            proposition = f"Each declared slot has an internal inspection record in {domain['edition']} / {domain['coordinate']} / {domain['phase']}."
            links = unique(d["ref"] for p in raw["Support"] if p["target"] == item["ref"]
                            for d in p["dependencies"] if d["ref"]["record_type"] == "Evidence")
            scope = {"ref": scope_ref,
                     "binders": [{"id": "slot", "type": "declared item identifier", "quantifier": "forall", "depends_on": []}],
                     "assumptions": [], "domain": domain, "coordinates": domain["coordinate"],
                     "measure": {"state": "NA", "reason": "finite record matching, not a measure statement"},
                     "witnesses": [], "property": proposition, "anchors": [anchor(r) for r in links]}
        book["Scope"].append(scope)
        book["Claim"].append({"ref": item["ref"], "proposition": proposition,
                              "scope_id": scope_ref, "kind": original.get("kind", "record_attestation"),
                              "declaration_basis": original.get("source_locator", {
                                  "source": source, "context": "frozen fixture claims declaration; no proof asserted"})})

    for item in raw["Support"]:
        deps = unique([d["ref"] for d in item["dependencies"]] + item["obligations"])
        book["Support"].append({"ref": item["ref"], "inputs": item["inputs"],
             "target": item["target"], "rule": R("Rule", item["rule"]["id"], 1),
             "obligation_ids": item["obligations"],
             "applicability": assessment("U", "no fixed applicability declaration; view records the assessment"),
             "dependency_ids": deps})
    for item in raw["Obligation"]:
        declared = obligations[key(item["ref"], "/ir/obligation")]
        book["Obligation"].append({"ref": item["ref"], "origin": declared["origin"],
             "required_claim": declared["required_claim"], "required_scope": declared["required_scope"],
             "discharge_status": declared["discharge_status"], "evidence_ids": [],
             "discharge_basis": declared["discharge_basis"], "reopen_condition": item["reopen_condition"]})
    result_c = raw["Completeness"]
    emitted_completeness = set()
    # Only adopted target and its upstream derivation units receive a candidate judgment.
    # A requirement Claim is never treated as adopted.
    evaluated_targets = [qtarget] + [p["target"] for p in raw["Support"]]
    for c in result_c:
        if c["target"] not in evaluated_targets:
            continue
        rows, allowed = [], []
        for entry in c["coverage"]:
            path = entry.get("candidate")
            if path and path["tag"] == "Located":
                pres = next(p for p in raw["Support"] if p["ref"] == path["ref"])
                allowed.append(path["ref"])
                rows.append({"id": path["ref"]["id"], "state": entry["state"],
                             "candidate": path, "reason": "; ".join(entry["reasons"]) or "current path conditions resolved",
                             "basis": unique([d["ref"] for d in pres["dependencies"]] + [pres["ref"]])})
            else:
                x = {"id": entry["id"], "state": "unassessed",
                     "candidate": path or unseen("Support", "new corpus area has no fixed candidate"),
                     "basis": [], "reason": "coverage area remains unassessed"}
                if "source" in entry:
                    x["source"] = slot(entry["source"])
                rows.append(x)
        base = c.get("basis")
        added = snapshot.get("new_area")
        loc = base or (added or {}).get("source")
        demand(loc is not None, "/completeness/anchor", "neither completeness nor coverage boundary anchor supplied")
        a = anchor(loc)
        if not base:
            a["kind"] = "new coverage boundary; not enumeration evidence"
        book["Completeness"].append({"ref": c["ref"], "target": c["target"], "scope": c["scope"],
             "corpus_version": c["corpus_version"], "rules_version": c["rules_version"],
             "enumeration_basis": {"kind": "record_attestation", "permitted_paths": unique(allowed), "anchors": [a]},
             "coverage": rows, "validity": assessment(c["validity"], c["enumeration"], [base] if base else []),
             "anchor": a})
        emitted_completeness.add(key(c["ref"], "/ir/completeness"))
    for old in raw["Revision"]:
        book["Revision"].append({"ref": old["ref"], "old_revision_id": historical,
             "new_revision_id": snap, "changed_ids": old["changed_ids"], "reason": old["reason"],
             "relation": "invalidation" if "supersedes" in snapshot else "correction",
             "approval": {"state": "unapproved", "reason": "synthetic revision event, not a real authorization"},
             "timestamp": unknown("fixture does not declare a historical UTC time")})
    for j in raw["Judgment"]:
        if j["target"] not in evaluated_targets:
            continue
        demand(key(j["completeness_ref"]["ref"], "/ir/judgment/completeness") in emitted_completeness,
               "/ir/judgment/completeness", "no emitted completeness")
        book["Judgment"].append({"ref": j["ref"], "target": j["target"], "snapshot": snap,
             "E": assessment("U", "no distinct abstract E classification authorized", target=j["target"]),
             "A": assessment("U", "use path-level fit and reasons; no merged A classification", target=j["target"]),
             "M": assessment("U", "mathematical validity outside this evaluation", target=j["target"]),
             "decision": j["axes"][0], "support_knowledge": j["axes"][1],
             "V": j["V"], "Q": j["Q"], "valid_paths": j["valid_paths"],
             "unresolved": j["unresolved"], "completeness_ref": j["completeness_ref"], "reasons": j["reasons"]})
    return {"registries": registry, "records": book, "current_evidence": [e["ref"] for e in snapshot["evidence"]],
            "historical_evidence": [e["ref"] for k, e in historical_evidence.items() if k not in current_evidence]}


def patch_document(base, modifications):
    out = deepcopy(base)
    for edit in modifications:
        steps = edit["path"].split("/")[1:]
        node = out
        for step in steps[:-1]:
            node = node[int(step)] if isinstance(node, list) else node[step]
        leaf = int(steps[-1]) if isinstance(node, list) else steps[-1]
        if edit["op"] == "remove":
            del node[leaf]
        elif edit["op"] == "replace":
            node[leaf] = deepcopy(edit["value"])
        else:
            raise ValueError("unsupported fixture patch")
    return out


def diagnose(error):
    if isinstance(error, ShapeError):
        extra = error.details if isinstance(error, Conflict) else {}
        return {"field_path": error.field_path, "cause_path": error.path, "reason": error.reason, **extra}
    return {"field_path": "/", "cause_path": "/", "reason": str(error)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    ap.add_argument("legacy_input", type=Path)
    ap.add_argument("overlay", type=Path)
    args = ap.parse_args()
    overlay_bytes = args.overlay.read_bytes()
    overlay = json.loads(overlay_bytes)
    raw = args.input.read_bytes()
    packet, file_hash = json.loads(raw), core.sha(raw)
    data = packet["l02"]
    prior_bytes = args.legacy_input.read_bytes()
    demand(core.sha(prior_bytes) == data["legacy_control"]["fixture_packet"], "/legacy_input", "input hash mismatch")
    pinned = {v["name"]: v["sha256"] for v in overlay["baseline_inputs"]}
    for name, contents in ((args.input.name, raw), (args.legacy_input.name, prior_bytes)):
        demand(pinned.get(name) == core.sha(contents), "/baseline_inputs", "overlay base hash mismatch")
    profile = data["profile"]
    registry, observations, controls = {}, [], []
    for case in packet["cases"]:
        item = {"fixture_id": case["fixture_id"], "formal_judgment_emitted": False}
        try:
            pre_projection(case)
            pre_evaluation_register(case)
            result, delta, active = core.evaluate_pair(case, packet["rules"], file_hash)
            old = project(case, result["X0"], case["X0"], case["X0"], file_hash)
            new = project(case, result["X1"], case["X1"], case["X0"], file_hash)
            counts = [shape(old, profile), shape(new, profile)]
            v0 = observed_views(old, result["X0"], case["X0"])
            v1 = observed_views(new, result["X1"], case["X1"])
            registered = cross_snapshot_projection(old, new, v0, v1)
            # Raw v0.1.1 mixed IR is not a published fixed record in v0.1.2.
            trace = deepcopy(result)
            del trace["X0"]["IR"]
            del trace["X1"]["IR"]
            demand(result["status"] == "OBSERVED", "/historical_readback", "archive or historical judgment mismatch")
            item.update({"status": "OBSERVED", "formal_judgment_emitted": True,
                 "L02": {"fixed_keys_by_snapshot": counts},
                 "normalized_IR": {"X0": old, "X1": new},
                 "fixed_registration": registered,
                 "evaluation_views": {"X0": v0, "X1": v1},
                 "evaluation_trace": trace})
            registry[case["fixture_id"]] = (result, delta, active)
        except (ShapeError, core.StructuralFailure, KeyError, TypeError, AttributeError) as e:
            item.update({"status": "FAIL", "diagnostic": diagnose(e)})
        observations.append(item)
    for unit in data["variants"]:
        out = {"id": unit["id"], "formal_judgment_emitted": False}
        try:
            count = shape(patch_document(data["example"], unit["patch"]), profile)
            out.update({"structural": "ACCEPTED", "fixed_keys": count,
                        "note": "structural specimen, never a computed Judgment"})
        except (ShapeError, KeyError, TypeError) as e:
            out.update({"structural": "FAIL", "diagnostic": diagnose(e)})
        controls.append(out)
    legacy = next(c for c in json.loads(prior_bytes)["cases"] if c["fixture_id"] == data["legacy_control"]["case_id"])
    out = {"id": "L02-LEGACY-" + legacy["fixture_id"], "formal_judgment_emitted": False}
    try:
        pre_projection(legacy)
        out["structural"] = "ACCEPTED"
    except (ShapeError, KeyError, TypeError) as e:
        out.update({"structural": "FAIL", "diagnostic": diagnose(e)})
    controls.append(out)
    base = {k: v for k, v in overlay["controls"].items() if k != "variants"}
    registry_controls = []
    for variant in overlay["controls"]["variants"]:
        try:
            outcome = registry_control(patch_document(base, variant["patch"]))
        except (ShapeError, KeyError, TypeError) as ex:
            outcome = {"status": "FAIL", "formal_judgment_emitted": False, "diagnostic": diagnose(ex)}
        registry_controls.append({"id": variant["id"], **outcome})
    print(json.dumps({"version": "0.1.2", "input_sha256": file_hash,
        "overlay_sha256": core.sha(overlay_bytes), "runtime": sys.version.split()[0],
        "kind": "unscored engineering observations", "acceptance": "NOT_ADJUDICATED",
        "results": observations, "F41": core.check_controls(packet, registry), "L02_controls": controls,
        "registry_controls": registry_controls,
        "limits": ["synthetic static extraction only", "L02 structure, not evidence or mathematical validity",
                   "additional unsupported declarations are not promoted to evidence of fulfillment",
                   "D/F41 acceptance relative to independently retained keys, never loaded by this process"]},
        ensure_ascii=False, indent=2))
    return int(any(x["status"] == "FAIL" for x in observations))


if __name__ == "__main__":
    raise SystemExit(main())
