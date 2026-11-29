# Personal Finance Agent

An offline, privacy-preserving SMS-based financial intelligence system. All data processing and AI inference run locally on `127.0.0.1` — no cloud services, no API keys, no internet required.

The system ingests bank SMS messages from Indian banks (HDFC, SBI, Axis, ICICI), extracts transactions using a two-tier pipeline (compiled Regex + local Qwen 2.5 LLM), stores them in SQLite, forecasts month-end spending with scikit-learn, and serves insights through a React dashboard.

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Setup](#setup)
- [Usage](#usage)
- [API Reference](#api-reference)
- [Database Schema](#database-schema)
- [Troubleshooting](#troubleshooting)

---

## Features

- **Two-tier parsing** — Compiled regex handles known bank formats in microseconds (Tier 1); a locally-hosted Qwen 2.5 0.5B model via Ollama catches the rest (Tier 2) with five-layer hallucination validation.
- **Privacy by architecture** — SQLite in WAL mode, Flask on localhost:5000, React on localhost:5173. Data never leaves the device.
- **ML forecasting** — Blended SGDRegressor that mixes the current month's observed trend with historical daily averages for progressively accurate predictions.
- **Budget alerts** — Per-category overspend forecasting, sorted by severity.
- **Human-in-the-loop learning** — Correct a category once and the agent saves the rule permanently, retroactively relabelling all past transactions from the same merchant.
- **Minimal dependencies** — Hand-crafted inline SVG charts, pure CSS glassmorphism, no charting libraries.

---

## Architecture

```
CSV (sms_1000.csv)
  --> pipeline.py (deduplication via UNIQUE constraint)
      --> Tier 1: regex_parser.py (5 compiled bank patterns)
      --> Pending queue
            --> Tier 2: llm_parser.py (Ollama + Qwen 2.5:0.5B, 5-layer validation)
  --> SQLite (finance.db, WAL mode)
  --> analytics.py (forecast, alerts, backtest)
  --> Flask REST API (api.py, 6 endpoints, CORS)
  --> React Dashboard (Vite + React 19)
```

---

## Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Backend | Python 3.13, Pandas, Flask, scikit-learn, NumPy | Pipeline, API, ML |
| Tier-1 parser | Python `re` (stdlib) | Compiled regex extraction |
| Tier-2 parser | Ollama + Qwen 2.5 0.5B | LLM fallback (local only) |
| Database | SQLite 3 (WAL mode) | Single-file persistent storage |
| Frontend | React 19.3.1, Vite 8.3.5, Pure CSS, Inline SVG | Dashboard |

---

## Project Structure

```
IIP/
├── backend/
│   ├── pipeline.py          # Orchestrator: CSV -> Regex -> LLM -> DB
│   ├── regex_parser.py      # Tier-1: compiled patterns + categorize()
│   ├── llm_parser.py        # Tier-2: Ollama Qwen 2.5 + 5-layer validation
│   ├── db.py                # Schema, CRUD, rule memory, budgets
│   ├── analytics.py         # Forecasting, alerts, backtesting
│   └── api.py               # Flask REST API (6 endpoints)
├── data/
│   ├── sms_1000.csv         # 1,000 labelled SMS (ground truth)
│   └── finance.db           # SQLite database (auto-created)
├── frontend/
│   ├── src/
│   │   ├── App.jsx          # Dashboard (7 components)
│   │   ├── main.jsx         # React 19 entry point
│   │   └── index.css        # Glassmorphic theme
│   ├── index.html
│   └── package.json
├── analyze.py               # Analytics demo and backtest runner
└── evaluate.py              # Regex parser accuracy evaluator
```

---

## Prerequisites

- Python 3.10 or higher
- Node.js 18 or higher with npm
- Ollama (optional, required only for Tier-2 LLM) — https://ollama.com
- No internet required after initial setup

---

## Setup

### 1. Backend

```bash
cd IIP

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

pip install pandas flask scikit-learn numpy
```

### 2. Ollama (optional)

```bash
ollama pull qwen2.5:0.5b
ollama serve                    # Runs on http://127.0.0.1:11434
```

If Ollama is not running, the pipeline gracefully skips Tier-2 and uses only the regex parser.

### 3. Frontend

```bash
cd frontend
npm install
cd ..
```

### 4. Dataset

Place `sms_1000.csv` in the `data/` directory. Required columns:

```
id, timestamp, sender, body, true_type, true_amount, true_merchant, true_category
```

The `true_*` columns are used only by `evaluate.py` for accuracy measurement and are ignored by the pipeline.

---

## Usage

### Step 1 — Ingest SMS and build the database

```bash
python -c "from backend.pipeline import run; print(run('data/sms_1000.csv'))"
```

The database `data/finance.db` is created automatically with WAL mode enabled and default budgets set at 90% of the average historical spend per category.

### Step 2 — Start the Flask API

```bash
python -m backend.api
# Runs at http://127.0.0.1:5000
```

For demo mode (pins the date so forecasts align with the dataset):

```bash
# Linux/macOS
TODAY=2026-10-28 python -m backend.api

# Windows PowerShell
$env:TODAY="2026-10-28"; python -m backend.api
```

### Step 3 — Start the React dashboard

In a separate terminal:

```bash
cd frontend
npm run dev
# Runs at http://127.0.0.1:5173
```

### Step 4 — Evaluate regex accuracy (optional)

```bash
python evaluate.py
```

### Step 5 — Run analytics backtest (optional)

```bash
python analyze.py
```

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/overview` | Dashboard summary: forecast, budgets, alerts, daily spend, category breakdown |
| `GET` | `/api/transactions?limit=N` | Latest N transactions, descending by date |
| `POST` | `/api/transactions` | Add a manual transaction |
| `POST` | `/api/transactions/:id/correct` | Correct a category — learns a rule and relabels matching history |
| `GET` | `/api/categories` | List of valid categories |
| `GET` | `/api/rules` | All learned merchant-to-category rules |

**POST /api/transactions** body:

```json
{
  "date": "2026-10-15",
  "type": "debit",
  "amount": 450.00,
  "merchant": "Chai Point",
  "category": "Food"
}
```

Validation: `date` as YYYY-MM-DD, `type` as debit or credit, `amount` between 0 and 1,00,00,000, `merchant` required (max 60 characters). Category is auto-detected if omitted.

**POST /api/transactions/:id/correct** body:

```json
{
  "category": "Entertainment"
}
```

---

## Database Schema

| Table | Columns | Notes |
|-------|---------|-------|
| `raw_sms` | `id`, `ts`, `body`, `parsed` | `UNIQUE(ts, body)` prevents duplicates |
| `transactions` | `id`, `sms_id` (FK), `date`, `type`, `amount`, `merchant`, `category`, `parser` | `parser` is `regex`, `llm`, or `manual` |
| `rules_memory` | `id`, `pattern` (UNIQUE), `category` | Persistent agent memory |
| `budgets` | `category` (PK), `monthly_limit` | Auto-generated on first run |

WAL mode is enabled to allow concurrent reads (dashboard) and writes (pipeline).

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Ollama not running | Run `ollama serve` in a separate terminal, then `ollama pull qwen2.5:0.5b` |
| CORS errors in browser | Verify Flask is running on port 5000; the `after_request` handler adds the required headers |
| Database locked | Confirm WAL mode is active — `db.py` sets `PRAGMA journal_mode=WAL` on every connection |
| Forecast appears incorrect | Set `TODAY=2026-10-28` if the dataset ends on that date |
| Port already in use | Kill the process occupying the port, or change it in `api.py` / `vite.config.js` |
