# 📊 Market Research & Intelligence Platform

Enter a product idea to generate a market assessment, competitor analysis, customer research, evidence review and product strategy. Streamlit offers Markdown downloads for all five outputs and a styled PDF of the final strategy under **Generated Report**. FastAPI also exposes the workflow as a JSON API.

For example, try *“A tool that turns YouTube videos into LinkedIn posts for independent creators in India.”* The final agent proposes a target audience, MVP, pricing tests, launch plan and next steps. Check the cited evidence and assumptions before acting on the recommendation.

## Quick start

Run commands from the repository root. For a new installation, copy [.env.example](.env.example) to `.env`. Keep an existing `.env` and compare its keys with the template before upgrading.

```powershell
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env`. Keep real credentials in the Git-ignored `.env` file.

### Configure the application

| Setting | What to supply |
| --- | --- |
| `SECRET_KEY` | A random JWT signing key shared by API instances. |
| `AUTH_PROXY_SECRET` | A separate random hex value shared by Nginx and FastAPI for client IP forwarding. |
| `TAVILY_API_KEY` | A Tavily key for the research tools. |
| `GOOGLE_API_KEY`, `GEMINI_DEFAULT_MODEL` | The template uses Gemini. Set a valid key and a model available to your account, or choose another provider below. |
| `POSTGRES_PASSWORD` | Required for Compose. For an existing database volume, use the current database role password. |
| `DB_DSN` | Required for the standalone setup below. Use a PostgreSQL connection URL with URL-encoded credentials. |
| `API_TIMEOUT` | Positive research deadline in seconds, including worker startup. The template uses 300. |

Generate the two secrets independently. Run this command twice or use a password manager to create two 32-byte random hex values.

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Keep all fields from the template, including blank entries. The settings classes require several keys even for unused integrations. The current workflow uses Tavily for external research. Embeddings, Alpha Vantage and currency exchange credentials can stay blank. LangSmith tracing is optional and disabled in the template.

### Option A — Docker Compose

With Docker and the Compose plugin running, start the four services.

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Compose runs PostgreSQL 16, FastAPI, Streamlit and Nginx. Nginx exposes the UI on `STREAMLIT_PORT` (default 8500). FastAPI publishes `API_PORT` (default 8000). PostgreSQL uses the private Compose network. Compose supplies the internal database connection settings and Streamlit API URL.

Use `docker compose logs -f api frontend ingress` for troubleshooting. Stop the stack with `docker compose down`. Named volumes retain PostgreSQL data, reports and API logs across restarts.

### Option B — Local Python

Install **Python 3.11.9** and **uv**. Start PostgreSQL and create the database and role referenced by `DB_DSN`. The role needs permission to create tables and indexes. FastAPI initializes these on startup.

```bash
uv sync --locked
uv run --locked uvicorn app.main:app --port 8000
```

In a second terminal, launch Streamlit with the environment file loaded before the API client imports.

```bash
uv run --locked --env-file .env streamlit run streamlit_app.py --server.port 8500
```

For a different API address, set `FASTAPI_URL` to the full base URL including `/api/v1`.

### Run your first analysis

Open [Streamlit](http://localhost:8500), create an account and sign in. Enter a product idea and select **Run Market Analysis**. Download individual agent outputs or the final strategy report. Use **Settings → Log out** to revoke the current session. The [interactive API docs](http://localhost:8000/docs) are available on the default API port.

### Download the final report

Under **Generated Report**, choose **Download report (.pdf)** for a formatted strategy synthesis or **Download Completed Report (.md)** for its Markdown text. Individual agent cards also offer Markdown downloads.

The [PDF renderer](ui/report_pdf.py) includes the product idea, page numbers, and the viability score and sources when available. Streamlit keeps the PDF in the current session. Download it before signing out or running another successful analysis. Markdown downloads remain available if PDF generation exceeds the 100-page limit.

## Methodology & Architecture

Streamlit provides the user interface and calls the FastAPI backend. FastAPI handles authentication, rate limits and research requests, then runs each accepted analysis in a separate worker process. The worker uses CrewAI to run five research tasks sequentially. PostgreSQL stores users, sessions and rate-limit counters.

```mermaid
flowchart TD
    User[User] --> UI[Streamlit UI]
    UI -->|HTTP API requests| API[FastAPI]
    API <--> DB[(PostgreSQL)]
    API --> Worker[Research worker process]

    subgraph Workflow[CrewAI sequential workflow]
        Worker --> Market[Market research]
        Market --> Competitors[Competitor analysis]
        Competitors --> Customers[Customer insights]
        Customers --> Review[Evidence review]
        Review --> Strategy[Strategy synthesis]
    end

    Market -.-> Search[Tavily research tools]
    Competitors -.-> Search
    Customers -.-> Search
    Workflow -->|Structured research results| API
    API --> UI
    UI -->|Markdown and PDF downloads| User
```

| Agent | Task | API result field |
| --- | --- | --- |
| Market research specialist | Estimate market size and examine demand, growth and constraints | `market_research` |
| Competitive intelligence analyst | Compare alternatives, positioning, pricing and differentiation | `competitive_intelligence` |
| Customer insights researcher | Identify customer segments, adoption barriers and willingness-to-pay signals | `customer_insights` |
| Research manager | Review evidence quality, contradictions and unsupported claims | `research_manager_review` |
| Strategy manager | Recommend whether to proceed and what to validate next | `manager_synthesis` |

The first three agents can call Tavily Search and Tavily Research. The last two work from the earlier outputs. The [input and output checks](src/workflow/guardrails.py) redact selected sensitive patterns and common prompt-injection phrases, extract scores and filter citation URLs. A valid URL alone cannot establish that a source supports a claim.

Each result contains `text`, `score` and `sources` (title and URL). The first four scores describe model-assessed confidence. The final score describes business viability. Scores range from 0 to 10. Missing or invalid scores appear as `null` in JSON and **N/A** in the UI. The models assign these scores without statistical calibration.

### Model selection

The [worker](src/workflow/crew.py) selects the configured provider with the lowest numeric priority at startup. The review agent prefers OpenRouter, then local Ollama, then the selected default. A configured review provider must also be reachable.

- **Gemini** uses `GEMINI_DEFAULT_MODEL` and `GOOGLE_API_KEY`.
- **OpenRouter** uses `OPENROUTER_DEFAULT_MODEL` and `OPENROUTER_API_KEY`. Enter the provider/model identifier without the `openrouter/` prefix.
- **Local Ollama** uses `OLLAMA_DEFAULT_MODEL` and `OLLAMA_BASE_URL`. In Compose, use a URL reachable from the API container. Its localhost refers to the container itself.

Leave both the model and key blank for an unused cloud provider. Leave the local model blank to disable Ollama. Ollama Cloud has a factory but the active worker never selects it. Automatic provider failover is unimplemented. The provider-specific timeout, token, temperature, retry and circuit-breaker settings in the template are reserved. The worker enforces `API_TIMEOUT` separately.

## API reference

All routes below use `POST` under `/api/v1`. The [auth routes](app/api/auth.py) issue signed bearer tokens. The [research route](app/api/research.py) derives the user ID from the verified token and checks that its session is active.

| Route | Request | Result and quota |
| --- | --- | --- |
| `/auth/signup` | JSON with `full_name`, `email`, `password` and optional integer `age` (0–150) | Returns a user ID. 10 attempts per IP per hour. |
| `/auth/login` | URL-encoded form with the email in `username` and the password in `password` | Returns `access_token`, `token_type` and `user_id`. 10 attempts per account and 30 per IP per 15 minutes. |
| `/research` | Bearer token and JSON with `user_input` (1–4,000 characters after trimming) | Returns one JSON response with the sanitized input, user ID and five task results. Five requests per user per hour. |
| `/auth/logout` | Bearer token | Revokes the current session and returns HTTP 204. |

Passwords require at least eight characters and at most 72 UTF-8 bytes. The API stores salted bcrypt hashes. JWTs expire after 30 minutes. PostgreSQL stores sessions and rate-limit counters across API instances. Cleanup runs at startup and hourly.

For a Bash request, set `ACCESS_TOKEN` to the token returned by login.

```bash
curl -X POST http://localhost:8000/api/v1/research \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"user_input":"An AI interview simulator for engineering students in India"}'
```

A duplicate email returns **409**, invalid input **422**, invalid or expired credentials **401**, and a quota violation **429**. Research consumes a quota slot before execution, including runs that later fail. The API terminates the worker on timeout (**504**) or when it detects that its HTTP client disconnected. External providers may still process requests already submitted.

## Deployment and data handling

- **Client IPs.** The [Nginx template](deploy/streamlit.conf.template) overwrites `X-Auth-Client-IP` and `X-Auth-Proxy-Secret`. Streamlit forwards both on login and signup. FastAPI accepts the forwarded IP when the secret matches and otherwise uses its peer address. Direct Streamlit deployments can therefore share one IP quota. If another proxy sits in front of Nginx, configure trusted client IP forwarding at that boundary.
- **Network exposure.** The supplied Compose setup uses HTTP and publishes the API directly. For public hosting, configure HTTPS, restrict port access and protect the connections carrying credentials and proxy headers.
- **Reports.** [Streamlit](ui/reports.py) saves nonempty outputs as Markdown under `reports/<user ID>/<run ID>/` or the Compose `app_reports` volume. Direct API calls return JSON only. The UI keeps current results in session state and clears them on logout. Saved files persist separately.
- **Research data.** Model and search providers can receive research content. The API logs a short excerpt of the sanitized idea and tool calls can log search arguments. Review data sensitivity before submitting confidential ideas.

## Development and tests

Run these commands from the repository root with the project environment configured.

```bash
uv lock --check
uv run --locked python -m pytest -q
```

The [tests](tests/) cover authentication, request limits, report isolation, worker cancellation, guardrails, Streamlit forms and PDF pagination. They use test doubles for database and AI operations. For an end-to-end check, start the stack, create a test account, run an analysis, download both report formats and log out. A live run can consume provider credits.

| Location | Purpose |
| --- | --- |
| [app/](app/) | FastAPI routes, startup, cleanup and PostgreSQL access |
| [configs/core.py](configs/core.py) | Environment settings and paths |
| [configs/agents.yaml](configs/agents.yaml) and [configs/tasks.yaml](configs/tasks.yaml) | Agent roles, task prompts and output requirements |
| [schemas/](schemas/) and [workflow state](src/workflow/state.py) | Request, account and research result models |
| [src/llm/](src/llm/) and [src/workflow/](src/workflow/) | Model factories, agent orchestration, tools and output checks |
| [streamlit_app.py](streamlit_app.py), [pages/](pages/) and [ui/](ui/) | Navigation, forms, session state, API client and downloads |

## 🔮 Future Work

- [ ] **Dynamic Tool Selection**: Expand integrations with Google Trends and real-time financial APIs.
- [ ] **Multi-Modal Research**: Support automated ingestion and parsing of PDF pitch decks and market slide decks.
