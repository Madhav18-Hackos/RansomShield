# Free-tier deployment preparation (Cloudflare Pages + Render)

## 1) Cloudflare Pages

- Build command: `npm run build`
- Build output directory: `dist`
- Root directory: `/` (project root)
- Environment variables:
  - `VITE_API_BASE_URL=https://<render-app>.onrender.com` (required; no trailing slash)

Note: Frontend uses polling via `api.state()`; WS not required in current code.

## 2) Render

- Build command: `cd backend && pip install -r requirements.txt`
- Start command: `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT`
- Health check: `/api/health`
- Environment variables:
  - `RANSOMSHIELD_PUBLIC_DEMO_MODE=true` (keep true for read-only public demo)
  - `CORS_ORIGINS=https://<pages-domain>.pages.dev,https://<custom-domain>`
  - `RANSOMSHIELD_LAB_DIR=/var/lib/ransomshield/lab` (ephemeral on free tier)
  - `RANSOMSHIELD_LOG_DIR=/var/log/ransomshield` (ephemeral on free tier)
  - `RANSOMSHIELD_MODEL_DIR=/app/backend/model`
  - `RANSOMSHIELD_DATA_DIR=/app/backend/data`
  - `RANSOMSHIELD_RESPONSE_MODE=SIMULATE`

## 3) Limitations (Free tier)
- Render sleeps on inactivity (cold starts); ephemeral filesystem means runtime lab/log/state lost on restart. Audit trail persistence not guaranteed without external storage.
- Single instance only; in-memory state resets on restart.
- No deployment performed; preparation only.
