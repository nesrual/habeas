"""Elixir/Phoenix (ExUnit) and React/TypeScript (Vitest, node:test) support.

The log fixtures are real output: Elixir 1.20.5, Vitest 5.1.2, Node 26.14.
The pre-1.20 ExUnit summary line is written from the documented format.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))

import contextpack  # noqa: E402
import prove_gates  # noqa: E402
import state  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_emit import EmitTestCase  # noqa: E402
import emit  # noqa: E402

EXUNIT_RED = """Compiling 1 file (.ex)
Generated demo app
Running ExUnit with seed: 0, max_cases: 36



  1) test fee is exact (HabeasAudit.FeesTest)
     test/audit/audit_abc_test.exs:4
     Assertion with == failed
     code:  assert Demo.fee_cents(100) == 33
     left:  32
     right: 33
     stacktrace:
       test/audit/audit_abc_test.exs:5: (test)

.    warning: comparison between distinct types found:

        left == right

    type warning found at:
    │
  5 │     assert Demo.hello() == :mars
    │                         ~
    └─ test/audit/audit_abc_test.exs:5:25: HabeasAudit.FeesTest."test fee is exact"/1


Finished in 0.01 seconds (0.01s async, 0.00s sync)

Result: 1/2 passed
Failed: 1 test
"""

EXUNIT_RED_OLD = """Running ExUnit with seed: 0, max_cases: 16


  1) test fee is exact (HabeasAudit.FeesTest)
     test/audit/audit_abc_test.exs:4
     Assertion with == failed
     code:  assert Demo.fee_cents(100) == 33
     left:  32
     right: 33
     stacktrace:
       test/audit/audit_abc_test.exs:5: (test)

.
Finished in 0.02 seconds (0.00s async, 0.02s sync)
1 doctest, 2 tests, 1 failure, 1 excluded
"""

EXUNIT_GREEN = """Running ExUnit with seed: 164332, max_cases: 36

.
Finished in 0.00 seconds (0.00s async, 0.00s sync)

Result: 1 passed
"""

EXUNIT_GREEN_OLD = """.
Finished in 0.00 seconds (0.00s async, 0.00s sync)
1 test, 0 failures
"""

EXUNIT_COMPILE_ERROR = """Running ExUnit with seed: 498289, max_cases: 36


== Compilation error in file test/audit/audit_abc_test.exs ==
** (MismatchedDelimiterError) mismatched delimiter found on test/audit/audit_abc_test.exs:5:3:
    error: unexpected reserved word: end
    (elixir 1.20.5) lib/kernel/parallel_compiler.ex:664: Kernel.ParallelCompiler.require_file/2
"""

EXUNIT_INVALID = """Running ExUnit with seed: 806373, max_cases: 36

?

  0) HabeasAudit.FeesTest: failure on setup_all callback, all tests have been invalidated
     ** (RuntimeError) setup broke
     stacktrace:
       test/audit/audit_abc_test.exs:4: HabeasAudit.FeesTest.__ex_unit_setup_all_0/1


Finished in 0.01 seconds (0.01s async, 0.00s sync)

Result: 0 tests, 1 invalid
"""

EXUNIT_SKIPPED = """Finished in 0.01 seconds (0.01s async, 0.00s sync)

Result: 1/4 passed, 1 skipped
Failed: 3 tests
"""

VITEST_RED = """
 RUN  v5.1.2 /work/frontend

 ❯ src/__audit__/audit_abc.test.tsx (3 tests | 2 failed) 4ms
   ❯ signing (3)
     × adds 2ms
     × deep 1ms

⎯⎯⎯⎯⎯⎯⎯ Failed Tests 2 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  src/__audit__/audit_abc.test.tsx > signing > adds
AssertionError: expected 2 to be 3 // Object.is equality

- Expected
+ Received

- 3
+ 2

 ❯ src/__audit__/audit_abc.test.tsx:3:36
      3|   it("adds", () => { expect(1 + 1).toBe(3); });
       |                                    ^

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/2]⎯

 FAIL  src/__audit__/audit_abc.test.tsx > signing > deep
AssertionError: expected { a: 1 } to deeply equal { a: 2 }

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[2/2]⎯


 Test Files  1 failed (1)
      Tests  2 failed | 1 passed (3)
   Start at  10:28:17
   Duration  164ms (transform 41%, import 25%, worker 23%, tests 11%)
"""

VITEST_GREEN = """
 RUN  v5.1.2 /work/frontend


 Test Files  1 passed (1)
      Tests  1 passed (1)
   Start at  10:28:19
   Duration  96ms (transform 53%, import 31%, worker 10%, tests 6%)
"""

VITEST_LOAD_ERROR = """
 RUN  v5.1.2 /work/frontend

 ❯ src/bad.test.ts (0 test)

⎯⎯⎯⎯⎯⎯ Failed Suites 1 ⎯⎯⎯⎯⎯⎯⎯

 FAIL  src/bad.test.ts [ src/bad.test.ts ]
Error: Cannot find module './missing' imported from /work/frontend/src/bad.test.ts
 ❯ src/bad.test.ts:1:1

⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯[1/1]⎯


 Test Files  1 failed (1)
      Tests  no tests
   Start at  10:28:18
   Duration  99ms (worker 97%, environment 3%)
"""

NODE_RED = """▶ signing
  ✖ adds (0.622458ms)
  ✔ ok (0.059583ms)
✖ signing (1.792875ms)
ℹ tests 2
ℹ suites 1
ℹ pass 1
ℹ fail 1
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 95.277291

✖ failing tests:

test at test/audit/audit_abc.test.ts:5:3
✖ adds (0.622458ms)
  AssertionError [ERR_ASSERTION]: Expected values to be strictly equal:

  2 !== 3

      at TestContext.<anonymous> (file:///work/frontend/test/audit/audit_abc.test.ts:7:12)
      at Test.runInAsyncScope (node:internal/test_runner/test:897:14) {
    generatedMessage: true,
    code: 'ERR_ASSERTION',
    actual: 2,
    expected: 3,
    operator: 'strictEqual'
  }
"""

NODE_GREEN = """✔ x (0.222167ms)
ℹ tests 1
ℹ suites 0
ℹ pass 1
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 68.583792
"""

NODE_LOAD_ERROR = """node:internal/modules/esm/resolve:241
    throw new ERR_MODULE_NOT_FOUND(
          ^

Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/work/frontend/test/missing.ts'

Node.js v26.14.0
✖ test/bad.test.ts (61.59775ms)
ℹ tests 1
ℹ suites 0
ℹ pass 0
ℹ fail 1
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 64.230209

✖ failing tests:

test at test/bad.test.ts:1:1
✖ test/bad.test.ts (61.59775ms)
  'test failed'
"""

NODE_RED_TAP = """TAP version 13
# Subtest: adds
not ok 1 - adds
  ---
  duration_ms: 0.505167
  failureType: 'testCodeFailure'
  error: |-
    Expected values to be strictly equal:

    2 !== 3

  code: 'ERR_ASSERTION'
  ...
1..1
# tests 1
# suites 0
# pass 0
# fail 1
# cancelled 0
# skipped 0
# todo 0
# duration_ms 75.717291
"""


def check(text, framework, pattern=None, green=False):
    return prove_gates.gate_check(prove_gates.parse_log(text, framework), pattern, green)


class TestExUnitParser(unittest.TestCase):
    def test_red_passes_gates_in_both_summary_formats(self):
        for log in (EXUNIT_RED, EXUNIT_RED_OLD):
            out = check(log, "exunit", r"left:\s+32[\s\S]*right:\s+33")
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["failures"], 1)
            self.assertEqual(out["examples"], 2)

    def test_first_failure_stops_before_compiler_warnings(self):
        block = prove_gates.parse_log(EXUNIT_RED, "exunit")["first_failure"]
        self.assertTrue(block.startswith("1) test fee is exact"))
        self.assertIn("audit_abc_test.exs:5: (test)", block)
        self.assertNotIn("warning", block)

    def test_pattern_mismatch(self):
        self.assertEqual(check(EXUNIT_RED, "exunit", "right: 99")["reason"], "pattern_mismatch")

    def test_green(self):
        for log in (EXUNIT_GREEN, EXUNIT_GREEN_OLD):
            self.assertEqual(check(log, "exunit", "x")["reason"], "zero_failures")
            self.assertTrue(check(log, "exunit", green=True)["green"])

    def test_compile_error_has_no_summary(self):
        self.assertEqual(check(EXUNIT_COMPILE_ERROR, "exunit", "x")["reason"], "no_summary")

    def test_invalidated_tests_are_errors_outside_examples(self):
        out = check(EXUNIT_INVALID, "exunit", "setup broke")
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "errors_outside_examples")
        self.assertEqual(out["first_failure"], "")

    def test_skipped_tests_are_not_examples(self):
        parsed = prove_gates.parse_log(EXUNIT_SKIPPED, "exunit")
        self.assertEqual((parsed["examples"], parsed["failures"]), (4, 3))

    def test_seed_and_durations_are_normalized(self):
        a = prove_gates.normalize("Running ExUnit with seed: 123, max_cases: 8\nx (0.5ms)")
        b = prove_gates.normalize("Running ExUnit with seed: 999, max_cases: 8\nx (12.25ms)")
        self.assertEqual(a, b)

    def test_red_exit_status_is_two(self):
        self.assertEqual(prove_gates.red_exit("exunit"), 2)
        self.assertEqual(prove_gates.red_exit("rspec"), 1)
        self.assertEqual(prove_gates.red_exit("vitest"), 1)


class TestVitestParser(unittest.TestCase):
    def test_red_passes_gates(self):
        out = check(VITEST_RED, "vitest", "expected 2 to be 3")
        self.assertTrue(out["ok"], out)
        self.assertEqual((out["examples"], out["failures"]), (3, 2))
        self.assertNotIn("deeply equal", out["first_failure"])

    def test_pattern_must_match_the_first_failure_only(self):
        self.assertEqual(check(VITEST_RED, "vitest", "deeply equal")["reason"], "pattern_mismatch")

    def test_green(self):
        self.assertEqual(check(VITEST_GREEN, "vitest", "x")["reason"], "zero_failures")
        self.assertTrue(check(VITEST_GREEN, "vitest", green=True)["green"])

    def test_suite_that_cannot_load_fails_gate_a(self):
        self.assertEqual(check(VITEST_LOAD_ERROR, "vitest", "Cannot find")["reason"],
                         "errors_outside_examples")

    def test_ansi_colours_are_ignored(self):
        coloured = VITEST_RED.replace(" FAIL ", "\x1b[41m FAIL \x1b[49m")
        self.assertTrue(check(coloured, "vitest", "expected 2 to be 3")["ok"])

    def test_jest_log_is_not_a_vitest_summary(self):
        self.assertEqual(check("Tests:       1 failed, 1 total\n", "vitest", "x")["reason"],
                         "no_summary")


class TestNodeTestParser(unittest.TestCase):
    def test_red_passes_gates(self):
        out = check(NODE_RED, "node-test", r"2 !== 3")
        self.assertTrue(out["ok"], out)
        self.assertEqual((out["examples"], out["failures"]), (2, 1))

    def test_tap_reporter(self):
        out = check(NODE_RED_TAP, "node-test", r"2 !== 3")
        self.assertTrue(out["ok"], out)

    def test_green(self):
        self.assertEqual(check(NODE_GREEN, "node-test", "x")["reason"], "zero_failures")
        self.assertTrue(check(NODE_GREEN, "node-test", green=True)["green"])

    def test_file_that_cannot_load_is_not_red(self):
        out = check(NODE_LOAD_ERROR, "node-test", "test failed")
        self.assertFalse(out["ok"])
        self.assertEqual(out["reason"], "errors_outside_examples")

    def test_two_runs_compare_equal_despite_durations(self):
        other = NODE_RED.replace("0.622458ms", "1.5ms").replace("95.277291", "80.1")
        p1, p2 = (prove_gates.parse_log(t, "node-test") for t in (NODE_RED, other))
        self.assertEqual(prove_gates.normalize(p1["first_failure"]),
                         prove_gates.normalize(p2["first_failure"]))


class TestProofPlan(unittest.TestCase):
    def test_default_is_rspec_at_the_root(self):
        plan = prove_gates.proof_plan({}, None)
        self.assertEqual((plan["framework"], plan["spec_dir"], plan["workdir"]),
                         ("rspec", "spec/audit", ""))
        self.assertEqual(plan["file_template"].format(fp="abc"), "audit_abc_spec.rb")

    def test_exunit_in_a_backend_directory(self):
        cfg = {"proof": {"framework": "exunit", "test_cmd": "mix test --seed 0 {file}",
                         "spec_dir": "test/audit", "workdir": "backend/"}}
        for sketch_type in (None, "rspec", "exunit"):   # a repo-wide type means "the repo's framework"
            plan = prove_gates.proof_plan(cfg, sketch_type)
            self.assertEqual(plan["framework"], "exunit")
            self.assertEqual(plan["workdir"], "backend")
            self.assertEqual(plan["file_template"].format(fp="abc"), "audit_abc_test.exs")
            self.assertEqual(plan["issue_name"], "proof_spec_test.exs")
            self.assertEqual(plan["red_exit"], 2)

    def test_frontend_types_use_their_own_keys(self):
        cfg = {"proof": {"framework": "exunit", "test_cmd": "mix test {file}",
                         "test_cmd_vitest": "npx vitest run {file}", "vitest_workdir": "frontend",
                         "test_cmd_node_test": "node --test {file}"}}
        v = prove_gates.proof_plan(cfg, "vitest")
        self.assertEqual((v["framework"], v["workdir"], v["spec_dir"]),
                         ("vitest", "frontend", "src/__audit__"))
        n = prove_gates.proof_plan(cfg, "node-test")
        self.assertEqual((n["framework"], n["spec_dir"], n["test_cmd"]),
                         ("node-test", "test/audit", "node --test {file}"))
        self.assertEqual(n["file_template"].format(fp="abc"), "audit_abc.test.ts")
        self.assertIsNone(prove_gates.proof_plan(cfg, "jest")["test_cmd"])

    def test_unknown_repo_framework_is_refused(self):
        with self.assertRaises(ValueError):
            prove_gates.proof_plan({"proof": {"framework": "vitest"}}, None)

    def test_harness_note_lists_only_configured_frameworks(self):
        cfg = {"proof": {"framework": "exunit", "test_cmd": "mix test --seed 0 {file}",
                         "spec_dir": "test/audit", "workdir": "backend",
                         "test_cmd_node_test": "node --test {file}",
                         "node_test_workdir": "frontend"}}
        note = prove_gates.harness_note(cfg, "abc")
        self.assertIn("`exunit`", note)
        self.assertIn("`backend/`", note)
        self.assertIn("mix test --seed 0 test/audit/audit_abc_test.exs", note)
        self.assertIn("`node-test`", note)
        self.assertNotIn("`jest`", note)
        self.assertNotIn("`vitest`", note)
        self.assertIn("none configured", prove_gates.harness_note({"proof": {}}))


class TestFindingInfoTypes(unittest.TestCase):
    def info(self, ptype):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "f.json"
            f.write_text(json.dumps({"fingerprint": "abc123", "category": "bug",
                                     "proof_sketch": {"type": ptype,
                                                      "expected_failure_pattern": "x"}}))
            return subprocess.run([sys.executable, str(SCRIPTS / "prove_gates.py"),
                                   "finding-info", str(f)], capture_output=True, text=True)

    def test_new_types_are_accepted(self):
        for ptype in ("exunit", "vitest", "node-test"):
            proc = self.info(ptype)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["type"], ptype)

    def test_unknown_type_is_refused(self):
        self.assertNotEqual(self.info("mocha").returncode, 0)


# ------------------------------------------------------------------ end to end

DEMO_EX = """defmodule Demo do
  def fee_cents(amount_cents) do
    trunc(amount_cents / 100.0 * 0.029 * 100) + 30
  end
end
"""
DEMO_EX_FIXED_LINE = "    div(amount_cents * 29 + 500, 1000) + 30"
EX_PROOF = """defmodule HabeasAudit.FeesTest do
  use ExUnit.Case, async: false

  test "fee is rounded, not truncated" do
    assert Demo.fee_cents(100) == 33
  end
end
"""
FEES_TS = """export function feeCents(amountCents: number): number {
  return Math.trunc((amountCents / 100.0) * 0.029 * 100) + 30;
}
"""
FEES_TS_FIXED_LINE = "  return Math.trunc((amountCents * 29 + 500) / 1000) + 30;"
TS_PROOF = """import { test } from "node:test";
import assert from "node:assert/strict";
import { feeCents } from "../../src/fees.ts";

test("fee is rounded, not truncated", () => {
  assert.equal(feeCents(100), 33);
});
"""


def _node_strips_types() -> bool:
    if not shutil.which("node"):
        return False
    out = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
    try:
        return int(out.strip().lstrip("v").split(".")[0]) >= 23
    except ValueError:
        return False


class StackE2E(unittest.TestCase):
    """prove.sh against a repository with backend/ (Elixir) and frontend/ (TypeScript),
    using the real `mix test` and `node --test`."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.repo = Path(cls._tmp.name) / "target"
        (cls.repo / "backend" / "lib").mkdir(parents=True)
        (cls.repo / "backend" / "test").mkdir()
        (cls.repo / "frontend" / "src").mkdir(parents=True)
        (cls.repo / "backend" / "mix.exs").write_text(
            "defmodule Demo.MixProject do\n  use Mix.Project\n"
            "  def project, do: [app: :demo, version: \"0.1.0\", deps: []]\nend\n")
        (cls.repo / "backend" / "lib" / "demo.ex").write_text(DEMO_EX)
        (cls.repo / "backend" / "test" / "test_helper.exs").write_text("ExUnit.start()\n")
        (cls.repo / "frontend" / "package.json").write_text('{"name":"demo","type":"module"}\n')
        (cls.repo / "frontend" / "src" / "fees.ts").write_text(FEES_TS)
        (cls.repo / ".gitignore").write_text("_build/\n.audit/\n")
        git = ["git", "-C", str(cls.repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(cls.repo)], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self.cfg = Path(self._tmp.name) / "config.yaml"
        self.cfg.write_text(
            'proof:\n  framework: exunit\n  test_cmd: "mix test --seed 0 {file}"\n'
            '  spec_dir: "test/audit"\n  workdir: backend\n'
            '  test_cmd_node_test: "node --test {file}"\n  node_test_workdir: frontend\n'
            'sandbox:\n  env_allowlist: [PATH, HOME, LANG, MIX_HOME, HEX_HOME]\n')
        settings = patch.dict(os.environ, {"HABEAS_CONFIG": str(self.cfg),
                                           "HABEAS_ALLOW_HOST_PROOFS": "1"})
        settings.start()
        self.addCleanup(settings.stop)
        type(self).n += 1
        self.wt = Path(self._tmp.name) / f"wt{self.n}"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-q",
                        str(self.wt), "HEAD"], check=True, capture_output=True)
        self.log_dir = Path(self._tmp.name) / f"logs{self.n}"

    def tearDown(self):
        subprocess.run(["git", "-C", str(self.repo), "worktree", "remove", "--force",
                        str(self.wt)], capture_output=True)

    def fix_diff(self, rel, old, new):
        path = self.wt / rel
        original = path.read_text()
        path.write_text(original.replace(old, new))
        diff = subprocess.run(["git", "-C", str(self.wt), "diff", "--", rel],
                              capture_output=True, text=True, check=True).stdout
        path.write_text(original)
        self.assertIn("@@", diff)
        return diff

    def prove(self, record, proof_text):
        d = Path(self._tmp.name)
        fj = d / f"finding{self.n}.json"
        fj.write_text(json.dumps(record))
        proof = d / f"proof{self.n}.txt"
        proof.write_text(proof_text)
        proc = subprocess.run(
            [str(SCRIPTS / "prove.sh"), str(fj), str(proof), "--worktree", str(self.wt),
             "--repo", str(self.repo), "--log-dir", str(self.log_dir)],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def ex_finding(self, **kw):
        base = {"file": "backend/lib/demo.ex", "fingerprint": f"ex{self.n:04d}", "category": "bug",
                "proof_sketch": {"type": "exunit",
                                 "expected_failure_pattern": r"left:\s+32[\s\S]*right:\s+33"}}
        base.update(kw)
        return base

    def ts_finding(self, **kw):
        base = {"file": "frontend/src/fees.ts", "fingerprint": f"ts{self.n:04d}", "category": "bug",
                "proof_sketch": {"type": "node-test", "expected_failure_pattern": r"32 !== 33"}}
        base.update(kw)
        return base

    @unittest.skipUnless(shutil.which("mix"), "needs Elixir")
    def test_exunit_red_proof_runs_in_the_backend_directory(self):
        record = self.ex_finding()
        out = self.prove(record, EX_PROOF)
        self.assertEqual(out["result"], "red", (out, (self.log_dir / "run1.log").read_text()
                                                if (self.log_dir / "run1.log").exists() else ""))
        self.assertEqual(out["runs"], ["red", "red"])
        self.assertIn("right: 33", out["failure_message"])
        self.assertTrue((self.wt / "backend" / "test" / "audit"
                         / f"audit_{record['fingerprint']}_test.exs").is_file())

    @unittest.skipUnless(shutil.which("mix"), "needs Elixir")
    def test_exunit_security_fail_then_pass(self):
        record = self.ex_finding(category="security")
        record["fix_sketch"] = self.fix_diff(
            "backend/lib/demo.ex", "    trunc(amount_cents / 100.0 * 0.029 * 100) + 30",
            DEMO_EX_FIXED_LINE)
        out = self.prove(record, EX_PROOF)
        self.assertEqual(out["result"], "red", out)
        self.assertIs(out["fail_then_pass"], True)
        self.assertEqual((self.wt / "backend" / "lib" / "demo.ex").read_text(), DEMO_EX)

    @unittest.skipUnless(shutil.which("mix"), "needs Elixir")
    def test_exunit_proof_that_does_not_compile_is_not_red(self):
        out = self.prove(self.ex_finding(), EX_PROOF.replace("== 33", "== 33)"))
        self.assertEqual(out["result"], "failed")
        self.assertIn(out["reason"], ("no_summary", "unexpected_exit"))

    @unittest.skipUnless(shutil.which("mix"), "needs Elixir")
    def test_exunit_passing_proof_fails_the_gate(self):
        out = self.prove(self.ex_finding(), EX_PROOF.replace("== 33", "== 32"))
        self.assertEqual((out["result"], out["reason"]), ("failed", "zero_failures"))

    @unittest.skipUnless(_node_strips_types(), "needs Node >= 23")
    def test_node_test_red_proof_and_fail_then_pass(self):
        record = self.ts_finding(category="security")
        record["fix_sketch"] = self.fix_diff(
            "frontend/src/fees.ts",
            "  return Math.trunc((amountCents / 100.0) * 0.029 * 100) + 30;", FEES_TS_FIXED_LINE)
        out = self.prove(record, TS_PROOF)
        self.assertEqual(out["result"], "red", (out, (self.log_dir / "run1.log").read_text()
                                                if (self.log_dir / "run1.log").exists() else ""))
        self.assertIs(out["fail_then_pass"], True)
        self.assertTrue((self.wt / "frontend" / "test" / "audit"
                         / f"audit_{record['fingerprint']}.test.ts").is_file())
        self.assertFalse((self.wt / "backend" / "test" / "audit").exists())

    @unittest.skipUnless(_node_strips_types(), "needs Node >= 23")
    def test_node_test_proof_that_cannot_load_is_not_red(self):
        out = self.prove(self.ts_finding(), TS_PROOF.replace("src/fees.ts", "src/nope.ts"))
        self.assertEqual(out["result"], "failed")
        self.assertEqual(out["reason"], "errors_outside_examples")

    def test_unconfigured_frontend_framework_quarantines(self):
        record = self.ts_finding()
        record["proof_sketch"]["type"] = "vitest"
        out = self.prove(record, "it('x', () => {})\n")
        self.assertEqual((out["result"], out["reason"]), ("quarantine", "harness_missing"))


# ---------------------------------------------------------------- context packs

SESSIONS_EX = """defmodule Shop.Auth.Sessions do
  import Ecto.Query
  alias Shop.Auth.Session
  alias Shop.Repo

  def fetch_valid(raw) do
    Repo.one(from s in Session, where: s.token_hash == ^raw)
  end

  defp config(key), do: Application.fetch_env!(:shop, __MODULE__)[key]
end
"""
PLUG_EX = """defmodule ShopWeb.Plugs.RequireSession do
  alias Shop.Auth.Sessions

  def call(conn, _opts) do
    case Sessions.fetch_valid(conn.req_cookies["s"]) do
      {:ok, session} -> assign(conn, :session, session)
      :error -> halt(conn)
    end
  end
end
"""
MIGRATION_EX = """defmodule Shop.Repo.Migrations.CreateSessions do
  use Ecto.Migration

  def change do
    create table(:sessions) do
      add :token_hash, :binary, null: false
    end
  end
end
"""
API_TS = """export async function signedFetch(path: string): Promise<Response> {
  return fetch(path);
}

export const useSession = () => {
  return signedFetch("/api/session");
};
"""
DASH_TSX = """import { signedFetch } from "./api";

export default function Dashboard() {
  // signedFetch is called on every render
  const load = () => signedFetch("/api/activity");
  return <button onClick={load}>load</button>;
}
"""


class StackPackCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        cfg = self.repo / "habeas.yaml"
        cfg.write_text("")
        settings = patch.dict(os.environ, {"HABEAS_CONFIG": str(cfg)})
        settings.start()
        self.addCleanup(settings.stop)
        files = {
            "backend/mix.exs": "defmodule Shop.MixProject do\nend\n",
            "backend/lib/shop/auth/sessions.ex": SESSIONS_EX,
            "backend/lib/shop_web/plugs/require_session.ex": PLUG_EX,
            "backend/lib/shop_web/router.ex": "defmodule ShopWeb.Router do\n  # fetch_valid\nend\n",
            "backend/priv/repo/migrations/20260101000000_create_sessions.exs": MIGRATION_EX,
            "backend/test/shop/auth/sessions_test.exs": "defmodule Shop.Auth.SessionsTest do\nend\n",
            "frontend/package.json": "{}\n",
            "frontend/src/api.ts": API_TS,
            "frontend/src/Dashboard.tsx": DASH_TSX,
            "frontend/test/api.test.ts": "import { test } from 'node:test';\n",
            # a Ruby file with the same method name must not be offered as an Elixir caller
            "scripts/tool.rb": "def run\n  fetch_valid(1)\nend\n",
        }
        for rel, text in files.items():
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def tearDown(self):
        self._tmp.cleanup()

    def pack(self, **record):
        base = {"id": "cand-1", "evidence_snippet": ""}
        base.update(record)
        return contextpack.build_pack(str(self.repo), base)


class TestElixirPacks(StackPackCase):
    def test_symbols_and_callers(self):
        text, meta = self.pack(category="security", file="backend/lib/shop/auth/sessions.ex",
                               lines=[6, 8])
        self.assertEqual(meta["symbols"], ["fetch_valid"])
        self.assertIn("### backend/lib/shop_web/plugs/require_session.ex:5", text)
        self.assertNotIn("scripts/tool.rb", text)
        self.assertNotIn("router.ex:2", text)        # a comment-only hit

    def test_module_is_looked_up_by_its_last_segment(self):
        lines = SESSIONS_EX.splitlines()
        self.assertEqual(contextpack.extract_symbols(lines, 1, 1, "lib/shop/auth/sessions.ex"),
                         ["Sessions"])
        self.assertEqual(contextpack.extract_symbols(lines, 10, 10, "lib/x.ex"), ["config"])

    def test_security_pack_gets_phoenix_auth_files_of_the_nested_project(self):
        _text, meta = self.pack(category="security", file="backend/lib/shop/auth/sessions.ex",
                                lines=[6, 8])
        self.assertIn("Auth: backend/lib/shop_web/router.ex", meta["extras"])
        self.assertIn("Auth: backend/lib/shop_web/plugs/require_session.ex", meta["extras"])

    def test_ecto_code_routes_to_the_db_expert_with_migrations(self):
        record = {"category": "bug", "file": "backend/lib/shop/auth/sessions.ex", "lines": [6, 8],
                  "evidence_snippet": "Repo.one(from s in Session, where: s.token_hash == ^raw)"}
        self.assertEqual(contextpack.route(record), "expert-db")
        _text, meta = self.pack(**record)
        self.assertEqual(meta["extras"], [
            "Migration: backend/priv/repo/migrations/20260101000000_create_sessions.exs"])

    def test_plain_elixir_bug_stays_with_the_backend_expert(self):
        self.assertEqual(contextpack.route({"category": "bug", "file": "lib/shop/fees.ex",
                                            "evidence_snippet": "trunc(x)"}), "expert-backend")

    def test_mirror_test(self):
        _text, meta = self.pack(category="test-gap", file="backend/lib/shop/auth/sessions.ex",
                                lines=[6, 8])
        self.assertEqual(meta["extras"], ["Mirror test: backend/test/shop/auth/sessions_test.exs"])

    def test_pack_names_the_proof_harness(self):
        text, _meta = self.pack(category="bug", file="backend/lib/shop/auth/sessions.ex",
                                lines=[6, 8])
        self.assertIn("## Proof harness", text)


class TestReactPacks(StackPackCase):
    def test_function_and_arrow_definitions(self):
        lines = API_TS.splitlines()
        self.assertEqual(contextpack.extract_symbols(lines, 1, 7, "src/api.ts"),
                         ["signedFetch", "useSession"])
        self.assertEqual(contextpack.extract_symbols(DASH_TSX.splitlines(), 3, 3, "src/D.tsx"),
                         ["Dashboard"])

    def test_callers_are_found_in_typescript_only(self):
        text, meta = self.pack(category="bug", file="frontend/src/api.ts", lines=[1, 3])
        self.assertEqual(meta["symbols"], ["signedFetch"])
        self.assertIn("### frontend/src/Dashboard.tsx:1", text)
        self.assertNotIn("Dashboard.tsx:4", text)    # a // comment
        self.assertNotIn(".ex:", text.split("## Proof harness")[0])

    def test_mirror_test_in_the_frontend_test_directory(self):
        _text, meta = self.pack(category="test-gap", file="frontend/src/api.ts", lines=[1, 3])
        self.assertEqual(meta["extras"], ["Mirror test: frontend/test/api.test.ts"])

    def test_project_root(self):
        repo = str(self.repo)
        self.assertEqual(contextpack.project_root(repo, "frontend/src/api.ts"), "frontend")
        self.assertEqual(contextpack.project_root(repo, "backend/lib/shop/auth/sessions.ex"),
                         "backend")
        self.assertEqual(contextpack.project_root(repo, "scripts/tool.rb"), "")


# ----------------------------------------------------------------------- emit

class TestStackEmission(EmitTestCase):
    def test_exunit_proof_in_a_backend_directory(self):
        (self.repo / "config.yaml").write_text(
            'proof:\n  framework: exunit\n  test_cmd: "mix test --seed 0 {file}"\n'
            '  spec_dir: "test/audit"\n  workdir: backend\n')
        fp = self.to_proved(self.add_candidate(), sketch_type="exunit")
        folder = Path(emit.emit(str(self.repo), fp)["path"])
        self.assertTrue((folder / "proof_spec_test.exs").is_file())
        self.assertFalse((folder / "proof_spec.rb").exists())
        self.assertIn(f"cd backend && mix test --seed 0 ../issues/{folder.name}/proof_spec_test.exs",
                      (folder / "ISSUE.md").read_text())

    def test_node_test_proof(self):
        (self.repo / "config.yaml").write_text(
            'proof:\n  framework: exunit\n  test_cmd_node_test: "node --test {file}"\n'
            '  node_test_workdir: frontend\n')
        fp = self.to_proved(self.add_candidate(), sketch_type="node-test")
        folder = Path(emit.emit(str(self.repo), fp)["path"])
        self.assertTrue((folder / "proof_spec.test.ts").is_file())
        # a JS proof imports by relative path: the command puts it back where it ran
        self.assertIn(f"mkdir -p frontend/test/audit && cp issues/{folder.name}/proof_spec.test.ts "
                      f"frontend/test/audit/audit_{fp}.test.ts && cd frontend && "
                      f"node --test test/audit/audit_{fp}.test.ts",
                      (folder / "ISSUE.md").read_text())


class TestConfigDefaults(unittest.TestCase):
    def test_example_config_carries_the_new_keys(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HABEAS_CONFIG", None)
            cfg = state.load_config(d)
        proof = cfg["proof"]
        for key in ("workdir", "test_cmd_vitest", "vitest_dir", "vitest_workdir",
                    "test_cmd_node_test", "node_test_dir", "node_test_workdir", "jest_workdir"):
            self.assertIn(key, proof)
        self.assertEqual(prove_gates.proof_plan(cfg, None)["framework"], "rspec")
        self.assertIn("lib/*_web/router.ex", cfg["packs"]["security_globs"])


if __name__ == "__main__":
    unittest.main()
