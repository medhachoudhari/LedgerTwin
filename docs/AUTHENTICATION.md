# Authentication & Access Control

LedgerTwin authenticates every request to its business API. Nothing is simulated: accounts live in SQLite, passwords are
hashed, sessions are server-side and revocable.

## Design

| Concern | Implementation |
|---|---|
| Password storage | `hashlib.scrypt` (N=2^14, r=8, p=1), 16-byte random salt per password, constant-time compare. Plain text is never stored or logged. |
| Sessions | 256-bit random opaque token. Only its SHA-256 is stored (`user_sessions`). Logout, password change, role disable and admin reset delete the rows, so a copied cookie stops working immediately. |
| Transport | `HttpOnly`, `SameSite=Lax` cookie `lt_session` (set `AUTH_COOKIE_SECURE=true` behind HTTPS). No token is ever placed in `localStorage`/`sessionStorage` or readable by JavaScript. |
| CSRF | `SameSite=Lax` stops the browser sending the cookie on cross-site POSTs; the API is JSON/multipart only. |
| Brute force | Per-account lockout (`AUTH_MAX_FAILED_ATTEMPTS`, default 5 → locked `AUTH_LOCKOUT_MINUTES`, default 15). Unknown emails and wrong passwords return the same error and cost the same time. |
| Password policy | At least `AUTH_MIN_PASSWORD_LENGTH` (10) characters, letters and digits, not equal to the email. |
| Remember me | Session lifetime `AUTH_SESSION_HOURS` (12h, browser-session cookie) or `AUTH_REMEMBER_DAYS` (30d, persistent cookie). |

## Roles

| Role | Can do |
|---|---|
| `viewer` | Read everything (contracts, ledgers, reconciliations, discrepancies, reports). |
| `analyst` | Viewer + create contracts, import statements, generate Shadow Ledgers, run reconciliations, record reviewer decisions. |
| `admin` | Analyst + manage users (role, enable/disable, set password). The last active admin cannot be demoted or disabled. |

The **first account registered becomes `admin`**; later self-registrations get `AUTH_DEFAULT_ROLE` (default `analyst`).
Enforcement is one router-level dependency (`app/routes/deps.py::enforce_access`): reads need a session, any non-GET method
(and the audit-report GET that records an event) needs `analyst`/`admin`. Business route code is untouched.

## Endpoints (`/api/v1/auth`)

`GET /config` · `POST /register` · `POST /login` · `POST /logout` · `GET /me` · `POST /change-password` ·
admin: `GET /users`, `PATCH /users/{id}`, `POST /users/{id}/reset-password`.
`/health` and `/auth/*` are public; every other `/api/v1` route returns `401` without a valid session.

## Configuration (`.env`)

```
AUTH_ENFORCED=true            # false only for tests / trusted local tooling
AUTH_REGISTRATION_ENABLED=true
AUTH_DEFAULT_ROLE=analyst     # viewer | analyst
AUTH_COOKIE_SECURE=false      # true behind HTTPS
AUTH_SESSION_HOURS=12
AUTH_REMEMBER_DAYS=30
AUTH_MIN_PASSWORD_LENGTH=10
AUTH_MAX_FAILED_ATTEMPTS=5
AUTH_LOCKOUT_MINUTES=15
```

## Database

Two **new** tables (`users`, `user_sessions`) are created by the existing `create_all` on startup; no existing table is
altered, so no data migration is required. (The project does not use Alembic; introducing it was judged unnecessary
infrastructure for additive tables. Adopt it before the first change to an existing table.)

## Not implemented (external dependency)

- **Email verification and emailed password-reset links** need an outbound mail service (SMTP / provider) that is not
  configured. Until one is connected, an administrator sets a temporary password (`Settings → Users → Reset password`),
  which ends that user's sessions and clears any lockout. The "Forgot password?" page says exactly this.
- **Recovering the only admin** has no UI path by design; an operator must reset the row in the database.
- No rate limiting by IP, no MFA/SSO, no audit log of sign-ins.
