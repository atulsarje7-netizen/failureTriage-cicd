# CI failure triage

Python agent that labels failed CI runs (API pytest + Playwright UI) as flaky test, product bug, test bug, environment issue, or build break, then drafts a bug report.

This repo also contains a small demo shop used as the first target. The agent does not import from `app/` or `tests/`; repo-specific settings live in `triage.config.yaml`.

Python 3.13 or newer. CI runs on 3.13.

Local artifacts (`test-results/`, `playwright-report/`, `logs/*.log`, `app.db`, `playwright.db`) are gitignored and are not pushed.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[app,dev]"
```

UI tests also need Node:

```bash
cd tests/ui
npm install
npx playwright install chromium
```

## Run the application

From the repo root, with the venv activated:

```bash
source .venv/bin/activate
uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000
```

Open:

- UI: http://127.0.0.1:8000/catalog
- Login: http://127.0.0.1:8000/login
- Health: http://127.0.0.1:8000/health
- API docs: http://127.0.0.1:8000/docs

Default users: `alice` / `password` and `bob` / `password`.

HTML pages: `/login`, `/catalog`, `/basket`, `/checkout`, `/history`.  
JSON API (unchanged paths): `/products`, `/cart`, `POST /checkout`, `/orders`.

SQLite is created at `./app.db` when you run the app this way. Checkout approves payment in process unless `PAYMENT_URL` points at the payment stub.

## Docker Compose

Postgres replaces SQLite when you run the stack. The payment stub is a second service.

```bash
docker compose --profile app up --build
```

The shop listens on port 8000, Postgres on 5432 (`shop` / `shop` / database `shop`), and the stub on 8001. CI starts Postgres and the stub, then runs `python -m app.seed --reset` before tests so leftover rows cannot look like a product bug.

Local `pytest` still uses a temporary SQLite file. Set `USE_SHARED_DB=1` and `DATABASE_URL` to run those tests against Postgres.

## Fault scenarios

`faults/manifest.yaml` is the ground truth for injected failures: ten scenarios each for `product_bug`, `test_bug`, `flaky_test`, and `environment_issue`. A scenario is a patch and/or an environment, plus the tests that must fail and the tests that must still pass.

```bash
python -m faults list
python -m faults execute product-checkout-500
```

Exit 0 means the failure matched the manifest. The command reverts the patch when it finishes. Outcome files land in `test-results/scenario/`.

GitHub Actions workflow **Fault scenario** takes a scenario id. The run is red on purpose, including when the failure matched, so the run is a failed CI run with downloadable artifacts. `test-results/scenario/scenario.json` carries the expected label. `outcome.json` says whether it matched.

**Label pack demo** (`.github/workflows/label-pack.yml`) is one pipeline that stacks independent product and test patches (no env faults that fight product), runs API + UI, triages them, then runs a `build_break` lint demo and writes a single tagged `triage-report.md` (job summary + artifact). The workflow finishes **green** when the injected failures matched and the report was written (it does not use `--ci` / `faults gate`). It runs on push/PR to the fault/triage paths, or via **Actions → Label pack demo → Run workflow**.

```bash
python -m faults list-packs
python -m faults execute-pack label-demo
```

## Evidence collector

The `triage` package turns a failed CI run into one evidence bundle JSON. It does not import from `app/` or `tests/`; paths and flow rules live in `triage.config.yaml`.

From local artifacts (after a scenario or a CI download):

```bash
source .venv/bin/activate
triage collect local --out bundles/local-evidence_bundle.json
```

From a GitHub Actions run id (`GITHUB_TOKEN` or `GH_TOKEN` required):

```bash
triage collect run 123456789 --repo owner/failureTriage-cicd --out bundles
```

The bundle includes normalised API (JUnit) and UI (Playwright JSON) results with `flow_id` and layer, per-flow API/UI outcomes, HTTP calls from API exchanges and Playwright traces, step conclusions from the Actions API, run totals, and an examined-N-of-M count. Tests that never ran are listed separately from failures.

Collector unit tests use saved fixtures under `tests/triage/fixtures/`.

## Rule-based triage

`triage run --bundle` labels a saved bundle without a model. A whole-run outage (every executed test failed with the same connection or authentication error, or install failed before tests ran) becomes one `environment_issue`. Other failures are grouped by a normalised signature (exception type and first project frame, with line numbers and ids removed) inside each `flow_id`.

### Labels

| Label | Meaning |
| --- | --- |
| `product_bug` | Real product defect. Rules only assign this when **API and UI both fail** on the same flow (`cross-layer`). |
| `test_bug` | The test (or test-only diff) is wrong: e.g. broken selector with a non–product-UI-only diff, or API failure when the diff only changes tests. |
| `flaky_test` | Intermittent failure under the **5-run rule on main** (see below). Same-run retries alone are not enough. |
| `environment_issue` | Infra/config/auth/dependency outage (whole-run connection/auth failure, bad registry/image pull, login auth with no code change, and similar). |
| `build_break` | Pre-test install, lint, or build broke because of a pin, lint, or Dockerfile change (fix on the PR; no draft bug). |
| `needs_human` | Rules abstain: evidence is ambiguous (single-layer failure with a product diff, UI 5xx while API passed, budgets exceeded, etc.). |

### History tags (5-run rule on main)

For five consecutive runs on `main`/`master` (oldest → newest; run 5 = current failure):

| Tag | Pattern | Meaning |
| --- | --- | --- |
| `flaky` / label `flaky_test` | ≥2 P↔F transitions, or current signature matches an earlier failure after a pass (e.g. `F → P → P → P → F`) | Unstable test; not treated as a new regression. |
| `regression` | Clean break: `P → P → P → P → F` or `P → P → P → F → F` (no earlier failures in the window) | Newly broken after a green streak. |
| `broken` | `F → F → F → F → F` | Continuously failing / unfixed. |

These tags apply to the verdict for the test whose history matches the pattern; they are not spread to other tests on the same flow. The current run is counted once, even if its run ID is already present in history.

### Layer matrix (how labels are chosen)

- API and UI both fail on a flow: `product_bug` with `cross-layer` (this is the only rules path that labels `product_bug`).
- UI fails and the API on that flow passes: `test_bug` for a missing selector when the diff is not product-UI-only; a product-UI-only selector miss abstains. Other single-layer UI failures with a product diff abstain — they are not auto-labelled `product_bug`. A UI failure that saw HTTP 5xx while the API passed abstains. When login is an environment auth failure and the diff changes no product or test code, later UI failures are the same `environment_issue`.
- API fails and the UI passes, or the UI did not run: `test_bug` when the diff only changes tests; otherwise abstain (`needs_human`) rather than guessing `product_bug` from the diff alone.
- Mixed same-SHA verify reruns can still support `flaky_test`; same-run fail-then-pass retries cannot.

```bash
triage run --bundle bundles/local-evidence_bundle.json --out bundles/verdicts.json
triage smoke --execute --out bundles/smoke
triage smoke --bundles bundles/smoke --out bundles/smoke
```

`triage smoke` prints the scenarios whose label missed `faults/manifest.yaml`. Abstains are listed separately from mismatches. The command exits 0 when every scenario received a verdict or an abstain. Saved bundles, verdicts, and the run trace land under `bundles/smoke/<scenario-id>/`. The bundle field `changes` is the classed diff (`product`, `product_ui`, `test`, `config`, `infra`, `dependency`).

## LLM triage (Iteration 6)

Rules still settle clear cases. Ambiguous ones go through a Gemini tool loop that can read tests, diffs, flows, steps, and redacted logs. Citations are checked against the bundle. Past `thresholds.max_tool_calls` the agent returns `needs_human`.

Put the API key in a **local** `.env` only (gitignored). Copy `.env.example` and fill `GEMINI_API_KEY`. Never commit `.env` or put the key in `triage.config.yaml`.

```bash
cp .env.example .env   # then edit locally
triage run --bundle bundles/local-evidence_bundle.json --engine llm --out bundles/verdicts-llm.json
triage smoke --bundles bundles/smoke --engine llm --out bundles/smoke-llm
```

## Bug drafts and publishing (Iteration 8)

`triage run` writes one self-sufficient draft per failure cluster to `drafts.json` (run id, tests, signature, environment, severity, reproduction). Severity is rule-based. `build_break`, `needs_human`, and `flaky_test` are skipped for draft issues (flaky may still appear in the PR summary). Issue create/update is refused outside the publish step.

```bash
triage run --bundle bundles/local-evidence_bundle.json --out bundles/verdicts.json
triage run --bundle bundles/local-evidence_bundle.json --publish --dry-run --pull 123
triage publish --drafts bundles/drafts.json --dry-run --pull 123
```

`.github/workflows/triage.yml` runs when CI fails: a collect/classify job (read-only `actions`) drafts bugs, then a publish job (issues / PR write only) posts the summary and opens `triage:draft` issues.

Pre-test install, lint, and build failures are labelled by cause: unreachable registry or image pull is `environment_issue`; a change that broke the pin, lint, or Dockerfile is `build_break` (fix in the PR, no draft bug).

## Hardening (Iteration 9)

Cross-run history lives in SQLite (`.triage/history.db`). Flakiness is `min(passes, failures) / total runs`; drafts may recommend quarantine, but the agent never quarantines a test. Every classify/publish writes an audit JSONL line with evidence and versions. Cost and latency budgets in `triage.config.yaml` stop the LLM loop cleanly with `needs_human` when exceeded.

```bash
triage feedback --verdicts bundles/verdicts.json --cluster <id> --label product_bug --reviewer you
triage feedback --verdicts bundles/verdicts.json --test-id tests/api/test_orders.py::test_checkout --label flaky_test --confirm
```

## Reuse on another repo (Iteration 10)

The agent installs without the demo shop:

```bash
python -m pip install "failure-triage @ git+https://github.com/atulsarje7-netizen/failureTriage-cicd.git@main"
# or: docker build -f Dockerfile.triage -t failure-triage:0.10.0 .
```

Point another pipeline at it with `triage.config.yaml` plus the reusable workflow `.github/workflows/reusable-triage.yml`. Onboarding (required artifacts and config fields) is in [docs/onboarding.md](docs/onboarding.md). The throwaway second layout under [examples/second-repo](examples/second-repo) is triaged with config changes only; `tests/triage/test_reuse.py` is the automated proof.

## Run Python tests

From the repo root, with the venv activated:

```bash
source .venv/bin/activate
pytest
```

This runs both the FastAPI tests in `tests/api/` and the agent tests in `tests/triage/`. To run only the API tests, use `pytest tests/api`. CI writes JUnit XML as:

```bash
mkdir -p test-results/api logs
APP_LOG_PATH=logs/app.log pytest -q tests/api --junitxml=test-results/api/junit.xml
```

To generate failure artifacts (JUnit, app log, captured request/response) without making the default suite red:

```bash
APP_LOG_PATH=logs/app.log DEMO_FAIL=1 pytest -q tests/api --junitxml=test-results/api/junit.xml
```

Then look at `test-results/api/junit.xml`, `logs/app.log`, and `test-results/api/exchanges/`. Passwords and tokens in those exchange files are redacted.

## Run UI tests

Playwright Test (TypeScript, page objects in `tests/ui/pages/`). It starts the app itself.

```bash
cd tests/ui
npx playwright test
```

To generate a JSON report, screenshot, and `trace.zip`:

```bash
cd tests/ui
DEMO_FAIL=1 npx playwright test
npx playwright show-trace test-results/**/trace.zip
```
