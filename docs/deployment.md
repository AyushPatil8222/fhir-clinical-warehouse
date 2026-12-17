# Static Frontend Deployment Guide (Zero Cost)

The React frontend in `web/` supports two modes via [client.ts](../web/src/api/client.ts):
- **Live API mode** (when `VITE_API_URL` is set, e.g. `web/.env.development` -> `http://127.0.0.1:8000`): fetches from FastAPI + read-only DuckDB.
- **Static Demo mode** (when `VITE_API_URL` is unset): falls back to pre-aggregated JSON files in `web/public/data/` (`< 2 MB`, committed to Git) and displays a **Demo Data (Static JSON)** badge in the header.

## Vite & Router Settings
- **`base: "./"`** in [vite.config.ts](../web/vite.config.ts): ensures asset and `./data/*.json` paths resolve correctly both at root (`/`) and under GitHub Pages subpaths (`/<repo-name>/`).
- **`HashRouter`** in [App.tsx](../web/src/App.tsx): routes (`/#/readmissions`, `/#/chronic-care`, `/#/data-quality`) work on static hosts like GitHub Pages without server-side SPA rewrite rules.

## Option 1: GitHub Pages (Free)
1. Ensure `web/public/data/*.json` is up to date (`uv run python -m fhir_warehouse.export_gold`).
2. Build `web/` with `VITE_API_URL` unset (`uv run python tasks.py web-build` -> outputs `web/dist/`).
3. Deploy `web/dist/` using `actions/deploy-pages` in GitHub Actions or push `web/dist/` to `gh-pages`.

## Option 2: Vercel (Free Hobby Tier)
1. Import the repository in Vercel and set **Root Directory** to `web`.
2. **Build Command:** `npm run build`
3. **Output Directory:** `dist`
4. Leave `VITE_API_URL` unset so the deployed app serves directly from `web/public/data/*.json` with no backend server.
