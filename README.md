# TrustTable

TrustTable is a school timetable studio built for the **AI-Assisted Mathematical Problem Solving and Evidence Verification Platform**. The FastAPI backend and React client extract, review, generate, and independently verify school timetables.

## Scope

The application starts with mock models by default. Live deployments offer three independent timetable workspaces: Gemini, GPT-OSS on Groq, and Qwen on Groq. On Windows, run `Start-TrustTable.cmd` to open the protected local HTTPS profile.

## Requirements

- Python 3.12+
- Git

## Project layout

```text
src/taip/
  common/                     Shared immutable data contracts
  problem_management/         Constraint editing and versioning (Command, Memento)
  ai_integration/             AI provider adapters (Adapter, Factory Method)
  mathematical_verification/  Independent checks (Strategy, Chain of Responsibility)
  benchmark/                  Independent evaluation (Template Method, Observer)
  orchestration/              Execution workflow (Facade, State)
  application/                FastAPI workflow and expiring in-memory sessions
frontend/                     React timetable studio
docs/                         Module boundaries and collaboration rules
tests/                        Structural contract tests
```

## Local checks

From the repository root:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
python -m compileall -q src tests
```

On Windows PowerShell, set the import path with `$env:PYTHONPATH = "src"` before the unittest command, or install the project locally using `python -m pip install -e .`.

## Non-functional load test

Run the repeatable API load profile against deterministic mock providers and save the configuration and response-time results as JSON. See [Mock mode load test](docs/LOAD_TESTING.md).

## Local application (Lab 06)

The API uses deterministic mock providers by default. Sessions and all three model workspaces live in a thread-safe in-memory repository, expire after two hours without activity, and are cleared when the server restarts. There is no account system or persistent database.

Install test tooling with `uv sync --extra test` before running the unit and API tests.

Run the tests with `uv run --extra test python -m unittest discover -s tests -v`.

Measure timetable verification coverage with pytest-cov:

```bash
uv run --extra test pytest tests/mathematical_verification -q \
  --cov=taip.mathematical_verification.timetable_verifier \
  --cov=taip.mathematical_verification.timetable_strategies \
  --cov=taip.mathematical_verification.timetable_chain \
  --cov=taip.mathematical_verification.timetable_audit \
  --cov-report=term-missing \
  --cov-report=html \
  --cov-fail-under=80
```

The terminal report shows the test count and coverage by source file. The HTML report is written to `htmlcov/index.html`.

### Mock-mode load test

Install the load-test tool with `uv sync --extra test --extra load`. Start the default mock API from the repository root:

```bash
uv run uvicorn taip.application.api:app --host 127.0.0.1 --port 8000
```

In another terminal, run a 60-second test with 10 concurrent users and a 2-user-per-second ramp-up:

```bash
uv run --extra test --extra load locust \
  -f tests/load/locustfile.py \
  --host http://127.0.0.1:8000 \
  --headless -u 10 -r 2 -t 60s --only-summary
```

Each user creates one session and exercises extraction, confirmation, solving, and verification for each deterministic mock model, then repeatedly compares results. Reusing one session per user keeps the load within the in-memory session limit. Record Locust's request count, failures, throughput, and response-time percentiles. Agree on pass thresholds with the group before treating the run as successful.

Captured outputs from the verifier coverage, system integration, and Locust runs are saved in the [Lab 10 test log](test-results/lab10-test-results.log).

Install the backend and start it from the repository root:

```powershell
uv sync
uv run uvicorn taip.application.api:app --reload
```

Install and start the React client in a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` for the studio and `http://127.0.0.1:8000/docs` for the API. The studio opens on a labeled example week. Filter by class, switch between the calendar and list, or select a lesson to inspect its teacher, room and verification findings. The calendar uses the times supplied for each day. For periods with no times, you can enter a bell schedule for this browser.

Choose **New session** to create a session. In mock mode, use the prefilled prompt to extract the demonstration timetable with explicit clock times. A custom prompt starts with an empty draft for manual data entry. Under **Extracted data**, select **Time slots** to change the bell times for a day or **Rules** to add and edit constraints. Save the draft, confirm it, generate a timetable and run verification. **Rules & verification** shows the rules and affected lessons. **Compare models** summarizes the independent model workspaces.

### Run with Docker

Install Docker Desktop with Compose, then run from the repository root:

```powershell
docker compose up --build
```

Open `http://localhost:8081` for the React app and `http://localhost:8000/docs` for the API. The `web` container serves the built React app and proxies `/api` to FastAPI. Stop the services with `Ctrl+C`; use `docker compose down` to remove the stopped containers and network.

For live Docker runs, copy [the provider configuration example](deployment/providers.env.example) outside the checkout. Set each key file path to an absolute path on the Docker host. Start the local stack with `docker compose --env-file <private-provider-env> -f compose.yaml -f compose.local.ai.yaml up --build`. The protected stack uses `compose.public.yaml` and `compose.public.ai.yaml`, with the private `public.env` loaded before the provider environment file.

The Windows launcher reads `keys` (or `keys.txt`) on the Desktop. Supply `GEMINI_API_KEY` and `GROQ_API_KEY` for live mode. GPT-OSS and Qwen share the Groq credential and account limits. Each keeps its own draft, solution and verification result. Qwen defaults to `qwen/qwen3.8-27b`. Set `QWEN_MODEL` to override it.

Existing Desktop files with Gemini and Groq credentials work as they are. In the private `providers.env`, `QWEN_` quota settings override the former `OPENAI_` and `OPENROUTER_` settings for the third workspace. The shared Groq account uses the tighter of the GPT-OSS and Qwen limits. If this changes a custom limit already recorded in Redis, new requests can be rejected until the old accounting state expires. Keep the recorded usage during that transition.

### Architecture and monitoring

`WorkflowService` is the application Facade. It receives the session repository, provider factory, and verifier through interfaces. Each model has its own draft, confirmed snapshot, solution, verification result, timing, and lifecycle state. The API exposes only session-scoped operations; UUID session identifiers are unguessable references, not user authentication. `InMemorySessionRepository` uses a lock for concurrent access and removes inactive sessions during repository access. Logging around workflow operations records identifiers, state changes, durations, and outcomes without logging problem text. The existing `TimetableVerifier` uses the `monitored_verify` decorator as an AOP-style cross-cutting concern and records verification duration and findings.

The canonical endpoint contracts are available in OpenAPI at `/docs`: `POST /api/sessions`, `POST /api/sessions/{session_id}/extract`, `GET|PATCH /api/sessions/{session_id}/drafts/{model_id}`, model `confirm`, `solve`, and `verify` actions, and `GET /api/sessions/{session_id}/compare`.

## Documents

- [Architecture and module ownership](docs/ARCHITECTURE.md)
- [Contribution rules](CONTRIBUTING.md)
- [Constraint evidence and timetable benchmark pilot](docs/TIMETABLE_PILOT.md)
- [Cloud Run deployment for the Live demo](docs/CLOUD_RUN.md)


## Future work

A dedicated timetable optimizer, durable storage for application sessions, and a broader evaluation dataset remain future work.

## AI disclosure

The initial structural scaffolding and shared contract draft were prepared with assistance from OpenAI ChatGPT (GPT-6), based on the Lab 04 handout, the team's Lab 03 requirements, and iterative discussions about task assignment. The team must review these declarations and record the exact prompts and changes in its submission, as required by Lab 04.
