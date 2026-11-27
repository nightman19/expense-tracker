# Learnings

This project was built by hand-typing every file from a working reference,
rather than copy-pasting. The point was to actually read each line while
writing it. That process surfaced a handful of real bugs — not staged for
teaching purposes, just the normal cost of typing instead of pasting. Each
one turned out to be worth understanding properly rather than just fixing
and moving on, so they're recorded here.

## 1. `scope="modeule"` — a typo pytest refused to guess around

**Symptom:** `Fixture 'client' from test_api.py got an unexpected scope value 'modeule'`

**Cause:** `@pytest.fixture(scope="modeule")` instead of `scope="module"`.

**Lesson:** pytest treats `scope` as an enum of exact strings, not a fuzzy
match — a typo there fails loudly at collection time, before any test even
runs. Good failure mode: it's impossible to miss, but the error message
doesn't say "did you mean module?", so it still takes a second to spot.

## 2. `from app.database import database` — importing a name that doesn't exist

**Symptom:** `ImportError: cannot import name 'database' from 'app.database'`

**Cause:** `database.py` exports a function called `init_db`, not an object
called `database`. Easy mix-up: the *module* is named `database`, but
nothing *inside* it is.

**Lesson:** Python's import error tells you exactly what's missing and from
where — worth reading literally rather than assuming the bug is somewhere
more complicated. This one had a one-line fix once diagnosed.

## 3. `response_model="Category"` — a quoted string where a class was expected

**Symptom:** A cryptic Pydantic error at `/openapi.json`, not at import time
or at request time:
```
PydanticUserError: `TypeAdapter[typing.Annotated[ForwardRef('Category'), ...]]`
is not fully defined; you should define ... and all referenced types, then
call `.rebuild()` on the instance.
```

**Cause:** `@router.get("/{category_id}", response_model="Category")` — the
quotes turn `Category` into a *string*, which Pydantic interprets as an
unresolved forward reference, rather than the actual imported class.

**Lesson:** this bug didn't show up in `pytest` at all — the test suite
happily passed, because none of the tests ever hit `/openapi.json`, and
FastAPI only tries to *generate* the full OpenAPI schema lazily, on first
request to `/docs` or `/openapi.json`. This is a good example of why "tests
pass" and "the app fully works" aren't the same claim — schema generation is
a separate code path from request handling, and it only gets exercised by
actually loading the docs UI.

## 4. `/budget` vs `/budgets` — a router prefix typo that cascaded into two failures

**Symptom:** Two unrelated-looking test failures at once:
- `assert False is True` on an `over_budget` check
- `assert 404 == 409` on a duplicate-budget check

**Cause:** `APIRouter(prefix="/budget", ...)` (singular) instead of
`"/budgets"` (plural). Every request to `/budgets` 404'd, so no budget was
ever actually created — the first failure was budget math silently defaulting
to "no budget," and the second was the duplicate-check test hitting a 404
instead of the 409 it expected, because there was nothing to be a duplicate
*of*.

**Lesson:** when two seemingly-unrelated tests fail at the same time, look
for a shared dependency between them before debugging each in isolation.
Both tests here depended on `POST /budgets` succeeding; neither failure
message mentioned routing at all, but the actual bug was one character in
one string.

## 5. Stale SQLite state across live-process test reruns (hit twice)

**Symptom:** Tests that passed on a fresh run started failing with
`KeyError: 'name'` / `KeyError: 'id'` on rerun — the *same* tests, no code
changes in between.

**Cause:** `test_mcp_server.py` calls the MCP server, which calls an
*already-running, separate* `uvicorn` process over HTTP. Unlike
`test_api.py` (which can wipe its own SQLite file before each run because it
imports the app directly), `test_mcp_server.py` has no way to reach into
that other process's database. Category names created by a previous test run
were still there, so `create_category` correctly returned a `409` conflict
— and the test then tried to read `["name"]` off an error dict.

**Lesson:** testing against a live, separately-running process is a
different testing shape than testing against an in-process app — state
persists between runs in a way that's easy to forget about, especially right
after getting used to `test_api.py`'s self-cleaning fixture. The fix each
time was mundane (stop `uvicorn`, delete `expenses.db`, restart) — the real
value was recognizing the *pattern* on the second occurrence rather than
re-diagnosing from scratch.

## 6. A missing fixture that pytest reported with total clarity

**Symptom:** `fixture 'mcp_client_with_notifications' not found`, with
pytest listing every fixture it *did* know about.

**Cause:** the fixture function simply wasn't in the file — either never
typed, or dropped during editing.

**Lesson:** this is close to a best-case error message: pytest doesn't
guess, doesn't partially run, and tells you exactly what's missing plus
what's available instead. Confirming a fixture actually exists in the file
(`grep -n "def mcp_client" test_mcp_server.py`) settled it in one command,
rather than re-reading the whole file top to bottom.

## 7. Combining both test files in one `pytest` invocation broke the second one

**Symptom:** Running `pytest test_api.py test_mcp_server.py` in a single
command — instead of the two separate commands the README recommends —
produced 10 failures in `test_mcp_server.py` with `JSONDecodeError:
Expecting value`, even though both files pass cleanly on their own.

**Cause:** both test files hardcode the same relative path,
`sqlite:///./expenses.db` (inherited from `app/database.py`). `test_api.py`'s
fixture deletes that file on teardown as part of keeping its own runs
repeatable. When both files run in one pytest session, that teardown fires
*after* `test_api.py`'s tests finish but *while* the separately-running
`uvicorn` process (which `test_mcp_server.py` depends on) still has that same
file open — pulling the file out from under a live process it doesn't own.

**Lesson:** this is the same underlying issue as #5 (shared file state across
processes), but from the opposite direction — instead of *stale* data
causing a collision, here it's a *deletion* racing a process that's still
using the file. Two tools sharing a hardcoded resource path is fine as long
as only one of them is ever managing that resource's lifecycle at a time;
running both test suites together violated that assumption in a way neither
file's fixture was written to expect.

## 8. `test_api.py`'s fixture is SQLite-specific — discovered by actually running it against Postgres

**Symptom:** while verifying the Postgres-ready `database.py` change against
a real local Postgres instance, the full suite passed cleanly on the first
run — then failed with `KeyError: 'id'` on the *second* run against the same
database, with no code changes in between.

**Cause:** `test_api.py`'s fixture resets state by deleting `expenses.db` —
a SQLite-only operation. It has no equivalent for Postgres, so category
names created by the first run (`"Food"`, `"Rent"`, etc.) were still present
on the second, and `create_category` correctly returned a `409` conflict for
data the test wasn't expecting to find.

**Lesson:** this is the same underlying pattern as #5 and #7 (test fixtures
built around one backend's specific reset mechanism don't generalize for
free to a different backend), but it's worth its own entry because of *how*
it surfaced: not from a bug report, but from deliberately running the same
verification twice against a real Postgres instance while preparing a
deployment guide, specifically to confirm the new `DATABASE_URL` code path
actually worked end-to-end rather than just reading correctly. Truncating
the tables and rerunning confirmed the underlying code was fine — the
failure was entirely about test isolation, not application logic. The
practical consequence: `test_api.py` must never be pointed at a real
production `DATABASE_URL` (like a live Neon database) without a proper
Postgres-aware reset, or it will leave real leftover test data behind with
nothing cleaning it up.

## 9. A CORS "fix" that silently did nothing — computed but never used

**Symptom:** while hand-typing a change to add environment-driven CORS
configuration, the code read `CORS_ORIGIN` (singular) from the environment,
correctly parsed it into a Python list called `allow_origins` — and then
passed a completely different, hardcoded `origins` list into the actual
`CORSMiddleware` call. The computed value was never used anywhere.

**Cause:** two similarly-named variables (`allow_origins` vs. `origins`)
doing different jobs, with the wrong one wired into the one place that
mattered. Nothing crashed, nothing errored — the code just silently didn't
do what it looked like it did.

**Lesson:** this class of bug is more dangerous than a typo that throws an
exception, precisely because it doesn't announce itself. Setting
`CORS_ORIGINS` on the deployed backend would have appeared to work (no
error, no warning) while having zero actual effect — the failure would only
have shown up later as a confusing CORS error in a browser console, with no
obvious link back to "the env var I set is being ignored." Worth specifically
checking, any time a computed value exists, that it's the *same* value
actually passed to the thing that uses it — not just that a value was
computed.

## 10. Two test files silently interfering when run in the same process

**Symptom:** `test_auth.py` (new, testing API key authentication) passed
11/11 on its own. `test_api.py` passed 11/11 on its own. Run together in one
`pytest test_auth.py test_api.py` command: 11 of `test_api.py`'s tests
failed with `401 Unauthorized`.

**Cause:** `test_auth.py` needs the app imported *after* `API_KEY` is set in
the environment (auth.py reads it once, at import time), so its fixture
sets the env var and force-reloads `app.auth`, `app.database`, and
`app.main` via `importlib.reload()`. Python caches imported modules in
`sys.modules` for the life of the process — once reloaded with
`API_KEY="test-secret-key"` set, every subsequent `from app.main import
app` in the *same process* gets that already-configured instance, auth
switched on, even in a completely different test file that never touched
`API_KEY` itself.

**Lesson:** this is the same underlying category as #7 (shared process
state across test files), but from a new angle — #7 was about a shared
*file* two processes both touched; this is about a shared *Python module
cache* within a single process. Any test file that needs to reload the app
with different configuration (different env vars affecting module-level
code) is implicitly making a promise that it must be run in its own process
to stay isolated. The practical rule going forward: **always run
`test_auth.py` as its own separate `pytest` invocation**, never combined
with `test_api.py` or `test_mcp_server.py` in one command — confirmed
working correctly when run separately; confirmed silently breaking the
other suite when combined.

---

## 11. `auth_dependency` defined, never attached — security that was only on paper

**Symptom:** after deploying, `curl` against `/categories` with *no* API key
returned `200`, even though `API_KEY` was set on Render and `app/auth.py` was
correct. The live app was serving real data to anyone.

**Cause:** `main.py` created `auth_dependency = [Depends(verify_api_key)]` and
then registered the routers with plain `app.include_router(categories.router)`
— the `dependencies=auth_dependency` argument had been dropped while retyping.
Nothing crashed or warned; the variable simply sat unused.

**Lesson:** the second occurrence of the pattern in #9 (a value computed but
never passed to the thing that uses it), this time on a security control, where
silence is dangerous. Two habits came out of it: verify a protection from the
*outside* (a real request with no key must get `401`, not "the code looks
right"), and keep a test that fails if a route is ever left unprotected —
`test_auth.py` now covers the period-budget routes too, so a forgotten
`dependencies=` fails the suite instead of shipping.

---

## A protocol quirk worth remembering (not a bug — just non-obvious)

MCP tool results carry data two different ways depending on the tool's
return type:

- **dict-returning tools** — the full JSON lands in `result.content[0].text`,
  a single text block.
- **list-returning tools** — FastMCP emits *one content block per list item*,
  not one block containing the whole array. The reliable structured version
  of the full list lives in `result.structuredContent["result"]` instead.

This only became visible by testing against real multi-item data (a
single-category list looked identical either way, at first) — worth a
reminder that a test fixture with exactly one item can hide a bug that a
fixture with two items would immediately reveal.

Resources don't have this split — `read_resource(...).contents[0].text` is
always exactly what the function returned, since resources here are built to
return an explicit JSON string rather than relying on FastMCP to infer a
return type.