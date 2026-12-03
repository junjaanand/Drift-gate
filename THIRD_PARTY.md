# Third-Party Components & Credits

Per the Zyrelyx Global AI Hackathon rules requiring proper disclosure and attribution of all third-party open-source libraries, models, and tools:

## Backend Dependencies (Python / `uv`)
| Package | Version | License | Purpose |
| :--- | :--- | :--- | :--- |
| `fastapi` | `0.165.0` | MIT | Async API & SSE framework |
| `uvicorn` | `0.55.0` | BSD-3-Clause | ASGI server |
| `pydantic` / `pydantic-settings` | `2.14.4` / `2.16.3` | MIT | Strict canonical schema validation & config |
| `sqlalchemy` / `asyncpg` | `2.1.9` / `0.32.0` | MIT / Apache-2.0 | Async PostgreSQL 16 ORM & driver |
| `alembic` | `1.20.1` | MIT | Database schema migrations |
| `orjson` | `3.13.0` | Apache-2.0 / MIT | Fast JSON handling |
| `jsonschema` | `4.26.0` | MIT | Runtime & constrained Author JSON Schema validation |
| `httpx` | `0.29.0` | BSD-3-Clause | Async HTTP client (delivery, LLM, GitHub, docs fetch) |
| `cryptography` | `51.0.0` | Apache-2.0 / BSD | Fernet secret encryption at rest |
| `structlog` | `26.1.0` | Apache-2.0 / MIT | Structured JSON logging |
| `prometheus-client` | `0.26.0` | Apache-2.0 | `/metrics` instrumentation |
| `pytest` / `pytest-asyncio` | `9.2.0` / `1.5.0` | MIT / Apache-2.0 | Automated unit & integration test suite |
| `hypothesis` | `6.170.27` | MPL-2.0 | Property-based testing for DSL totality |
| `ruff` / `pyright` / `import-linter` | `0.17.6` / `1.1.414` / `2.17` | MIT / BSD-2-Clause | Linting, typechecking, layer boundary enforcement |

## Frontend Dependencies (`web/`)
| Package | Version | License | Purpose |
| :--- | :--- | :--- | :--- |
| `react` / `react-dom` | `^18.3.1` | MIT | Mission Control SPA UI |
| `vite` / `@vitejs/plugin-react` | `^5.4.11` / `^4.3.4` | MIT | Fast frontend bundler |
| `typescript` | `~5.6.2` | Apache-2.0 | Strict static typing |

## Infrastructure & External Models
- **PostgreSQL 16** (PostgreSQL License) — Single source of truth, `FOR UPDATE SKIP LOCKED` queue, `LISTEN/NOTIFY` SSE.
- **Caddy 2** (Apache-2.0) — Reverse proxy, automatic TLS, single-origin SPA hosting.
- **Load Testing (`k6`)** (AGPL-3.0) — Optional load test runner (`deploy/loadtest.js`).
- **LLM Providers (Configurable at runtime via `LLM_PROVIDER`):** Anthropic Claude / OpenAI / Google Gemini APIs (used strictly behind `ResilientLLMClient` with observed-path JSON Schema constraints; zero pre-trained model weights bundled).

## Originality Declaration
All DriftGate application logic, DSL interpreter, Cartographer Hungarian matcher, subprocess verification sandbox, state machine, frontend SPA, and simulator/eval suites were engineered during the Dec 1 – Dec 7, 2026 sprint window.
