# Straph

**Graph-based Intrusion Detection System (IDS) for multi-step authorization and business workflow abuse.**

Straph models legal API state machines from OpenAPI specifications and observed traffic, tracks per-object lifecycle state in real time, and deterministically detects business logic attacks (BOLA, BFLA, skipped steps, out-of-order execution, replays, and concurrent race conditions) with actionable missing-step explanations and non-interfering ML alert ranking.

---

## Architecture

```text
Client ─▶ Gateway (FastAPI :8000) ─▶ Target App (:8001)
             │  ├─ RateLimitMiddleware (Redis / Token Bucket)
             │  └─ EventInterceptorMiddleware (subject + resource extraction)
             ▼
       Kafka (api.events)
             ▼
       Detector Worker ──▶ Instance Store (In-Memory / Redis)
             │             Workflow Model Tables (Neo4j / JSON)
             │             Deterministic Classifier (R0–R5)
             ▼
       SQLite Alerts Store (WAL, /data/alerts.db)
             ├──▶ Ranker Service (GBDT / Rule fallback → rank_score, H2 non-interfering)
             └──▶ Security Dashboard (FastAPI + Jinja2 :8080 → Triage UI & JSON API)
```

---

## Detection Rules

| Rule | Label | OWASP BLA | Description |
| :--- | :--- | :---: | :--- |
| **R0** | `IDENTITY_MISMATCH` | BLA9 | Cross-object ownership (BOLA) or unauthorized role (BFLA) violation |
| **R1** | `REPLAYED` | BLA5 | Repeated execution of a single-use / one-shot operation (e.g. double refund) |
| **R2** | `SKIPPED` | BLA6 | Valid source state is reachable ahead; reports shortest missing-step path |
| **R3** | `OUT_OF_ORDER` | BLA6 | Illegal transition with no valid forward path (e.g. address edit after ship) |
| **R4** | `UNMODELED` | BLA10 | Operation or resource type not present in the active workflow model |
| **R5** | `COLLISION` | BLA3 | Stage 4 sliding-window concurrent collision (same one-shot, conflicting ops, or cross-identity) |

---

## Repository Layout

- `contracts/` — JSON Schema contracts (`event.schema.json`, `alert.schema.json`, `model.schema.json`) and reference workflow models (`model_checkout.json`, `model_transfer_2fa.json`).
- `services/gateway/` — FastAPI reverse proxy, rate limiting, JWT/header identity extraction, and Kafka event producer/consumer.
- `services/model_builder/` — OpenAPI parser, k-tails state merging, trace refiner, conflict annotator, Neo4j loader & atomic version updater.
- `services/detector/` — Deterministic workflow classifier (`R0–R5`), BFS shortest-path tables, deduplication, SQLite WAL alert store, and Kafka worker.
- `services/ranker/` — Leak-free feature extraction, GBDT priority ranker with `RuleSeverityScorer` fallback, and strict H2 non-interference checks.
- `services/dashboard/` — Read-only FastAPI triage UI and contract-validated JSON API (`/alerts`, `/instances`, `/ui`).
- `services/evaluation/` — Vulnerable checkout & 2FA bank transfer target apps, attack/benign generators, sequence baselines (Markov, N-gram, Trace-Invariant), and benchmark runner.
- `scripts/` — Infrastructure readiness, Neo4j model loader, live traffic/demo drivers, and governance verification.
- `tests/` — Contract, unit, integration, property-based, and infrastructure test suites.

---

## Quickstart

### 1. Local Development & Tests

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -e ".[dev]"

ruff check .
ruff format --check .
pytest
```

### 2. Prototype Evaluation Benchmark

Run the comparative evaluation against N-Gram, First-Order Markov, and Trace-Invariant baselines:

```bash
python -m services.evaluation.run_prototype_eval
```

### 3. Docker Compose Stack

```bash
cp .env.example .env
# Edit .env with local credentials and KAFKA_CLUSTER_ID
make up
make load-checkout-model
make demo-prototype
```

| Service | Local URL |
| :--- | :--- |
| API Gateway | `http://127.0.0.1:8000` |
| Target App | `http://127.0.0.1:8001` |
| Security Dashboard UI | `http://127.0.0.1:8080/ui` |
| Neo4j Browser | `http://127.0.0.1:7474` |

Tear down the stack with `make down`.

---

## CI / CD

- **CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)):** Runs `ruff check`, `ruff format --check`, contract/infra tests, and the full `pytest` suite on pushes and pull requests to `main`.
- **CD ([.github/workflows/cd.yml](.github/workflows/cd.yml)):** Verifies repository governance, full tests, the 100% recall prototype evaluation gate, and `docker compose config`, then builds all 5 service container images (`gateway`, `detector`, `ranker`, `dashboard`, `target-app`) and publishes them to GHCR on `main` pushes and `v*` tags.
