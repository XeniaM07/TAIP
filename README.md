# TrustTable

TrustTable is a school timetable studio built for the **AI-Assisted Mathematical Problem Solving and Evidence Verification Platform**. The FastAPI backend and React client extract, review, generate, and independently verify school timetables.

## Scope

The application starts with mock models by default. A live deployment offers three independent timetable workspaces. Gemini uses Google and GPT-OSS uses Groq. The third model is Llama 3.3 70B on Cloudflare Workers AI when configured, or Gemma on Google. On Windows, run `Start-TrustTable.cmd` to open the protected local HTTPS profile.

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

## Local application (Lab 06)

The API uses deterministic mock providers by default. Sessions and all three model workspaces live in a thread-safe in-memory repository, expire after two hours without activity, and are cleared when the server restarts. There is no account system or persistent database.

Install test tooling with `uv sync --extra test` before running the unit and API tests.

Run the tests with `uv run --extra test python -m unittest discover -s tests -v`.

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

The Windows launcher reads `keys` (or `keys.txt`) on the Desktop. Supply `GEMINI_API_KEY` and `GROQ_API_KEY` for live mode. Gemini and Gemma use the same Google credential. Each workspace keeps its own draft, solution and verification result. The launcher defaults to `gemini-3.6-flash` and `gemma-4-26b-a4b-it` on Google and `openai/gpt-oss-120b` on Groq. Set `GEMINI_MODEL`, `GEMMA_MODEL`, or `GROQ_MODEL` to override the corresponding default.

Existing Desktop files with Gemini and Groq credentials work as they are. An existing `GEMINI_MODEL` override still takes precedence over the new launcher default. In the private `providers.env`, the third workspace reads quota settings in precedence order from `GEMMA_`, `QWEN_`, `OPENAI_`, then `OPENROUTER_`. The shared Google credential uses the tighter of the Gemini and Gemma limits. GPT-OSS retains the tighter of its Groq limits and the previous third-workspace limits, including their defaults. If a custom limit changes while Redis still holds usage under the old policy, new requests can be rejected until that accounting state expires. Keep the recorded usage during the transition.

To select Workers AI on Windows, add both `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` to the Desktop file. The launcher writes the token to its private directory and mounts it only in the backend. For Docker, supply the account ID and `CLOUDFLARE_API_TOKEN_FILE` in the private provider environment. Use `compose.local.cloudflare.yaml` or `compose.public.cloudflare.yaml` as the live overlay for the corresponding base stack. Llama uses `@cf/meta/llama-3.3-70b-instruct-fp8-fast`. Its request, token and concurrency limits use the `LLAMA_` prefix.

For small timetables with enough lessons to fill a substantial share of the available rooms and periods, Llama chooses one room pattern per period to schedule the week. The patterns exclude simultaneous class and teacher conflicts. The independent verifier checks the weekly lesson counts and all mandatory rules on the completed proposal.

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
