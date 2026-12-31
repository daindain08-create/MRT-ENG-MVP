"""MRT-ENG-MVP v0.1.0. Reference evaluator for frozen synthetic records only."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys

TYPES = {"Claim", "Evidence", "Scope", "Support", "Obligation",
         "Completeness", "Revision", "Judgment"}
STATUS = {"verified": "T", "failed": "F"}


class StructuralFailure(ValueError):
    pass


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def ref(kind, name, version=1):
    return {"record_type": kind, "id": name, "version": version}


def rk(obj, of=None):
    if not isinstance(obj, dict) or set(obj) != {"record_type", "id", "version"}:
        raise StructuralFailure("expected exact typed fixed reference")
    k, i, v = (obj[n] for n in ("record_type", "id", "version"))
    if (not isinstance(k, str) or k not in TYPES or (of and k != of)
            or not isinstance(i, str) or not i or type(v) is not int or v < 1):
        raise StructuralFailure("invalid typed fixed reference")
    return k, i, v


def insert(index, record, kind):
    key = rk(record["ref"], kind)
    if key in index:
        raise StructuralFailure(f"duplicate {key}")
    index[key] = record


def lookup(index, key):
    if key not in index:
        raise StructuralFailure(f"unresolved fixed reference {key}")
    return index[key]


def extract_scope(e):
    # The only admitted text grammar is the OP45 synthetic inspection slip.
    body = e.get("body")
    m = re.fullmatch(r"自作点検票 ([^/\s]+)/([^/\s]+)/([^/\s]+) ([^\s]+)", body or "")
    if not m:
        return None
    edition, coordinate, phase, slots = m.groups()
    return {"edition": edition, "coordinate": coordinate, "phase": phase,
            "slots": slots.split(",")}


def tagged_slot(obj, expected):
    if not isinstance(obj, dict):
        raise StructuralFailure("missing typed reference slot")
    if obj.get("tag") == "Unlocated":
        reason = obj.get("description")
        if not isinstance(reason, str) or not reason or set(obj) != {"tag", "description"}:
            raise StructuralFailure("malformed Unlocated")
        return {"tag": "Unlocated", "expected_type": expected, "reason": reason}
    if obj.get("tag") == "Located" and set(obj) == {"tag", "ref"}:
        rk(obj["ref"], expected)
        return deepcopy(obj)
    raise StructuralFailure("unexpected RefSlot tag")


def declared_change(before, after):
    prior = {(k, i): v for (k, i, _), v in before.items()}
    cur = {(k, i): v for (k, i, _), v in after.items()}
    if len(prior) != len(before) or len(cur) != len(after):
        raise StructuralFailure("multiple current editions of one entity")
    if prior.keys() - cur.keys():
        raise StructuralFailure("record deletion outside synthetic contract")
    return {rk(e["ref"]) for identity, e in cur.items() if prior.get(identity) != e}


def check_change(proposal, expected, current):
    try:
        if not isinstance(proposal, list):
            raise StructuralFailure("changed_ids is not an array encoding a set")
        keys = [rk(r) for r in proposal]
        if len(keys) != len(set(keys)):
            raise StructuralFailure("duplicate changed_ids")
        for k in keys:
            lookup(current, k)
        if set(keys) != expected:
            raise StructuralFailure("changed_ids not equal to the reference input delta")
    except StructuralFailure as ex:
        return {"status": "FAIL", "reason": str(ex)}
    return {"status": "ACCEPTED"}


class Evaluation:
    def __init__(self, case, state, evidence, history, rules, file_hash):
        self.case, self.state, self.evidence, self.history = case, state, evidence, history
        self.rules, self.file_hash = rules, file_hash
        self.claims, self.edges, self.obligations = {}, {}, {}
        for group, index, kind in (("claims", self.claims, "Claim"),
                                   ("supports", self.edges, "Support"),
                                   ("obligations", self.obligations, "Obligation")):
            for rec in case[group]:
                insert(index, rec, kind)
        self.by_target = {k: [] for k in self.claims}
        self.active, self.results, self.paths, self.obligation_ir = set(), {}, {}, {}
        self.scope = {k: ref("Scope", c["ref"]["id"]) for k, c in self.claims.items()}
        for k, e in self.edges.items():
            target = rk(e["target"], "Claim")
            lookup(self.claims, target)
            self.by_target[target].append(k)
            if e["rule"] not in {"direct", "map"} or e["rule"] not in rules:
                raise StructuralFailure("unknown permitted rule")
            for r in e["requires"]:
                q = rk(r)
                if q[0] == "Claim":
                    lookup(self.claims, q)
                elif q[0] == "Evidence":
                    lookup(self.history, q)
                else:
                    raise StructuralFailure("unsupported required record type")
            for r in e.get("obligations", []):
                lookup(self.obligations, rk(r, "Obligation"))
        self.header = state.get("coverage") or None
        self.upstream = (self.header or {}).get("upstream")
        self.target = rk(case["target"], "Claim")
        lookup(self.claims, self.target)

    def evidence_state(self, k):
        if k not in self.evidence:
            s = self.state.get("supersedes")
            if s and rk(s["prior"], "Evidence") == k:
                new = lookup(self.evidence, rk(s["ref"], "Evidence"))
                if STATUS.get(new["integrity"]) == "F":
                    return "F", "adopted_excerpt_invalidated"
                return "U", "historical_only"
            return "U", "not_current"
        status = STATUS.get(self.evidence[k].get("integrity"), "U")
        return status, {"T": "current_attested", "F": "adopted_excerpt_invalidated",
                        "U": "integrity_unconfirmed"}[status]

    def fit(self, edge, target):
        # Resolve the specified content without rebinding to a newer edition.
        records = [lookup(self.history, rk(r)) for r in edge["requires"]
                   if rk(r)[0] == "Evidence"]
        if not records:
            return "U", "no_supported_source_shape"
        if len(records) != 1:
            return "U", "multiple_source_composition_outside_mvp"
        evidence = records[0]
        supplied, need = extract_scope(evidence), target["scope"]
        if supplied is None or any(k not in need for k in
                                   ("edition", "coordinate", "phase", "slots", "quantifier", "guarantee")):
            return "U", "unconfirmed_scope"
        if any(supplied[k] != evidence["scope"].get(k) for k in supplied):
            return "U", "annotation_and_text_disagree"
        if evidence["scope"].get("guarantee") != need["guarantee"]:
            return "F", "guarantee_mismatch"
        if any(supplied[k] != need[k] for k in ("edition", "coordinate", "phase")):
            return "F", "scope_mismatch"
        if need["quantifier"] != "all" or evidence["scope"].get("quantifier") != "all":
            return "U", "quantifier_outside_mvp"
        if set(need["slots"]).issubset(supplied["slots"]):
            return "T", "direct_inclusion"
        if edge["rule"] == "map":
            return "U", "mapping_not_established"
        return "F", "direct_scope_not_covering_required_slots"

    def obligation(self, k, target, origin):
        o = lookup(self.obligations, k)
        slot = tagged_slot(o["evidence"], "Evidence")
        if slot["tag"] == "Located":
            lookup(self.history, rk(slot["ref"], "Evidence"))
        # A supplied evidence reference alone proves no bridge.
        self.obligation_ir[k] = {"ref": o["ref"], "required_claim": None,
            "required_scope": self.scope[target], "origin": self.edges[origin]["ref"],
            "condition": o["needed"], "discharge_status": "U", "basis": slot,
            "reopen_condition": "review if a matching justified discharge is supplied",
            "missing": ["separately identified required Claim"]}
        return "U"

    def support(self, k, target):
        edge = self.edges[k]
        fit, why = self.fit(edge, self.claims[target])
        deps, denied, pending = [], [], []
        evidence_statuses = []
        for r in edge["requires"]:
            q = rk(r)
            if q[0] == "Evidence":
                value, reason = self.evidence_state(q)
                evidence_statuses.append(value)
            else:
                parent = self.claim(q)
                value = "T" if parent["V"] else "F" if parent["Q"] else "U"
                reason = {"T": "current_claim_supported", "F": "required_claim_no_current_support_in_scope",
                          "U": "required_claim_unresolved"}[value]
            deps.append({"ref": r, "state": value, "reason": reason})
            if value == "F":
                denied.append(reason)
            elif value == "U":
                pending.append(reason)
        obligations = edge.get("obligations", [])
        for r in obligations:
            if self.obligation(rk(r, "Obligation"), target, k) != "T":
                pending.append("obligation_open")
        if fit == "F":
            denied.append(why)
        elif fit == "U":
            pending.append(why)
        if not edge["requires"]:
            pending.append("grounding_not_supplied")
        path = ("excluded" if denied else "unresolved" if pending else "valid")
        result = {"ref": edge["ref"], "target": edge["target"], "inputs":
                  [r for r in edge["requires"] if rk(r)[0] == "Claim"],
                  "rule": {"id": edge["rule"], "version": self.state_rules()},
                  "fit": fit, "fit_reason": why, "evidence_validity":
                  ("F" if "F" in evidence_statuses else "T" if evidence_statuses and
                   set(evidence_statuses) == {"T"} else "U"),
                  "path_state": path, "exclusion_reasons": denied,
                  "open_reasons": pending, "dependencies": deps, "obligations": obligations}
        self.paths[k] = result
        return result

    def state_rules(self):
        return self.case["rules_version"]

    def claim(self, k):
        if k in self.results:
            return self.results[k]
        if k in self.active:
            raise StructuralFailure("cycle in required evaluation dependencies")
        self.active.add(k)
        paths = [self.support(p, k) for p in self.by_target[k]]
        declared = self.header if k == self.target else self.upstream
        valid, coverage, responsibilities = [], [], []
        for p in paths:
            if p["path_state"] == "valid":
                valid.append(p["ref"])
            if p["path_state"] == "unresolved":
                responsibilities.extend(p["obligations"])
            coverage.append({"candidate": {"tag": "Located", "ref": p["ref"]},
                "state": p["path_state"], "reasons": p["exclusion_reasons"] or p["open_reasons"]})
        areas = (declared or {}).get("unassessed", [])
        for area in areas:
            coverage.append({"id": area["id"], "candidate": tagged_slot(area["locator"], "Support"),
                             "state": "unassessed"})
        added = self.state.get("new_area") if k == self.target else None
        if added:
            lookup(self.evidence, rk(added["source"], "Evidence"))
            coverage.append({"id": added["id"], "source": added["source"], "state": "unassessed"})
        enumeration = "no_current_completeness_basis"
        if declared:
            basis = rk(declared["enumeration_evidence"], "Evidence")
            lookup(self.history, basis)
            listed = [rk(x, "Support") for x in declared["listed"]]
            for p in listed:
                if rk(lookup(self.edges, p)["target"], "Claim") != k:
                    raise StructuralFailure("coverage candidate target mismatch")
            if len(listed) != len(set(listed)):
                raise StructuralFailure("duplicate coverage candidate")
            header = self.header
            if not header or header["corpus_version"] != self.state["corpus_version"] or header["rules_version"] != self.state_rules():
                enumeration = "coverage_key_mismatch"
            elif self.evidence_state(basis)[0] != "T":
                enumeration = "enumeration_basis_not_valid"
            elif set(listed) != set(self.by_target[k]):
                enumeration = "enumeration_does_not_cover_declared_candidates"
            else:
                enumeration = "attested_for_declared_universe_only"
        q = int(enumeration == "attested_for_declared_universe_only" and all(
            row["state"] in {"valid", "excluded"} for row in coverage))
        v = int(bool(valid))
        axes = ("RETAIN", "EXISTS") if v else (
            "REVIEW_REQUIRED", "NONE_IN_SCOPE" if q else "UNKNOWN")
        sid = self.state["snapshot_id"]
        c_ref = ref("Completeness", f"{sid}:{k[1]}", self.state["version"])
        result = {"V": v, "Q": q, "valid": valid, "coverage": coverage,
                  "unresolved": sorted({rk(x) for x in responsibilities}),
                  "completeness": {"ref": c_ref, "target": self.claims[k]["ref"],
                        "scope": self.scope[k], "corpus_version": self.state["corpus_version"],
                        "rules_version": self.state_rules(), "enumeration": enumeration,
                        "basis": (declared or {}).get("enumeration_evidence"),
                        "validity": "T" if q else "U", "coverage": coverage}}
        result["judgment"] = {"ref": ref("Judgment", f"{sid}:{k[1]}", self.state["version"]),
            "target": self.claims[k]["ref"], "snapshot": [sid, self.state["version"]],
            "axes": axes, "V": v, "Q": q, "valid_paths": valid,
            "unresolved": [ref(*r) for r in result["unresolved"]],
            "completeness_ref": {"tag": "Located", "ref": c_ref},
            "E_A_M": {"E": "U", "A": "U", "M": "U",
                      "reason": "candidate-level traces supplied; no separate E/A/M adjudication"},
            "reasons": [enumeration]}
        self.active.remove(k)
        self.results[k] = result
        return result

    def evaluate(self, revision=None):
        for k in self.claims:
            self.claim(k)
        x = self.results[self.target]
        return {"comparison_key": {"snapshot_id": self.state["snapshot_id"],
                  "snapshot_version": self.state["version"], "target": self.case["target"],
                  "scope": self.claims[self.target]["scope"], "guarantee": self.case["guarantee"],
                  "corpus_version": self.state["corpus_version"], "rules_version": self.state_rules()},
                "judgment": x["judgment"], "IR": {
                "Claim": [{**c, "scope_ref": self.scope[k], "proposition":
                            "all listed slots were recorded in the declared scope",
                            "kind": "record-attestation"} for k, c in self.claims.items()],
                "Evidence": [{**e, "excerpt_sha256": sha(e["body"].encode("utf-8")),
                              "input_packet_sha256": self.file_hash,
                              "extracted": extract_scope(e),
                              "acquisition": "OP45 frozen synthetic packet; original external source N/A",
                              "integrity_limit": "supplied claim about adoption; not proof of source identity"}
                              for e in self.evidence.values()],
                "Scope": [{"ref": self.scope[k], **c["scope"],
                           "anchors": [{"ref": r, "position": lookup(self.history, rk(r))["anchor"],
                                        "kind": "synthetic textual field"}
                                       for p in self.by_target[k]
                                       for r in self.edges[p]["requires"] if rk(r)[0] == "Evidence"],
                           "assumptions": [], "witnesses": [], "measure": "N/A: finite record slots"}
                          for k, c in self.claims.items()],
                "Support": list(self.paths.values()), "Obligation": list(self.obligation_ir.values()),
                "Completeness": [v["completeness"] for v in self.results.values()],
                "Revision": [revision] if revision else [],
                "Judgment": [v["judgment"] for v in self.results.values()]},
                "lint_limits": ["L01 external source/raw-range verification NOT_CHECKED",
                                "L02 full formal IR field audit NOT_CHECKED; synthetic projection only",
                                "semantic alignment, genuine coverage, and mathematical validity NOT_CHECKED"]}


def evidence_index(snapshot):
    index = {}
    for ev in snapshot["evidence"]:
        insert(index, ev, "Evidence")
    return index


def evaluate_pair(case, rules, file_hash):
    old, new = case["X0"], case["X1"]
    u, w = evidence_index(old), evidence_index(new)
    archive = dict(u)
    for k, value in w.items():
        if k in archive and archive[k] != value:
            raise StructuralFailure(f"content changed at existing fixed key {k}")
        archive[k] = value
    if "prior_coverage" in new:
        if rk(new["prior_coverage"], "Completeness") != rk(old["coverage"]["ref"], "Completeness"):
            raise StructuralFailure("old completeness fixed reference mismatch")
    rev = new["revision"]
    rk(rev["ref"], "Revision")
    if rev["old"] != [old["snapshot_id"], old["version"]] or rev["new"] != [new["snapshot_id"], new["version"]]:
        raise StructuralFailure("revision snapshot mismatch")
    expected = declared_change(u, w)
    change = check_change(rev["changed_ids"], expected, w)
    if change["status"] != "ACCEPTED":
        raise StructuralFailure(change["reason"])
    if "supersedes" in new:
        rs = new["supersedes"]
        p, n = rk(rs["prior"], "Evidence"), rk(rs["ref"], "Evidence")
        lookup(u, p)
        lookup(w, n)
        if p[:2] != n[:2] or n[2] <= p[2] or p in w or n not in expected:
            raise StructuralFailure("invalid explicit successor relation")
    original = canonical(old)
    old_result = Evaluation(case, old, u, u, rules, file_hash).evaluate()
    old_ir = canonical(old_result)
    evaluated = Evaluation(case, new, w, archive, rules, file_hash).evaluate(rev)
    old_recomputed = Evaluation(case, old, u, u, rules, file_hash).evaluate()
    old_comparison = {"snapshot_equal": original == canonical(old),
                      "IR_and_judgment_equal": old_ir == canonical(old_recomputed),
                      "archive_content_equal": all(archive[k] == e for k, e in u.items()),
                      "archive_keys": [e["ref"] for e in u.values()],
                      "historical_projection_sha256": sha(old_ir)}
    prev_status = {rk(p["ref"]): p["path_state"] for p in old_result["IR"]["Support"]}
    changed_paths = [p["ref"] for p in evaluated["IR"]["Support"]
                     if prev_status.get(rk(p["ref"])) == "valid" and p["path_state"] != "valid"]
    prev_claim = {rk(p["target"]): p["V"] for p in old_result["IR"]["Judgment"]}
    upstream_lost = [p["target"] for p in evaluated["IR"]["Judgment"]
                     if p["target"] != case["target"] and prev_claim.get(rk(p["target"])) and not p["V"]]
    independent = [p["ref"] for p in evaluated["IR"]["Support"] if
                   prev_status.get(rk(p["ref"])) == p["path_state"] == "valid"]
    out = {"fixture_id": case["fixture_id"], "X0": old_result, "X1": evaluated,
           "change_check": change, "typed_delta": [ref(*r) for r in sorted(expected)],
           "invalidation": {"paths": changed_paths, "upstream_claims": upstream_lost,
                            "surviving_paths": independent,
                            "historical_completeness_not_reused":
                            old["corpus_version"] != new["corpus_version"] and not new.get("coverage")},
           "historical_readback": old_comparison, "status": "OBSERVED"}
    if not all(old_comparison[k] for k in ("snapshot_equal", "IR_and_judgment_equal", "archive_content_equal")):
        out["status"] = "FAIL"
    return out, expected, w


def lint_trace(candidate, observed):
    fields = ("fit", "evidence_validity", "path_state")
    diffs = [k for k in fields if candidate.get(k) != observed.get(k)]
    return {"status": "FAIL" if diffs else "ACCEPTED", "mismatched_fields": diffs}


def check_controls(packet, registry):
    output = []
    for control in packet["f41"]:
        row = {"fixture_id": control["fixture_id"], "cases": []}
        for name in control["base_cases"]:
            pair = registry.get(name)
            if pair is None:
                row["cases"].append({"base": name, "status": "NOT_CHECKED"})
                continue
            result, delta, current = pair
            if "changed_ids_inputs" in control:
                row["cases"].append({"base": name, "observations": {
                    label: check_change(data, delta, current)
                    for label, data in control["changed_ids_inputs"].items()}})
            else:
                traces = []
                for p in result["X1"]["IR"]["Support"]:
                    # Inject a single erroneous field, not a new fixture evaluation.
                    traces.append({"ref": p["ref"], "observed": {k: p[k] for k in
                                   ("fit", "evidence_validity", "path_state")},
                                   "unmodified": lint_trace(p, p),
                                   "fit_replaced": lint_trace({**p, "fit": "F" if p["fit"] != "F" else "U"}, p),
                                   "state_replaced": lint_trace({**p, "path_state":
                                       "valid" if p["path_state"] != "valid" else "excluded"}, p)})
                row["cases"].append({"base": name, "traces": traces})
        output.append(row)
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    packet = json.loads(raw)
    index, results, errors = {}, [], 0
    for case in packet["cases"]:
        try:
            tag = case["fixture_id"]  # reporting/lookup only
            if tag in index:
                raise StructuralFailure("duplicate fixture identifier")
            result = evaluate_pair(case, packet["rules"], sha(raw))
            index[tag] = result
            results.append(result[0])
            errors += int(result[0]["status"] == "FAIL")
        except (StructuralFailure, KeyError, TypeError, AttributeError) as ex:
            errors += 1
            results.append({"fixture_id": case.get("fixture_id"),
                            "status": "FAIL", "diagnostic": str(ex)})
    output = {"version": "0.1.0", "runtime": sys.version.split()[0], "input_sha256": sha(raw),
              "kind": "unscored engineering observations", "results": results,
              "controls": check_controls(packet, index),
              "acceptance": "NOT_ADJUDICATED", "key_read": False}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
