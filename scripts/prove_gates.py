#!/usr/bin/env python3
"""Mechanical helpers behind prove.sh (plan 7.6 / 9). Stdlib only.

Subcommands:
  check <log> [--pattern <regex>] [--green]   gate A/B verdict for one run log
  compare <log1> <log2>                       determinism check across two runs
  finding-info <finding.json> --fix-out <p> [--shell]
                                              extract proof fields; write fix
                                              patch when fix_sketch is a diff
  run --cwd D --log F --timeout S --cmd C
      [--scrub --allowlist A,B] [--set K=V]... [--unshare auto|off]
                                              execute one proof run sandboxed

All subcommands print JSON (finding-info with --shell prints shell
assignments instead). prove.sh is the only intended caller, but every
subcommand is independently testable.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import uuid
import sys
from pathlib import Path

SUMMARY_RE = re.compile(
    r"^(?P<ex>\d+) examples?, (?P<fail>\d+) failures?"
    r"(?:, (?P<pend>\d+) pending)?"
    r"(?:, (?P<err>\d+) errors? occurred outside of examples)?\s*$",
    re.MULTILINE)

DIFF_RE = re.compile(r"^--- ", re.MULTILINE)
DIFF_RE2 = re.compile(r"^\+\+\+ ", re.MULTILINE)
DIFF_RE3 = re.compile(r"^@@ ", re.MULTILINE)


def _parse_rspec(text: str) -> dict:
    summary = None
    for summary in SUMMARY_RE.finditer(text):
        pass  # the last summary line wins (some suites print several)
    first_failure = ""
    fm = re.search(r"^Failures:\s*$(.*?)(?=^Finished in|\Z)", text, re.M | re.S)
    if fm:
        f1 = re.search(r"^\s*1\)(.*?)(?=^\s*2\)|\Z)", fm.group(1), re.M | re.S)
        if f1:
            first_failure = f1.group(1).strip()
    return {
        "summary_found": summary is not None,
        "examples": int(summary.group("ex")) if summary else 0,
        "failures": int(summary.group("fail")) if summary else 0,
        "errors_outside": int(summary.group("err") or 0) if summary else 0,
        "first_failure": first_failure,
    }


PYTEST_SUMMARY_RE = re.compile(r"^=+ (.+?) in [\d.]+s.*=+\s*$", re.M)


def _parse_pytest(text: str) -> dict:
    summary = None
    for summary in PYTEST_SUMMARY_RE.finditer(text):
        pass
    counts = {}
    if summary:
        for n, kind in re.findall(r"(\d+) (failed|passed|error|errors|skipped|"
                                  r"xfailed|xpassed|deselected)", summary.group(1)):
            counts[kind.rstrip("s") if kind == "errors" else kind] = int(n)
    failures = counts.get("failed", 0)
    examples = failures + counts.get("passed", 0) + counts.get("xfailed", 0) \
        + counts.get("xpassed", 0)
    first_failure = ""
    fm = re.search(r"^=+ FAILURES =+\s*$(.*?)(?=^=+ [\w ]+ =+\s*$|\Z)", text, re.M | re.S)
    if fm:
        f1 = re.search(r"^_+ .+? _+\s*$(.*?)(?=^_+ .+? _+\s*$|\Z)",
                       fm.group(0), re.M | re.S)
        if f1:
            first_failure = f1.group(0).strip()
    return {
        "summary_found": summary is not None,
        "examples": examples,
        "failures": failures,
        "errors_outside": counts.get("error", 0),
        "first_failure": first_failure,
    }


JEST_TESTS_RE = re.compile(r"^Tests:\s+(.*?)\s*$", re.M)


def _parse_jest(text: str) -> dict:
    summary = None
    for summary in JEST_TESTS_RE.finditer(text):
        pass
    counts = {}
    if summary:
        for n, kind in re.findall(r"(\d+) (failed|passed|skipped|todo|total)", summary.group(1)):
            counts[kind] = int(n)
    suite_error = bool(re.search(r"^\s*● Test suite failed to run", text, re.M))
    first_failure = ""
    blocks = re.split(r"^  ● ", text, flags=re.M)
    for b in blocks[1:]:
        if b.startswith("Test suite failed to run"):
            continue
        b = re.split(r"^(?:Test Suites:|Tests:|Snapshots:|Time:)", b, maxsplit=1, flags=re.M)[0]
        first_failure = b.strip()
        break
    return {
        "summary_found": summary is not None,
        "examples": counts.get("total", 0),
        "failures": counts.get("failed", 0),
        "errors_outside": 1 if suite_error else 0,
        "first_failure": first_failure,
    }


# ExUnit prints one of two summaries. Up to Elixir 1.19:
#   "1 doctest, 3 tests, 2 failures, 1 excluded, 1 invalid, 1 skipped"
# From Elixir 1.20:
#   "Result: 1/3 passed, 1 skipped" + "Failed: 2 tests", "Result: 2 passed",
#   "Result: 0 tests, 1 invalid"
EXUNIT_OLD_RE = re.compile(
    r"^(?:(?P<doc>\d+) doctests?, )?(?:(?P<prop>\d+) propert(?:y|ies), )?"
    r"(?P<tests>\d+) tests?, (?P<fail>\d+) failures?(?P<rest>(?:, \d+ \w+)*)\s*$", re.M)
EXUNIT_NEW_RE = re.compile(r"^Result: (?P<body>.+?)\s*$", re.M)
EXUNIT_FAILED_RE = re.compile(r"^Failed: (?P<n>\d+) ", re.M)
EXUNIT_BLOCK_RE = re.compile(r"^ {1,4}(\d+)\) ", re.M)


def _exunit_first_failure(text: str) -> str:
    """The first numbered failure block. A block is its header line plus the
    following lines indented under it; compiler warnings printed between
    blocks start further left and end it."""
    for m in EXUNIT_BLOCK_RE.finditer(text):
        if m.group(1) == "0":
            continue  # "0) Mod: failure on setup_all callback" is not a test failure
        lines = text[m.start():].splitlines()
        block = [lines[0]]
        for line in lines[1:]:
            if line.strip() and not line.startswith("     "):
                break
            block.append(line)
        return "\n".join(block).strip()
    return ""


def _parse_exunit(text: str) -> dict:
    examples = failures = invalid = 0
    found = False
    summary = None
    for summary in EXUNIT_OLD_RE.finditer(text):
        pass
    if summary:
        found = True
        rest = dict((kind, int(n)) for n, kind in re.findall(r"(\d+) (\w+)", summary.group("rest")))
        total = sum(int(summary.group(g) or 0) for g in ("doc", "prop", "tests"))
        examples = max(0, total - rest.get("excluded", 0) - rest.get("skipped", 0))
        failures = int(summary.group("fail"))
        invalid = rest.get("invalid", 0)
    else:
        for summary in EXUNIT_NEW_RE.finditer(text):
            pass
        if summary:
            body = summary.group("body")
            ratio = re.match(r"(\d+)/(\d+) passed", body)
            passed = re.match(r"(\d+) passed", body)
            bare = re.match(r"(\d+) tests?\b", body)
            if ratio or passed or bare:
                found = True
                im = re.search(r"(\d+) invalid", body)
                invalid = int(im.group(1)) if im else 0
                failed = None
                for failed in EXUNIT_FAILED_RE.finditer(text):
                    pass
                if ratio:
                    examples = int(ratio.group(2))
                    failures = int(failed.group("n")) if failed else examples - int(ratio.group(1))
                elif passed:
                    examples = int(passed.group(1))
                else:
                    examples = int(bare.group(1))
                    failures = int(failed.group("n")) if failed else 0
    return {
        "summary_found": found,
        "examples": examples,
        "failures": failures,
        "errors_outside": invalid,
        "first_failure": _exunit_first_failure(text) if failures else "",
    }


VITEST_TESTS_RE = re.compile(r"^\s*Tests\s{2,}(.*?)\s*$", re.M)
VITEST_RULE_RE = re.compile(r"^\s*[⎯─-]{6,}.*$", re.M)


def _parse_vitest(text: str) -> dict:
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    summary = None
    for summary in VITEST_TESTS_RE.finditer(text):
        pass
    counts, total = {}, 0
    if summary:
        for n, kind in re.findall(r"(\d+) (failed|passed|skipped|todo)", summary.group(1)):
            counts[kind] = int(n)
        tm = re.search(r"\((\d+)\)\s*$", summary.group(1))
        total = int(tm.group(1)) if tm else counts.get("failed", 0) + counts.get("passed", 0)
    outside = bool(re.search(r"Failed Suites \d+|Unhandled (?:Errors?|Rejection)", text))
    first_failure = ""
    section = re.split(r"^.*Failed Tests \d+.*$", text, maxsplit=1, flags=re.M)
    if len(section) == 2:
        blocks = re.split(r"^\s*FAIL\s+", section[1], flags=re.M)
        if len(blocks) > 1:
            first_failure = VITEST_RULE_RE.split(blocks[1], maxsplit=1)[0].strip()
    return {
        "summary_found": summary is not None,
        "examples": total,
        "failures": counts.get("failed", 0),
        "errors_outside": 1 if outside else 0,
        "first_failure": first_failure,
    }


NODE_COUNT_RE = re.compile(r"^(?:ℹ|#) (tests|pass|fail|cancelled|skipped|todo) (\d+)\s*$", re.M)


def _parse_node_test(text: str) -> dict:
    """`node --test`, spec reporter (the default) or TAP."""
    counts = {kind: int(n) for kind, n in NODE_COUNT_RE.findall(text)}  # the last block wins
    found = "tests" in counts and "fail" in counts
    blocks = []
    section = re.split(r"^✖ failing tests:\s*$", text, maxsplit=1, flags=re.M)
    if len(section) == 2:
        blocks = [b.strip() for b in re.split(r"^(?=test at )", section[1], flags=re.M) if b.strip()]
    else:  # TAP: a failure runs from its "not ok" line to the end of its YAML block
        blocks = [m.group(0).strip() for m in
                  re.finditer(r"^\s*not ok \d+ - .*?^\s*\.\.\.\s*$", text, re.M | re.S)]
    # A file that cannot be loaded is reported as one failed test named after the file.
    load_error = [b for b in blocks if re.search(r"^\s*'test failed'\s*$", b, re.M)
                  or "failureType: 'testCodeFailure'" not in b and "error: 'test failed'" in b]
    real = [b for b in blocks if b not in load_error]
    return {
        "summary_found": found,
        "examples": counts.get("tests", 0) - counts.get("skipped", 0) - counts.get("todo", 0),
        "failures": counts.get("fail", 0),
        "errors_outside": len(load_error) + counts.get("cancelled", 0),
        "first_failure": real[0] if real else "",
    }


PARSERS = {"rspec": _parse_rspec, "pytest": _parse_pytest, "jest": _parse_jest,
           "exunit": _parse_exunit, "vitest": _parse_vitest, "node-test": _parse_node_test}

# Frameworks that govern a whole repository (`proof.framework`), and the ones a single
# finding selects through `proof_sketch.type` (frontend code next to another backend).
REPO_FRAMEWORKS = ("rspec", "pytest", "exunit")
FINDING_FRAMEWORKS = ("jest", "vitest", "node-test")
PROOF_TYPES = REPO_FRAMEWORKS + FINDING_FRAMEWORKS + ("http",)

# The process status of a run whose only problem is failing tests.
RED_EXIT = {"exunit": 2}


def red_exit(framework: str) -> int:
    return RED_EXIT.get(framework, 1)


# Where a proof lands in the worktree, per framework.
PROOF_NAMES = {"rspec": "audit_{fp}_spec.rb", "pytest": "test_audit_{fp}.py",
               "jest": "audit_{fp}.test.tsx", "vitest": "audit_{fp}.test.tsx",
               "node-test": "audit_{fp}.test.ts", "exunit": "audit_{fp}_test.exs"}
# The name a proof is stored under in an issue folder, and its language.
ISSUE_NAMES = {"rspec": ("proof_spec.rb", "ruby"), "pytest": ("proof_spec.py", "python"),
               "jest": ("proof_spec.test.tsx", "typescript"),
               "vitest": ("proof_spec.test.tsx", "typescript"),
               "node-test": ("proof_spec.test.ts", "typescript"),
               "exunit": ("proof_spec_test.exs", "elixir")}
# Config keys of a per-finding framework: (test command, directory, working directory).
FINDING_KEYS = {"jest": ("test_cmd_jest", "jest_dir", "jest_workdir"),
                "vitest": ("test_cmd_vitest", "vitest_dir", "vitest_workdir"),
                "node-test": ("test_cmd_node_test", "node_test_dir", "node_test_workdir")}
FINDING_DIR_DEFAULTS = {"jest": "app/javascript/__audit__", "vitest": "src/__audit__",
                        "node-test": "test/audit"}


def proof_plan(cfg: dict, ptype: str | None) -> dict:
    """How a proof of sketch type `ptype` runs under this config:
    {framework, test_cmd, spec_dir, workdir, file_template, issue_name, lang}.
    `test_cmd` is None when the framework is not configured (harness missing).
    A repo-wide sketch type (rspec, pytest, exunit) always means "the
    repository's own framework", whatever the sketch calls it."""
    proof = cfg.get("proof") or {}
    if ptype in FINDING_KEYS:
        cmd_key, dir_key, wd_key = FINDING_KEYS[ptype]
        framework = ptype
        test_cmd = proof.get(cmd_key) or None
        spec_dir = proof.get(dir_key) or FINDING_DIR_DEFAULTS[ptype]
        workdir = proof.get(wd_key) or ""
    else:
        framework = proof.get("framework") or "rspec"
        if framework not in REPO_FRAMEWORKS:
            raise ValueError(f"unknown proof.framework: {framework} "
                             f"(known: {', '.join(REPO_FRAMEWORKS)})")
        test_cmd = proof.get("test_cmd") or "bundle exec rspec {file}"
        spec_dir = proof.get("spec_dir") or "spec/audit"
        workdir = proof.get("workdir") or ""
    workdir = str(workdir).strip("/")
    issue_name, lang = ISSUE_NAMES[framework]
    return {"framework": framework, "test_cmd": test_cmd, "spec_dir": str(spec_dir).strip("/"),
            "workdir": workdir, "file_template": PROOF_NAMES[framework],
            "issue_name": issue_name, "lang": lang, "red_exit": red_exit(framework)}


def parse_log(text: str, framework: str = "rspec") -> dict:
    parser = PARSERS.get(framework)
    if parser is None:
        raise ValueError(f"unknown proof.framework: {framework} "
                         f"(known: {', '.join(sorted(PARSERS))})")
    return parser(text)


def gate_check(parsed: dict, pattern: str | None, green: bool) -> dict:
    out = dict(parsed)
    if not parsed["summary_found"]:
        gate_a, reason = False, "no_summary"
    elif parsed["errors_outside"] > 0:
        gate_a, reason = False, "errors_outside_examples"
    elif parsed["examples"] == 0:
        gate_a, reason = False, "zero_examples"
    else:
        gate_a, reason = True, None
    out["gate_a"] = gate_a

    if green:
        ok = gate_a and parsed["failures"] == 0
        out["green"] = ok
        out["reason"] = reason if not gate_a else (None if ok else "still_failing")
        out["ok"] = ok
        return out

    gate_b = False
    if gate_a:
        if parsed["failures"] < 1:
            reason = "zero_failures"
        elif pattern and not re.search(pattern, parsed["first_failure"], re.IGNORECASE):
            reason = "pattern_mismatch"
        else:
            gate_b = True
    out["gate_b"] = gate_b
    out["reason"] = reason
    out["ok"] = gate_a and gate_b
    return out


def normalize(text: str) -> str:
    text = re.sub(r"0x[0-9a-fA-F]+", "0xX", text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?"
                  r"(?:Z|[+-]\d{2}:?\d{2})?", "TS", text)
    text = re.sub(r"\b\d{2}:\d{2}:\d{2}\b", "TS", text)
    text = re.sub(r"\b\d+(?:\.\d+)?\s*(?:seconds?|ms)\b", "DUR", text)
    text = re.sub(r"\bin [\d.]+s\b", "in DUR", text)
    text = re.sub(r"^Finished in .*$", "", text, flags=re.M)
    text = re.sub(r"Randomized with seed \d+", "SEED", text)
    text = re.sub(r"Running ExUnit with seed: \d+", "SEED", text)
    text = re.sub(r"\(\d+(?:\.\d+)?(?:ms|s)\)", "(DUR)", text)
    text = re.sub(r"\bduration_ms:? [\d.]+", "duration_ms DUR", text)
    return text


def cmd_check(args) -> dict:
    parsed = parse_log(Path(args.log).read_text(encoding="utf-8", errors="replace"),
                       args.framework)
    return gate_check(parsed, args.pattern, args.green)


def cmd_compare(args) -> dict:
    p1 = parse_log(Path(args.log1).read_text(encoding="utf-8", errors="replace"),
                   args.framework)
    p2 = parse_log(Path(args.log2).read_text(encoding="utf-8", errors="replace"),
                   args.framework)
    if p1["failures"] != p2["failures"]:
        return {"deterministic": False,
                "reason": f"failure counts differ: {p1['failures']} vs {p2['failures']}"}
    if normalize(p1["first_failure"]) != normalize(p2["first_failure"]):
        return {"deterministic": False, "reason": "first failure message differs between runs"}
    return {"deterministic": True, "reason": None}


def cmd_finding_info(args):
    record = json.loads(Path(args.finding).read_text(encoding="utf-8"))
    if "record" in record and isinstance(record["record"], dict):
        record = record["record"]  # accept a full state entry too
    fingerprint = record.get("fingerprint")
    category = record.get("category")
    sketch = record.get("proof_sketch") or {}
    ptype = sketch.get("type", "rspec")
    pattern = sketch.get("expected_failure_pattern", "")
    if not fingerprint or not category:
        raise ValueError("finding record needs fingerprint and category")
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", fingerprint):
        raise ValueError("invalid fingerprint")
    if ptype not in PROOF_TYPES:
        raise ValueError("unknown proof type")
    if ptype != "http" and not pattern:
        raise ValueError(f"{ptype} proof requires proof_sketch.expected_failure_pattern")
    if not isinstance(pattern, str):
        raise ValueError("expected_failure_pattern must be a string")
    try:
        re.compile(pattern)
    except re.error as err:
        raise ValueError("invalid expected_failure_pattern") from err
    fix = record.get("fix_sketch") or ""
    has_fix = bool(isinstance(fix, str) and DIFF_RE.search(fix)
                   and DIFF_RE2.search(fix) and DIFF_RE3.search(fix))
    if has_fix and args.fix_out:
        Path(args.fix_out).write_text(fix if fix.endswith("\n") else fix + "\n",
                                      encoding="utf-8")
    info = {"fingerprint": fingerprint, "category": category, "type": ptype,
            "pattern": pattern, "has_fix": has_fix, "file": record.get("file") or ""}
    if args.shell:
        for key, var in [("fingerprint", "FP"), ("category", "CATEGORY"),
                         ("type", "PTYPE"), ("pattern", "PATTERN"), ("file", "FLAGGED")]:
            print(f"{var}={shlex.quote(str(info[key]))}")
        print(f"HAS_FIX={'1' if has_fix else '0'}")
        return None
    return info


FRAMEWORK_TITLES = {"rspec": "RSpec", "pytest": "pytest", "exunit": "ExUnit (mix test)",
                    "jest": "Jest", "vitest": "Vitest", "node-test": "node:test (node --test)"}


def harness_note(cfg: dict, fingerprint: str = "<fingerprint>", ptype: str | None = None) -> str:
    """Markdown telling a model role which proof frameworks this repository
    has, where a proof is saved and how it is run. With `ptype`, only the
    framework that finding uses."""
    def line(kind: str) -> str | None:
        plan = proof_plan(cfg, kind)
        if not plan["test_cmd"]:
            return None
        where = f"{plan['spec_dir']}/{plan['file_template'].format(fp=fingerprint)}"
        root = f"`{plan['workdir']}/`" if plan["workdir"] else "the repository root"
        return (f"- `{plan['framework']}` — {FRAMEWORK_TITLES[plan['framework']]}. Project directory: "
                f"{root}. The proof is saved as `{where}` there and run with "
                f"`{plan['test_cmd'].replace('{file}', where)}`.")
    if ptype and ptype != "http":
        lines = [line(ptype) or f"- `{ptype}` is not configured for this repository."]
    else:
        repo_line = line(None)
        front = [x for x in (line(k) for k in FINDING_FRAMEWORKS) if x]
        lines = ["Repository framework (backend code, the default `type`):", repo_line, "",
                 "Frontend frameworks (per finding, by `type`):"]
        lines += front or ["- none configured: a frontend claim cannot be proved here."]
    return "\n".join(lines)


def cmd_harness_note(args):
    import state
    print(harness_note(state.load_config(args.repo), args.fingerprint, args.type))
    return None


def cmd_proof_plan(args):
    import state
    plan = proof_plan(state.load_config(args.repo), args.type)
    plan["spec_file"] = f"{plan['spec_dir']}/{plan['file_template'].format(fp=args.fingerprint)}"
    if args.shell:
        for key, var in [("framework", "FRAMEWORK"), ("test_cmd", "TEST_CMD"),
                         ("workdir", "WORKDIR"), ("spec_file", "SPEC_FILE"),
                         ("red_exit", "RED_EXIT")]:
            print(f"{var}={shlex.quote(str(plan[key] or ''))}")
        return None
    return plan


def check_fix(args):
    """Only allow content edits to the tracked subject of this finding."""
    from paths import source_path
    cwd = Path(args.cwd).resolve()
    target = source_path(cwd, args.file)
    if not args.file or not target.is_file() or target.relative_to(cwd).as_posix() != args.file:
        raise ValueError("fix must modify the flagged file")
    git = ["git", "--literal-pathspecs", "-C", str(cwd)]
    tracked = subprocess.run([*git, "ls-files", "--error-unmatch", "--", args.file],
                             capture_output=True)
    if tracked.returncode:
        raise ValueError("fix must modify a tracked source file")
    stats = subprocess.check_output([*git, "apply", "--numstat", "-z", "--", args.patch])
    counts = stats.removesuffix(b"\0").split(b"\t", 2)
    if len(counts) != 3 or counts[2] != os.fsencode(args.file):
        raise ValueError("fix must touch only the flagged file")
    if subprocess.check_output([*git, "apply", "--summary", "--", args.patch]):
        raise ValueError("fix may only edit file content")


def cmd_run(args) -> dict:
    if args.scrub:
        allow = [a for a in args.allowlist.split(",") if a]
        env = {k: os.environ[k] for k in allow if k in os.environ}
    else:
        env = dict(os.environ)
    for kv in args.set or []:
        k, _, v = kv.partition("=")
        env[k] = v
    cmd = ["bash", "-c", args.cmd]
    isolated = False
    container = None
    if args.container_image:
        container = "habeas-proof-" + uuid.uuid4().hex
        cmd = ["docker", "run", "--name", container, "--rm", "--pull=never", "--network", "none",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "-v", f"{Path(args.cwd).resolve()}:/source:ro",
               "-w", "/work",
               "--entrypoint", "bash", "--", args.container_image, "-c",
               'cp -R /source/. /work/ && cd "/work/$2" && exec bash -c "$1"', "habeas",
               args.cmd, args.container_workdir or ""]
        isolated = True
    elif args.unshare == "auto" and sys.platform.startswith("linux") and shutil.which("unshare"):
        cmd = ["unshare", "-n", "--", *cmd]
        isolated = True
    with open(args.log, "wb") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, cwd=args.cwd, env=env,
                                start_new_session=True)
        try:
            rc = proc.wait(timeout=float(args.timeout))
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            if container:
                # Killing the Docker client does not terminate the container.
                subprocess.run(["docker", "rm", "--force", container], timeout=15,
                               stdout=log, stderr=subprocess.STDOUT)
            rc = 124
            log.write(f"\nprove.sh: hard timeout ({args.timeout}s) expired\n".encode())
    return {"exit": rc, "network_isolated": isolated}


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="prove_gates.py")
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p = sub.add_parser("check")
    p.add_argument("log")
    p.add_argument("--pattern", default=None)
    p.add_argument("--green", action="store_true")
    p.add_argument("--framework", default="rspec")

    p = sub.add_parser("compare")
    p.add_argument("log1")
    p.add_argument("log2")
    p.add_argument("--framework", default="rspec")

    p = sub.add_parser("finding-info")
    p.add_argument("finding")
    p.add_argument("--fix-out", default=None)
    p.add_argument("--shell", action="store_true")

    p = sub.add_parser("proof-plan")
    p.add_argument("--repo", required=True)
    p.add_argument("--type", default="rspec")
    p.add_argument("--fingerprint", required=True)
    p.add_argument("--shell", action="store_true")

    p = sub.add_parser("harness-note")
    p.add_argument("--repo", required=True)
    p.add_argument("--type", default=None)
    p.add_argument("--fingerprint", default="<fingerprint>")

    p = sub.add_parser("check-fix")
    p.add_argument("--cwd", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--patch", required=True)

    p = sub.add_parser("run")
    p.add_argument("--cwd", required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--timeout", required=True)
    p.add_argument("--cmd", required=True)
    p.add_argument("--container-image")
    p.add_argument("--container-workdir", default="")
    p.add_argument("--scrub", action="store_true")
    p.add_argument("--allowlist", default="")
    p.add_argument("--set", action="append", default=[])
    p.add_argument("--unshare", choices=["auto", "off"], default="off")

    args = ap.parse_args(argv[1:])
    try:
        result = {"check": cmd_check, "compare": cmd_compare,
                  "finding-info": cmd_finding_info, "check-fix": check_fix, "run": cmd_run,
                  "proof-plan": cmd_proof_plan, "harness-note": cmd_harness_note}[args.subcmd](args)
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"prove_gates: {e}", file=sys.stderr)
        return 1
    if result is not None:
        print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
