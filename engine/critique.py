"""S4 critic panel. A cluster is refuted only when every critic returns
`refute`; a refused or failed critic is `unavailable`, which is not a refute.
The critics are asked one after another and a cluster leaves the panel at the first
verdict that is not `refute` (run.yaml `critics.mode`)."""

from __future__ import annotations

import json

from . import calls, find, ledger, prompts, schema
from .calls import CallSpec
from .merge import card


def run(conn, cfg, run_dir, args: dict) -> dict:
    run = ledger.run(conn)
    seats = cfg.seats("critic")
    system_t, user_t, version = prompts.load("critic.md")
    system = prompts.fill(system_t, {"schema": json.dumps(schema.CRITIC, indent=1)})
    clusters = conn.execute(
        "SELECT k.*, c.unit_id, c.title, c.invariant, c.violation, c.locations_json, c.trigger,"
        " c.class AS cclass, u.sensitive, u.sha256 FROM clusters k"
        " JOIN candidates c ON c.candidate_id = k.representative_candidate_id"
        " JOIN units u ON u.unit_id = c.unit_id WHERE k.state = 'merged' ORDER BY k.cluster_id").fetchall()
    units = {u["unit_id"]: u for u in conn.execute("SELECT * FROM units")}

    def spec_for(k, seat):
        def messages(k=k):
            text, context = find.unit_text(run["repo_path"], units[k["unit_id"]])
            claim = card({**dict(k), "class": k["cclass"]})
            return system, prompts.fill(user_t, {"claim": claim, "unit": text, "context": context})
        skip = None
        if seat.get("non_sensitive_only") and k["sensitive"]:
            skip = "seat is non_sensitive_only and the unit is sensitive"
        return CallSpec(
            role="critic", seat=seat, prompt_version=version, messages=messages,
            subject_hash=f"{k['cluster_id']}|{k['sha256']}", unit_id=k["unit_id"], lens=k["lens"],
            effort=seat.get("effort"), schema=schema.CRITIC, schema_name="critic_verdict",
            skip_reason=skip)

    def verdict_of(r) -> tuple[str, str]:
        parsed = r["parsed"]
        return (parsed["verdict"], parsed["reason"]) if parsed else \
            ("unavailable", f"{r['status']}: {r['reason'] or ''}")

    # A cluster is dropped only when every critic refutes it, so the first verdict that is not
    # `refute` settles it as upheld. In `sequential` mode (the default) the critics are asked one
    # after another, in the order of models.yaml, and each is shown only the clusters every critic
    # before it refuted. `panel` asks every critic about every cluster, as the first version did.
    sequential = (cfg.get("critics.mode") or "sequential") != "panel"
    retry = bool(args.get("retry_errors"))
    results: dict = {k["cluster_id"]: [] for k in clusters}       # cluster -> [(seat, call result)]
    open_ids = set(results)             # clusters no verdict has settled yet
    waiting: set = set()                # clusters with a call still pending
    s = None
    for batch in ([[seat] for seat in seats] if sequential else [seats]):
        plan = [(k, seat, spec_for(k, seat)) for k in clusters if k["cluster_id"] in open_ids
                for seat in batch]
        if not plan:
            break
        part = calls.run_calls(conn, cfg, run_dir, [p[2] for p in plan], retry_errors=retry)
        if s is None:
            s = part
        else:
            for key in ("planned", "already_done", "executed", "pending"):
                s[key] += part[key]
            for status, n in part["by_status"].items():
                s["by_status"][status] = s["by_status"].get(status, 0) + n
            s["warnings"] += part["warnings"]
            s.update({key: part[key] for key in ("state", "budget") if key in part})
            if "account_error" in part:
                s["account_error"] = part["account_error"]
        for k, seat, spec in plan:
            r = calls.result_of(conn, spec, cfg)
            if r is None:
                waiting.add(k["cluster_id"])
            else:
                results[k["cluster_id"]].append((seat, r))
        for cid in list(open_ids):
            if cid in waiting or any(verdict_of(r)[0] != "refute" for _, r in results[cid]):
                open_ids.discard(cid)
        if part["pending"]:
            break                       # paused or stopped: the rest is decided on resume
    if s is None:
        s = calls.run_calls(conn, cfg, run_dir, [], retry_errors=retry)
    out = {"calls": s, "clusters": len(clusters), "refuted": 0, "upheld": 0, "undecided": 0}
    with conn:
        for k in clusters:
            cid = k["cluster_id"]
            verdicts = []
            for seat, r in results[cid]:
                v, reason = verdict_of(r)
                verdicts.append(v)
                conn.execute("INSERT OR REPLACE INTO verdicts VALUES (?,?,?,?,?)",
                             (cid, seat["id"], r["call_id"], v, reason))
            settled = any(v != "refute" for v in verdicts)
            refuted = not settled and len(verdicts) == len(seats) and bool(verdicts)
            if cid in waiting or not (settled or refuted):
                out["undecided"] += 1      # a call is still pending; decide on resume
                continue
            conn.execute("UPDATE clusters SET state = ? WHERE cluster_id = ?",
                         ("refuted" if refuted else "upheld", cid))
            if refuted:
                conn.execute("INSERT INTO outcomes (cluster_id, outcome, detail) VALUES (?,?,?)",
                             (cid, "refuted", "every critic returned refute"))
            out["refuted" if refuted else "upheld"] += 1
        if not s["pending"] and not out["undecided"]:
            ledger.mark_stage(conn, "critique")
    return out


def lines(s: dict) -> list[str]:
    return [f"critique: {s['clusters']} clusters judged: {s['upheld']} upheld, {s['refuted']} refuted"
            + (f", {s['undecided']} waiting for pending calls" if s["undecided"] else "")]
