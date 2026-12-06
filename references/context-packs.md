# Context pack recipes (plan 7.4 / 8.3)

A context pack is the expert's entire view of the repository: the candidate,
the flagged code, and the minimum surrounding evidence needed to validate or
reject. Packs are built mechanically by `scripts/contextpack.py` — experts
never assemble their own context in scripted mode.

## Always included (v1, implemented)

1. **Candidate metadata** — the full candidate record as JSON.
2. **Flagged file** — in full when <= 400 lines; otherwise a 400-line window
   centered on the flagged range (the flagged lines are never cut, even if
   the range itself exceeds 400 lines). Rendered with 1-based line numbers.
3. **Callers** — for each defining symbol of the flagged lines (when the
   flagged range contains no definition, the innermost enclosing definition
   above it is used): `git grep -n --untracked` across the repo, up to 5 call
   sites per symbol, each with 5 lines of context on both sides. Definition
   lines, comment-only lines, and hits inside the flagged range are skipped.
   `scope.exclude` paths from config are excluded from the search.
   Definitions are recognized by file type:
   - Ruby (and the fallback, which also covers Python): `def x`,
     `def self.x`, `class X`, `module X`.
   - Elixir (`.ex`, `.exs`, `.heex`, `.eex`): `def`, `defp`, `defmacro`,
     `defguard`, `defdelegate` by name; `defmodule A.B.C` by its last segment
     (`C`), which is how aliased callers write it. Callers are searched in
     Elixir files only.
   - JavaScript / TypeScript (`.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, ...):
     `function x`, `class X`, and `const x =` bound to a function, arrow
     function or component wrapper (`memo`, `forwardRef`), with or without
     `export`. Callers are searched in JS/TS files only.
4. **Proof harness** — which proof frameworks the operator configured, where
   a proof is saved and the command that runs it, so a sketch names a
   framework that exists.

A file's **project** is the nearest ancestor directory holding its manifest
(`mix.exs` for Elixir, `package.json` for JS/TS, otherwise `Gemfile`,
`pyproject.toml`, ...). The extras below are looked up there, so a repository
with `backend/` and `frontend/` works without configuration.

## Per-domain extras (v2, implemented)

- `expert-db`: schema sections for any table named by the flagged file
  (model class names and `app/models/` paths tableized, plus explicit
  `self.table_name`), from `db/schema.rb` or — decide-and-note extension —
  `db/structure.sql`; plus the 3 most recent migrations touching those
  tables. Elixir: the tables are the file's own `schema "name"` and the
  Ecto schemas it queries or builds (`from s in Session`, `%Session{}`,
  `Repo.get(Session, ...)`, tableized); schema sections come from
  `priv/repo/structure.sql` when it exists, migrations from
  `priv/repo/migrations/*.exs`.
- `expert-security`: the auth/authz files (config `packs.security_globs`;
  default: Rails `app/controllers/application_controller.rb`,
  `app/policies/**`, `config/initializers/*auth*`; Phoenix
  `lib/*_web/router.ex`, `lib/*_web/plugs/**`, `lib/*_web/endpoint.ex`; React
  `src/auth/**`; capped at 8 files). Globs are tried from the repository root
  and from the flagged file's project; the flagged file itself is not
  repeated.
- `expert-tests`: existing specs whose path mirrors the flagged file
  (`app/x/y.rb` -> `spec/x/y_spec.rb`, `lib/` both `spec/lib/` and `spec/`).
  Elixir: `lib/x/y.ex` -> `test/x/y_test.exs`, else `test/**/y_*_test.exs`.
  JS/TS: `y.test.*` / `y.spec.*` next to the file, in a sibling `__tests__/`,
  or under the project's `test/`, `tests/` or `__tests__/` (first two found).

## Routing (used by run.sh since v2; unknown routes fall back to expert-backend)

| Condition | Route |
|---|---|
| `category: security` | `expert-security` |
| `category: test-gap` | `expert-tests` |
| `category: bug` AND (path matches `app/models`, `db/`, `priv/repo/`, `*repository*` OR the snippet contains SQL OR, in an Elixir file, Ecto calls: `Repo.x`, `Ecto.Multi`, `from x in Y`) | `expert-db` |
| everything else | `expert-backend` |

## Budget

Hard cap ~1500 lines per pack. Truncation order: caller sites first (dropped
from the end), then migrations, then schema sections, then auth/mirror-spec
extras — each drop noted in the pack. The flagged-file window and candidate
metadata are never truncated.
