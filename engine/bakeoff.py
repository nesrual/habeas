"""S13 bake-off (first version): run every finder and trial-finder seat over the
same units and report, per seat, what each adds, so the owner can set the number
of finders.

First version does steps 1 and 2 of the plan with the plain invariant wording:
run the seats, then print the seat-selection table. Matching candidates to a
known-bug manifest (`bakeoff/manifest.yaml`), the prompt-variant A/B, the critic
test and the canary baseline are later. Seats are never promoted automatically;
the owner edits `config/models.yaml` after reading the report.

The add-of-a-seat metric is its *exclusive* candidates: candidates whose location
no other seat raised. That is the finder stage's version of "new proven finds",
before merge, critic and proof run. It answers the question the bake-off exists
for -- which seats are redundant and which add net recall -- without the later
stages.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from . import calls, find, ledger


def _locations(c: dict) -> list[dict]:
    try:
        return json.loads(c["loc"])
    except (ValueError, TypeError, KeyError):
        return []


def _overlap(a: dict, b: dict, gap: int) -> bool:
    """Two candidates overlap when they flag the same file in touching line ranges.
    Cross-lens on purpose: a finding raised under two lenses is not two findings."""
    for x in _locations(a):
        for y in _locations(b):
            if (x["path"] == y["path"] and x["start_line"] <= y["end_line"] + gap
                    and y["start_line"] <= x["end_line"] + gap):
                return True
    return False


def seat_rows(conn, gap: int) -> list[dict]:
    """One row per finder/trial-finder seat: candidates, exclusive candidates, and
    the spend and call-status breakdown from the ledger."""
    seats: dict[str, dict] = {}

    def seat(sid: str) -> dict:
        if sid not in seats:
            seats[sid] = {"seat": sid, "candidates": 0, "exclusive": 0,
                          "cost_usd": 0.0, "input_tokens": 0, "calls": 0,
                          "status": defaultdict(int)}
        return seats[sid]

    for r in conn.execute("SELECT seat_id, status, cost_usd, input_tokens FROM calls"
                          " WHERE role IN ('finder','trial_finder')"):
        s = seat(r["seat_id"])
        s["calls"] += 1
        s["cost_usd"] += float(r["cost_usd"] or 0)
        s["input_tokens"] += int(r["input_tokens"] or 0)
        s["status"][r["status"]] += 1

    cands = [dict(r) for r in conn.execute(
        "SELECT d.candidate_id AS id, c.seat_id AS seat, d.locations_json AS loc"
        " FROM candidates d JOIN calls c ON c.call_id = d.call_id"
        " WHERE c.role IN ('finder','trial_finder')")]
    for c in cands:
        seat(c["seat"])["candidates"] += 1
    for c in cands:
        if not any(_overlap(c, other, gap) for other in cands if other["seat"] != c["seat"]):
            seat(c["seat"])["exclusive"] += 1
    for s in seats.values():
        s["status"] = dict(s["status"])
    return list(seats.values())


def select(stats: list[dict], min_gain_pct: float) -> dict:
    """Order the seats greedily by exclusive candidates and stop when the next seat
    adds less than `min_gain_pct` percent of the running total (plan 13). The full
    curve is kept so the owner sees what was dropped."""
    order = sorted((s for s in stats if s["exclusive"] > 0), key=lambda s: -s["exclusive"])
    selected: list[str] = []
    curve: list[dict] = []
    running = 0
    for s in order:
        gain = s["exclusive"]
        gain_pct = None if running == 0 else round(gain * 100.0 / running, 1)
        keep = running == 0 or gain_pct >= min_gain_pct
        curve.append({"seat": s["seat"], "exclusive": gain, "running_before": running,
                      "gain_pct": gain_pct, "kept": keep})
        if keep:
            selected.append(s["seat"])
            running += gain
    return {"selected": selected, "curve": curve, "min_gain_pct": min_gain_pct}


def write_report(conn, cfg, run_dir: Path, stats: list[dict], sel: dict) -> Path:
    n_units = conn.execute("SELECT COUNT(*) FROM units").fetchone()[0]
    out = ["# Bake-off report\n",
           f"units: {n_units}, seats: {len(stats)}, "
           f"stop_rule.min_gain_pct: {sel['min_gain_pct']}%\n",
           "",
           "## Seats", "",
           "| seat | candidates | exclusive | cost | calls | status |",
           "|---|---|---|---|---|---|"]
    for s in sorted(stats, key=lambda s: -s["exclusive"]):
        status = ", ".join(f"{k}={v}" for k, v in sorted(s["status"].items())) or "-"
        out.append(f"| {s['seat']} | {s['candidates']} | {s['exclusive']} |"
                   f" ${s['cost_usd']:.2f} | {s['calls']} | {status} |")
    out += ["",
            "## Seat selection", "",
            "A seat is kept while it adds at least "
            f"{sel['min_gain_pct']}% of the running total of exclusive candidates:", ""]
    for c in sel["curve"]:
        note = ("first seat" if c["gain_pct"] is None
                else f"{c['gain_pct']}% of {c['running_before']}")
        out.append(f"- {c['seat']}: +{c['exclusive']} exclusive ({note})"
                   + ("" if c["kept"] else "  **drop**"))
    out += ["",
            "## Recommended finder seats", "",
            ", ".join(sel["selected"]) or "(none — no seat raised a candidate)", "",
            "promote seats by editing `config/models.yaml`; the engine does not promote seats on its own.\n"]
    path = run_dir / "bakeoff_report.md"
    path.write_text("\n".join(out), encoding="utf-8")
    return path


def run(conn, cfg, run_dir, args: dict) -> dict:
    """The find stage with the trial seats added, then the seat-selection report."""
    run = ledger.run(conn)
    specs = find.plan(conn, cfg, run["repo_path"], args.get("engine"), args.get("max_units"),
                      roles=("finder", "trial_finder"))
    s = calls.run_calls(conn, cfg, run_dir, specs, find.record_candidates,
                        retry_errors=bool(args.get("retry_errors")))
    if s["pending"]:
        return {"calls": s, "seats": [], "selection": None, "report": None}
    with conn:
        ledger.mark_stage(conn, "bakeoff")
    gap = int(cfg.get("merge.adjacent_lines", 2))
    stats = seat_rows(conn, gap)
    sel = select(stats, int(cfg.get("stop_rule.min_gain_pct", 2)))
    path = write_report(conn, cfg, run_dir, stats, sel)
    return {"calls": s, "seats": stats, "selection": sel, "report": str(path)}


def lines(s: dict) -> list[str]:
    out: list[str] = []
    if s.get("engine"):
        out.append(f"bake-off for engine {s['engine']}")
    sel = s.get("selection")
    out.append("recommended finder seats: " + (", ".join(sel["selected"]) if sel else "(pending)"))
    for c in (sel or {}).get("curve", []):
        note = "first seat" if c["gain_pct"] is None else f"{c['gain_pct']}% of running"
        out.append(f"  {c['seat']}: +{c['exclusive']} exclusive ({note})" + ("" if c["kept"] else "  -> drop"))
    if s.get("report"):
        out.append(f"report: {s['report']}")
    return out