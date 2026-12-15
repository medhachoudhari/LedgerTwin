# LedgerTwin Frontend

React 19 + TypeScript + Vite + Tailwind v4 UI for the LedgerTwin backend: a 3D landing page, real authentication, and the
reconciliation workspace. Dark fintech design (palette in `src/styles/index.css`); **Times New Roman is the only typeface**
(no web fonts are loaded).

## Run

```bash
# backend (repo root): see main README; authentication is on by default
cd backend && uvicorn app.main:app --port 8000

# frontend
cd frontend && cp .env.example .env && npm install && npm run dev      # http://localhost:5173
```

Scripts: `npm run build` · `npm run preview` · `npm run typecheck` · `npm test`.
First use: open `/`, choose **Get Started**, register. The **first account becomes administrator**.

## Routes

| Route | Access |
|---|---|
| `/` landing (3D hero) | public |
| `/login`, `/register`, `/forgot-password` | public; signed-in users are redirected to `/dashboard` |
| `/dashboard`, `/contracts`, `/contracts/:id`, `/import`, `/shadow-ledger`, `/reconciliation`, `/reconciliation/timeline`, `/discrepancies`, `/audit`, `/settings` | signed-in only (else `/login`) |

Flow: Landing → Sign In / Get Started → authenticate → Dashboard. Logout returns to `/login`. An expired session sent back
to `/login` with a notice, and the originally requested page is restored after sign-in.

## Notes

- API calls are same-origin; Vite proxies `/api` to `VITE_PROXY_TARGET` (the backend has no CORS). The session is an
  HttpOnly cookie, never stored in JavaScript-readable storage. See `docs/AUTHENTICATION.md`.
- The contract list is per user and per browser (no list-contracts endpoint exists); open existing contracts by ID.
- Money is never computed in JS: values are backend Decimal strings, only regrouped for INR display (`utils/format.ts`).
- Viewers see write actions disabled; the server enforces this independently (403).
- 3D hero: CSS 3D transforms with pointer parallax (no WebGL, respects `prefers-reduced-motion`).
- Landing screenshots in `public/landing/` come from the real app on the repository's synthetic sample data.
