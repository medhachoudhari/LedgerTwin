# Utility Scripts

## `e2e_floating_ui.cjs`: browser end-to-end check of Floating-Rate Verification

Drives the whole workflow through the real UI on a **synthetic** loan: benchmark CSV upload, document upload and review, terms confirmation, ledger and
calculation trace, interest and reset verification, payment comparison, competing explanations, impact chart, report generation / download / reload,
a read-only user, and a 390 px layout check. It exits non-zero on the first failed step or on any browser error.

It registers throwaway users, so point it only at a **disposable database**. Playwright is not a project dependency; install it separately.

```bash
# terminal 1: backend with a throwaway database
cd backend && DATABASE_URL=sqlite:///./e2e.db uvicorn app.main:app --port 8000
# terminal 2: frontend dev server
cd frontend && npm run dev
# terminal 3
BASE_URL=http://localhost:5173 node scripts/e2e_floating_ui.cjs    # optional: SHOT_DIR=<folder> to save screenshots
```
