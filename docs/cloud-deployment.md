# Cloud Deployment Guide — Project Sentinel

Project Sentinel can be hosted in the cloud either as a single-host Docker Compose stack (recommended for full Prometheus/Loki/Tempo/Toxiproxy/Demo recovery support) or split across managed PaaS services.

## Option 1: Single-VM Cloud Deployment (AWS EC2, DigitalOcean Droplet, GCP Compute Engine, Azure VM)

### 1. Prepare `.env` on the VM

Copy `.env.example` to `.env` and set production secrets:

```bash
cp .env.example .env
```

Required / recommended `.env` values:
- `SECRET_KEY`: Strong random secret (`openssl rand -hex 32`)
- `GROQ_API_KEY` and/or `OPENROUTER_API_KEY` (since local Ollama is disabled in cloud by default via `OLLAMA_ENABLED=false`)
- `LLM_PRIMARY_PROVIDER=groq` (or `openrouter`)
- `CORS_ORIGINS=https://your-domain.com` (or `http://<VM_PUBLIC_IP>`)
- `VITE_API_BASE_URL=` (keep empty so Nginx proxies `/api/*` on the same origin cleanly)
- `AUTO_HEAL_ON_INCIDENT=true`

### 2. Launch with the Cloud Compose Overlay

```bash
docker compose -f docker-compose.yml -f docker-compose.cloud.yml up -d --build
```

- `sentinel-frontend` listens on port `80` (configurable via `PUBLIC_HTTP_PORT`) and reverse-proxies `/api/` and `/health` internally to `sentinel-backend:8000` with a `120s` read timeout.
- Put Cloudflare, AWS ALB, Caddy, or Certbot TLS in front of port `80` for HTTPS.

---

## Option 2: Split PaaS Deployment (Render, Railway, Fly.io, Google Cloud Run)

1. **Database**: Provision a managed PostgreSQL 16 database and set `DATABASE_URL` (`postgresql+asyncpg://...`) and `DATABASE_SYNC_URL` (`postgresql+psycopg://...`).
2. **Backend (`./backend/Dockerfile`)**:
   - Port: `8000`, healthcheck: `GET /health`
   - Set `APP_ENV=production`, `SECRET_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `OLLAMA_ENABLED=false`, `LLM_PRIMARY_PROVIDER=groq`
   - Set `CORS_ORIGINS=https://your-frontend-domain.com`
3. **Frontend (`./frontend/Dockerfile`)**:
   - If using a separate frontend domain (not proxying `/api/` through Nginx), pass build arg `VITE_API_BASE_URL=https://your-backend-domain.com`.
   - If using Nginx in front of the backend, leave `VITE_API_BASE_URL` empty and update `proxy_pass` in `frontend/nginx.conf` to your backend URL.
