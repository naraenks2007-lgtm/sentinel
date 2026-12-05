# Project Sentinel — Setup Instructions

## 1. Prerequisites

- Docker & Docker Compose v2+
- (Optional for local dev without Docker): Python 3.13+, Node.js 22+

## 2. Environment Configuration

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Set at minimum:
- `SECRET_KEY`: Random 32+ character string for JWT signing.
- `GROQ_API_KEY`: Groq API key from [console.groq.com](https://console.groq.com).
- `OPENROUTER_API_KEY`: Optional OpenRouter fallback API key from [openrouter.ai](https://openrouter.ai).
- `HINDSIGHT_API_KEY`: Optional Hindsight API key from Vectorize (`https://api.hindsight.vectorize.io`).

> Note: Ollama is intentionally NOT required and NOT installed. The application starts cleanly even if optional LLM/memory keys are unset (falling back to deterministic evidence collection and PostgreSQL history).

## 3. Running with Docker Compose (Full Stack)

```bash
docker compose up --build -d
```

Exposed services:
- **Sentinel UI**: `http://localhost:5173`
- **Sentinel FastAPI Docs**: `http://localhost:8000/docs`
- **Demo Orders API**: `http://localhost:8001/health`
- **Prometheus**: `http://localhost:9090`
- **Grafana**: `http://localhost:3001` (`admin` / `sentinel_grafana`)
- **Loki**: `http://localhost:3100`
- **Tempo**: `http://localhost:3200`
- **Toxiproxy API**: `http://localhost:8474`

## 4. Database Migrations (Alembic)

```bash
cd backend
alembic upgrade head
```

## 5. Running Locally for Development & Tests

Backend:
```bash
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
..\.venv\Scripts\python.exe -m pytest -v
```

Frontend:
```bash
cd frontend
npm install
npm run dev
npm test
npm run build
```
