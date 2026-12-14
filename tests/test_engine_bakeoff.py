"""Seat-selection logic for the bake-off: exclusive candidates and the greedy
stop rule (plan 13, first version). No model calls -- rows are inserted by hand."""

import json
import tempfile
import unittest
from pathlib import Path

import engine_support as es
from engine import bakeoff, ledger


def make_conn():
    d = Path(tempfile.mkdtemp())
    return ledger.create_run(d, es.make_config())


def add_call(conn, call_id, seat, cost=1.0, tokens=100, role="finder", status="ok"):
    conn.execute(
        "INSERT INTO calls (call_id, run_id, seat_id, role, requested_model, status,"
        " created_at, idempotency_key, prompt_version, cost_usd, input_tokens, output_tokens)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (call_id, "r", seat, role, "m/x", status, "2026-01-01T00:00:00.000000Z",
         f"k{call_id}", "v1", cost, tokens, 10))


def add_cand(conn, cid, call_id, locs):
    conn.execute(
        "INSERT INTO candidates (candidate_id, call_id, unit_id, lens, class, title,"
        " invariant, violation, locations_json) VALUES (?,?,?,?,?,?,?,?,?)",
        (cid, call_id, "u0", "l1", "security", "t", "inv", "vio", json.dumps(locs)))


class TestSeatRows(unittest.TestCase):
    def rows(self):
        conn = make_conn()
        self.addCleanup(conn.close)
        for call_id, seat in [("ca1", "A"), ("ca2", "A"), ("cb1", "B"), ("cb2", "B"), ("cc1", "C")]:
            add_call(conn, call_id, seat)
        # x.rb is flagged by A and B (overlap); y.rb only by A; z.rb by B and C (overlap)
        for cid, call_id, locs in [
                ("a1", "ca1", [{"path": "x.rb", "start_line": 1, "end_line": 5}]),
                ("b1", "cb1", [{"path": "x.rb", "start_line": 4, "end_line": 6}]),
                ("a2", "ca2", [{"path": "y.rb", "start_line": 1, "end_line": 2}]),
                ("b2", "cb2", [{"path": "z.rb", "start_line": 1, "end_line": 3}]),
                ("c1", "cc1", [{"path": "z.rb", "start_line": 2, "end_line": 4}])]:
            add_cand(conn, cid, call_id, locs)
        conn.commit()
        return {r["seat"]: r for r in bakeoff.seat_rows(conn, gap=2)}

    def test_exclusive_is_a_candidate_no_other_seat_raised(self):
        rows = self.rows()
        self.assertEqual(rows["A"]["candidates"], 2)
        self.assertEqual(rows["A"]["exclusive"], 1)      # y.rb only
        self.assertEqual(rows["B"]["candidates"], 2)
        self.assertEqual(rows["B"]["exclusive"], 0)      # x overlaps A, z overlaps C
        self.assertEqual(rows["C"]["candidates"], 1)
        self.assertEqual(rows["C"]["exclusive"], 0)

    def test_cost_and_status_are_summed_per_seat(self):
        rows = self.rows()
        self.assertEqual(rows["A"]["calls"], 2)
        self.assertEqual(rows["A"]["cost_usd"], 2.0)
        self.assertEqual(rows["A"]["status"], {"ok": 2})


class TestSelect(unittest.TestCase):
    def stat(self, seat, exclusive):
        return {"seat": seat, "exclusive": exclusive}

    def test_keeps_the_best_and_stops_below_min_gain(self):
        stats = [self.stat("A", 100), self.stat("B", 5), self.stat("C", 1)]
        sel = bakeoff.select(stats, min_gain_pct=2)
        self.assertEqual(sel["selected"], ["A", "B"])    # 5 is 5% of 100: kept
        curve = sel["curve"]
        self.assertEqual([c["kept"] for c in curve], [True, True, False])
        self.assertEqual(curve[2]["gain_pct"], 1.0)      # 1 is 0.95% of 105

    def test_higher_threshold_drops_more(self):
        stats = [self.stat("A", 100), self.stat("B", 5)]
        sel = bakeoff.select(stats, min_gain_pct=10)
        self.assertEqual(sel["selected"], ["A"])         # 5 is 5%: below 10

    def test_first_seat_is_always_kept(self):
        self.assertEqual(bakeoff.select([self.stat("A", 3)], min_gain_pct=100)["selected"], ["A"])


class TestReport(unittest.TestCase):
    def test_writes_a_report_with_the_selection(self):
        conn = make_conn()
        self.addCleanup(conn.close)
        sel = {"selected": ["A", "B"], "curve": [], "min_gain_pct": 2}
        stats = [{"seat": "A", "candidates": 3, "exclusive": 2, "cost_usd": 1.5, "calls": 2,
                  "status": {"ok": 2}}]
        path = bakeoff.write_report(conn, es.make_config(), Path(tempfile.mkdtemp()), stats, sel)
        text = path.read_text()
        self.assertIn("Recommended finder seats", text)
        self.assertIn("A, B", text)
        self.assertIn("| A | 3 | 2 | $1.50 | 2 | ok=2 |", text)


if __name__ == "__main__":
    unittest.main()