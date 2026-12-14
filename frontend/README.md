# LedgerTwin Frontend

React + TypeScript + Vite + Tailwind (v4) UI for the LedgerTwin backend — independent loan-ledger
reconstruction and explainable reconciliation. Wine Ash visual identity (`src/styles/index.css`).

## Run

```bash
# 1. backend (from repo root, see main README)
cd backend && uvicorn app.main:app --port 8000

# 2. frontend
cd frontend
cp .env.example .env
npm install
npm run dev        # http://localhost:5173
```

Scripts: `npm run build`, `npm run preview`, `npm run typecheck`, `npm test`.

## Backend connection

The backend does **not** enable CORS, so by default the browser calls the same origin and the Vite
dev/preview server proxies `/api` to `VITE_PROXY_TARGET` (default `http://127.0.0.1:8000`).
`VITE_API_BASE_URL` may be set to an absolute URL only if CORS is enabled on the backend.

## Design decisions tied to the API

- **No list-contracts endpoint exists.** The app remembers contract IDs you create/open (localStorage)
  and re-fetches each via `GET /contracts/{id}`. Use *Loan Contracts → Open by ID* for existing ones.
- **Money is never computed in JS.** Amounts are backend Decimal strings, only regrouped for INR display
  (`utils/format.ts`). `utils/decimal.ts` uses BigInt for exact compare/sort, the percent↔fraction text shift,
  and one exact sum (dashboard total principal, which has no endpoint). Chart geometry uses numbers; labels
  and tooltips always show the original strings.
- Balance difference is shown as the backend's closing figure plus a shaded gap on the chart; no per-point
  difference is computed client-side.
- Match tab counts mirror the backend's own `matched_count` / `unmatched_*_count` definitions.
- CSV import sends the mapping as form field `column_mapping` (the code's name; the docs say `column_mapping_json`).
- Report export: the backend has no export endpoint. "Download JSON" saves the API response unchanged; PDF uses
  the browser print dialog.
- Reviewer decisions are append-only; the UI confirms before recording and never edits or deletes.
- Unsupported backend conventions (non-monthly frequency, ACT/365 etc.) are shown disabled in the contract form.

## Layout

`src/services` (http + api), `hooks`, `context` (workspace, toast), `components/{layout,common,...}`, `pages`, `utils`, `types`.
