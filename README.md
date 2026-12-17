# SQL Agent: plain-English questions for a food delivery database

City managers, operations, marketing and restaurant-partnership teams at a food delivery platform (like Swiggy or Zomato) need answers from data all day. They don't write SQL, so today they wait hours or days for the data team.

This **SQL Agent** turns a plain-English question into **T-SQL** and runs it on **Microsoft SQL Server**. It returns the results together with the generated SQL, so every answer can be checked.

> "Which restaurants have the highest cancellation rate, and what's their food rating?"
> → SQL + result table + chart + a step-by-step trace of how the agent got there.

There's a **React dashboard** for demos ([frontend/](frontend/README.md)), a **REST API** (FastAPI) and a **command-line tool**.

### Quick start (once setup is done)
```powershell
.\scripts\start_demo.ps1        # opens backend + frontend windows and the browser
```

The agent is built **from scratch, with no LangChain, LlamaIndex or other agent framework**, so every step is visible in a handful of small, commented Python files. The core loop is in [agent.py](backend/app/agent.py). The guide [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) walks through each step.

---

## Architecture

```mermaid
flowchart LR
    U["React UI<br/>frontend/ (Vite)"] -->|POST /ask| API["FastAPI<br/>backend/app/main.py"]
    API --> AG["Agent loop<br/>agent.py"]

    AG -->|1. schema text| SL["Schema loader<br/>schema_loader.py"]
    SL -->|"INFORMATION_SCHEMA,<br/>FKs, MS_Description"| DB[("SQL Server<br/>FoodDeliveryDB")]

    AG -->|"2. prompt + question"| R["LLM router<br/>llm/router.py"]
    R -->|primary| G["Groq<br/>gpt-oss-120b"]
    R -.->|"fallback on 429 / error"| GM["Gemini<br/>flash-lite"]

    AG -->|"3. check SQL"| V["Validator<br/>validator.py (sqlglot)"]
    AG -->|"4. run query"| X["db.py<br/>read-only login"]
    X --> DB

    AG -.->|"error? send it back<br/>to the LLM (max 3 retries)"| R
```

**Three layers of guardrails (defence in depth):**

| # | Guardrail | Where | Stops |
|---|-----------|-------|-------|
| 1 | Prompt rules | [prompts.py](backend/app/prompts.py) | Most bad SQL before it's written |
| 2 | sqlglot validator | [validator.py](backend/app/validator.py) | Anything that isn't a single read-only `SELECT`, and adds `TOP 200` |
| 3 | Read-only SQL login | [04_create_readonly_user.sql](database/04_create_readonly_user.sql) | Any write, even if layers 1 and 2 fail |

---

## Project structure

```
SQLAgent/
├── database/              SQL scripts to run in SSMS (create DB, tables, descriptions, read-only user, checks)
├── data_generator/        Reproducible sample data with planted business patterns
│   └── PLANTED_INSIGHTS.md   which patterns exist and which questions reveal them
├── backend/
│   ├── app/               config, db, schema_loader, llm/, prompts, validator, agent, chart, cli, main (API)
│   └── tests/             pytest: validator, agent loop, charts, end-to-end
├── frontend/              React + Vite dashboard (see frontend/README.md)
├── scripts/
│   ├── start_demo.ps1         starts backend + frontend and opens the browser
│   └── run_demo_questions.py  dress rehearsal for the demo -> demo_results.md
├── docs/HOW_IT_WORKS.md   beginner-friendly walkthrough of the agent
├── notebooks/             agent_walkthrough.ipynb: every step run live, for technical demos
├── .env.example           every setting, documented
└── requirements.txt       pinned Python packages
```

---

## Setup from zero (Windows)

### 1. SQL Server and SSMS
1. Install **SQL Server 2019 or later**. The free Express or Developer edition is fine. Also install **SQL Server Management Studio (SSMS)**.
2. **Turn on mixed-mode authentication.** The agent logs in with a SQL login, not your Windows account.
   1. In SSMS, right-click the server and choose **Properties**.
   2. Go to **Security** and select **SQL Server and Windows Authentication mode**.
   3. Right-click the server again and choose **Restart**. The setting only takes effect after a restart.

### 2. ODBC Driver 18
Install **Microsoft ODBC Driver 18 for SQL Server** (search for "Download ODBC Driver for SQL Server"). Check that it's installed:
```powershell
Get-OdbcDriver -Name "ODBC Driver 18*"
```

### 3. Create the database (SSMS)
Open each script in SSMS and press **F5**, in this order. [database/README.md](database/README.md) explains how to verify each step.
1. `database/01_create_database.sql`
2. `database/02_create_tables.sql`
3. `database/03_add_descriptions.sql`
4. `database/04_create_readonly_user.sql`. First replace `<<REPLACE_WITH_STRONG_PASSWORD>>` with a password of your own. Don't commit the real password.

### 4. Python environment
You need **Python 3.11 or later**. From the repository root:
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
```

### 5. Configure `.env`
```powershell
Copy-Item .env.example .env
```
Fill in these three values (everything else has sensible defaults):

| Setting | Value |
|---|---|
| `DB_READONLY_PASSWORD` | The password from step 3.4 (watch out for trailing spaces) |
| `GROQ_API_KEY` | Free key from https://console.groq.com/keys |
| `GEMINI_API_KEY` | Free key from https://aistudio.google.com/apikey |

If your server is a named instance (common with Express), also set `DB_SERVER=localhost\SQLEXPRESS`.

### 6. Load the sample data (about 1 minute)
```powershell
python data_generator\seed_data.py
```
This creates about 80,000 orders. The data is the same every time you run it on the same day. To sanity-check it, run `database/05_verify_data.sql` in SSMS.

### 7. Run the API
```powershell
cd backend
uvicorn app.main:app --reload
```
Open **http://localhost:8000/docs**, choose `POST /ask` → **Try it out**, and ask a question.

### 8. Run the React UI
You need **Node.js 20.19 or later** (https://nodejs.org). In a **second** terminal:
```powershell
cd frontend
npm install        # first time only
npm run dev
```
Open **http://localhost:5173**. From then on, `.\scripts\start_demo.ps1` (from the repo root) starts both servers in one go.

---

## Everyday commands

All of these run from `backend/` with the venv active, except the last one.

| What | Command |
|---|---|
| Ask from the terminal | `python -m app.cli "Top 5 most ordered dishes in Hyderabad"` |
| See the schema the LLM receives | `python -m app.cli --show-schema` |
| Check the Langfuse keys | `python -m app.cli --check-langfuse` |
| Get the full JSON result | `python -m app.cli "..." --json` |
| Run the fast tests (no LLM needed) | `pytest -m "not e2e"` |
| Run all tests (uses LLM quota) | `pytest` |
| Run the demo rehearsal (from the repo root) | `python scripts\run_demo_questions.py` → `demo_results.md` |

### API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | API status, database connectivity, active LLM provider |
| GET | `/schema` | Tables, columns, descriptions and relationships (for the UI) |
| POST | `/schema/refresh` | Reload the schema cache after changing the database |
| POST | `/ask` | `{"question": "..."}` → `sql`, `explanation`, `columns`, `rows`, `chart`, `trace`, `error`, ... |
| GET | `/examples` | 22 curated demo questions, grouped by persona and by SQL concept |
| GET | `/connection` | The database the agent is using now (never the password) |
| POST | `/connection/test` | Try a server/database/login: read-only check and table list with token estimates |
| POST | `/connection` | Switch the agent to that database, with the selected tables and business context |
| POST | `/connection/reset` | Back to the demo database from `.env` |
| GET | `/rules` | Business rules taught for the current database |
| POST | `/rules` | Teach a rule: `{"text": "...", "question": "..."}` |
| DELETE | `/rules/{id}` | Forget a rule |

CORS is enabled for `http://localhost:5173` (Vite) and `http://localhost:3000` (React).

---

## Connect your own database

The agent isn't tied to FoodDeliveryDB. Click **🗄 FoodDeliveryDB** in the header to point it at any SQL Server database:

1. Enter the **server**, **database** and a **SQL login** (or use **Windows authentication**, which logs in as the account the backend runs as). Click **Test connection**.
2. The backend logs in, checks whether the login **can change data**, and lists every table with an estimate of how many prompt tokens it adds.
3. **Pick the tables** your questions need. Every selected table is sent to the LLM with each question, and Groq's free tier allows about 8,000 tokens a minute, so the panel warns when a selection gets large.
4. Optionally add **business context**: rules the schema can't express, like *"Revenue = SUM(NetAmount) of Paid invoices. Amounts are in USD."* For the demo database, that's where the food-delivery rules live (`FOOD_DELIVERY_CONTEXT` in [prompts.py](backend/app/prompts.py)).
5. Click **Connect**. Answers, history and the schema panel now use the new database. **Back to the demo database** (or restarting the backend) switches back.

How it stays safe with someone else's login:
- **The password stays in the backend's memory.** It's never written to disk, logged, sent to Langfuse or returned by the API.
- **A login that can write gets a warning** (sysadmin, db_owner, db_datawriter, INSERT/UPDATE/DELETE/ALTER permissions). A read-only login is still the recommendation.
- **The validator still allows only one SELECT**, and **every query runs in a transaction that is always rolled back**, so even a write that got past the validator would be undone.
- **`ALLOW_CUSTOM_CONNECTIONS=false`** in `.env` turns the feature off, for when people who shouldn't choose the database can reach the API.

One active connection is shared by the whole API, which is right for a single-user demo tool. A multi-user product would keep one per user session.

**Demo idea:** install a free sample database such as **AdventureWorksLT** or **Northwind**, connect it live, and ask a question about it. The agent has never seen it, and nothing in the code changes.

---

## Technical walkthrough notebook

[notebooks/agent_walkthrough.ipynb](notebooks/agent_walkthrough.ipynb) runs the agent **one step at a time** with the real backend code: read the schema → build the prompt → ask the LLM → parse → validator → read-only login → run → chart → self-correction → `agent.ask()` → teach a rule. Each step shows the function, its input and its output, with a talking point for a demo.

```powershell
pip install -r requirements-dev.txt          # once: jupyter, pandas, matplotlib
jupyter notebook notebooks\agent_walkthrough.ipynb
```
Or open the `.ipynb` in VS Code and pick the `venv` Python as the kernel. It's saved **with the outputs of a real run**, so it doubles as a backup if the LLM is rate-limited during a live demo. Steps 3, 9, 10 and 11 call the LLM: on Groq's free tier, leave ~20 seconds between them.

---

## Teach the agent a business rule

Some answers use valid SQL but the wrong business definition. Ask *"How many deliveries were late last month?"* and the agent says it doesn't know what "late" means, or guesses a threshold. Under every answer there's a **✎ Wrong answer? Teach the agent a rule** button:

1. Type the rule, e.g. *"A delivery is late if it was delivered more than 45 minutes after the order was placed."*
2. Click **Save rule and ask again**. The rule is saved for the **current database** and the question runs again.
3. The new answer shows **Taught rules used: 1** above the result, and the Agent Trace has an **Apply taught rules** step.

The rule is added to the prompt of **every later question on that database**, so it's taught once, not fixed per question. Rules are stored in `backend/data/business_rules.json` (git-ignored) and survive restarts. They're listed in the **🗄 database panel**, each with a **Remove** button, so you can reset them before a demo. In the prompt, taught rules come after the database's business context and override it.

API: `GET /rules`, `POST /rules` (`{"text": "...", "question": "..."}`), `DELETE /rules/{id}`, always for the database in use.

---

## Tracing with Langfuse (optional)

Every question can be recorded in [Langfuse](https://cloud.langfuse.com) (free tier) as one trace: the full prompt, the model's reply, token usage, each retry, the validator's verdict and the query result. Unlike the Agent Trace tab, it's kept after the page is closed.

1. Sign up at https://cloud.langfuse.com, create an organisation and a project.
2. In the project, go to **Settings → API Keys → Create new API keys**.
3. Put the keys in `.env`:
   ```
   LANGFUSE_PUBLIC_KEY=pk-lf-...
   LANGFUSE_SECRET_KEY=sk-lf-...
   LANGFUSE_BASE_URL=https://cloud.langfuse.com      # or https://us.cloud.langfuse.com for the US region
   ```
4. Check the keys: from `backend/`, run `python -m app.cli --check-langfuse`. It prints `Langfuse tracing is on`, or says why not (keys missing, keys rejected, or Langfuse unreachable).
5. Restart the backend. Each answer in the UI now gets a **View in Langfuse ↗** link.

With the keys empty, tracing is off and nothing else changes. The code is in [observability.py](backend/app/observability.py). Tests never send traces.

---

## Troubleshooting

### "Data source name not found and no default driver specified" / `IM002`
ODBC Driver 18 isn't installed, or `DB_DRIVER` in `.env` doesn't match the driver's name exactly.
- To list the installed drivers, run `python -c "import pyodbc; print(pyodbc.drivers())"`.
- Put the exact name in `.env`, e.g. `DB_DRIVER=ODBC Driver 18 for SQL Server`.
- If you only have Driver 17, you can use that name instead.

### "Login failed for user 'sql_agent_reader'" (`28000`, error 18456)
Work through these in order:
1. **Mixed-mode authentication is off, or the server wasn't restarted after you turned it on.** See setup step 1. To check, run `SELECT SERVERPROPERTY('IsIntegratedSecurityOnly')` in SSMS. It must return **0**.
2. **The password in `.env` doesn't match** the one in script 04. A trailing space is a common cause.
3. **The login doesn't exist yet.** Re-run `04_create_readonly_user.sql`.
4. **The login is locked after too many wrong passwords.** Run `ALTER LOGIN sql_agent_reader WITH PASSWORD = '...' UNLOCK` as an admin.

### SSL / certificate errors ("The certificate chain was issued by an authority that is not trusted")
Driver 18 encrypts connections by default, and a local SQL Server uses a self-signed certificate. Keep `DB_TRUST_SERVER_CERTIFICATE=yes` in `.env`. In SSMS, tick **Trust server certificate** on the login screen. In production, use a real certificate and set this to `no`.

### "Cannot open server" / "server was not found" / timeout on connect
- Check that the server name matches what you type in SSMS: `localhost`, `localhost\SQLEXPRESS` or `.\SQLEXPRESS`.
- Check that the **SQL Server** service is running in *Services* or *SQL Server Configuration Manager*.

### 429 rate limits, or "All LLM providers failed"
Both providers are on free tiers:
- **Groq** allows about **8,000 tokens per minute**. Each question sends about 3,600 tokens, so that's roughly **2 questions per minute**. The router then automatically falls back to Gemini, or waits for Groq if Groq says "try again in N seconds" (up to 20 s). You'll see this as `llm_fallback` / `rate_limit_wait` steps in the trace.
- **Gemini** sometimes returns **503 "high demand"** on its bigger models. `gemini-3.5-flash-lite` was the most reliable in testing, which is why it's the default.

**During a demo:** leave about 20–30 seconds between questions. To make Gemini the primary provider instead, set `LLM_PROVIDER=gemini`.

### "Rate limit" errors from Gemini mentioning `retryDelay`
You've reached Gemini's requests-per-minute or requests-per-day limit. Wait a minute, or switch `GEMINI_MODEL` to another free Flash model listed in `.env.example`.

### The UI says "Backend offline", or shows a CORS error in the browser console
- **The backend isn't running on port 8000.** Start it (setup step 7). The status pill re-checks every 30 seconds.
- **The UI's address isn't in `CORS_ORIGINS`** in `.env`. Defaults are `http://localhost:5173,http://localhost:3000`. Use `localhost`, not `127.0.0.1`.
- **`VITE_API_URL` in `frontend/.env` doesn't point at the backend.** Restart `npm run dev` after editing it.

The full list of UI fixes is in [frontend/README.md](frontend/README.md#troubleshooting).

### The agent's answer looks wrong
LLMs aren't deterministic, so the same question can produce different SQL. To investigate:
1. **Read the SQL.** It's always shown, and that's why it's there.
2. **Check the trace** for retries.
3. **Rephrase the question to be more specific**, e.g. "delivered orders only", "minimum 100 orders".

Before a demo, run `python scripts\run_demo_questions.py` and check `demo_results.md`.

---

## Security notes
- **Secrets live only in `.env`**, which is git-ignored. Never commit it.
- **The demo database is queried with the read-only login.** Only `data_generator/seed_data.py` uses an admin connection, for seeding. A database connected from the UI uses whatever login you enter; see [Connect your own database](#connect-your-own-database).
- **The API never returns stack traces.** Errors are logged server-side and the client gets a generic message.
- **The validator and the read-only login are independent.** Each one alone blocks writes.
