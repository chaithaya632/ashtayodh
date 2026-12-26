# ASHTAYODH — Tournament & Finance Portal

> **Intra Mural Tournament Portal** organized by **2023 AHS & MLS at NRI College of Medical Lab Technology** (Chinakakani, Guntur Dist., A.P.).

- **Live Production Portal:** https://ahsmlt.nrisprots.in
- **Source Repository:** https://github.com/chaithaya632/ashtayodh

---

## Overview

**ASHTAYODH** is a full-stack server-rendered web application built with **FastAPI**, **SQLAlchemy 2**, and **Jinja2**. It manages player registrations, division-aware knockout brackets, team statistics and downloadable PDFs, public/private tournament finance ledgers, and administrative content workflows in a single deployable service.

### Key Capabilities

- **Interactive 8-Event Architecture & 16 Official Knockout Brackets**
  - Top-level navigation maintains strictly **8 flagship events** (`Cricket`, `Kabaddi`, `Volleyball`, `Badminton`, `Carroms`, `Chess`, `Throwball & Tennikoit`, and `Athletics`) with a desktop hover tree-graph flyout and inline stage switching.
  - Multi-category events expose sub-bracket division toggles (`Boys Singles`, `Boys Doubles`, `Girls Singles`, `Girls Doubles`, `Girls Throwball`, `Tennikoit Singles`, `Tennikoit Doubles`) backed by `Round 1 → Semi-Finals → Grand Final` automatic bracket advancement.
- **Team Details, Ranked Standings & Player Small Profiles**
  - Every team card in the inline tree inspector and dedicated stats pages displays structured **Team Details**, head-to-head standings, uploaded team logos, and sorted squad rosters (`Captain → Vice-Captain → Players`) with WebP player profile avatars and downloadable **ReportLab PDF** stat sheets.
- **Role-Separated Portals**
  - **Players (`/player/register`, `/player/login`, `/player/dashboard`):** Gender-filtered two-step registration (Boys / Girls), mandatory WebP-sanitized photo upload, normalized mobile number set as initial login password (with fallback random password if no phone is on file, changeable after login), and teammate roster dashboard.
  - **Admins (`/admin/login`, `/admin`):** Tab/notice CRUD with optional **AI Grammar & Formal Notice Polish** (plus Undo), hero slide management, public/private finance budget & expense ledger, two-step player-to-team drafting wizard, team logo/photo management, and bracket score updates.

---

## Events & Bracket Divisions

| # | Event | Slug | Brackets / Divisions |
|:-:|:------|:-----|:---------------------|
| 1 | Cricket | `cricket` | Boys, Girls |
| 2 | Kabaddi | `kabaddi` | Boys, Girls |
| 3 | Volleyball | `volleyball` | Boys |
| 4 | Badminton | `badminton` | Boys Singles, Boys Doubles, Girls Singles, Girls Doubles |
| 5 | Carroms | `carroms` | Boys Singles, Boys Doubles, Girls |
| 6 | Chess | `chess` | Boys, Girls |
| 7 | Throwball & Tennikoit | `throwball-tennikoit` | Girls Throwball, Tennikoit Singles, Tennikoit Doubles |
| 8 | Athletics | `athletics` | Boys, Girls (Track & Field entries) |

---

## Tech Stack

| Layer | Technology |
|------:|:-----------|
| **Web Framework** | FastAPI (`>=0.115.0`), Uvicorn (`>=0.32.0`), Jinja2 (`>=3.1.4`) |
| **Database & ORM** | SQLAlchemy 2 (`>=2.0.36`), `psycopg` (`>=3.2.0`) — PostgreSQL (Supabase) in production, SQLite locally |
| **Security & Auth** | `argon2-cffi` (Argon2 hashing), `itsdangerous` (`HttpOnly` signed session cookies + CSRF verification), CSP headers, sliding-window login/PDF rate limiters |
| **Media & Documents** | `pillow` (EXIF transpose & WebP sanitization; 7 MB client auto-optimization / 3.5 MB Vercel server limit), Supabase Storage / Cloudflare R2 (`boto3`) / local uploads, `reportlab` PDF reports |
| **AI Copy Assistant** | `httpx` integration for Google Gemini, Groq, or OpenAI notice refinement |
| **Testing & Hosting** | `pytest`, Vercel (`bom1` Mumbai region, connected to GitHub `main`) + `Dockerfile` / `render.yaml` |

---

## Project Structure

```text
.
├── backend/                   # Python FastAPI backend (APIs, DB, auth, storage, PDF, AI)
│   ├── __init__.py
│   ├── ai_enhance.py          # Gemini / Groq / OpenAI notice grammar & structure enhancer
│   ├── config.py              # Environment parsing, frontend path mapping, DB URL & storage selection
│   ├── database.py            # SQLAlchemy engine, pool config, and FastAPI DB dependency
│   ├── main.py                # FastAPI routes, SSR views, JSON APIs, error handlers & mutations
│   ├── models.py              # ORM schema (events, teams, matches, stats, tabs, slides, expenses, players)
│   ├── pdf.py                 # ReportLab PDF generator for team & standings reports
│   ├── security.py            # Argon2 password hashing, signed cookies, CSRF & rate limiting
│   ├── services.py            # Bracket advancement, official fixtures sync, seeding & Postgres RLS
│   └── storage.py             # Image validation/WebP conversion + Supabase/R2/local persistence
├── frontend/                  # Browser UI templates and static assets
│   ├── templates/             # Jinja2 HTML views (including 404.html, error.html) and partials/
│   └── static/                # Stylesheets (css/), client scripts (js/), images/, video/
├── tests/
│   └── test_app.py            # Automated end-to-end integration & security test suite
├── .env.example               # Environment variable template
├── .gitignore                 # Git ignore rules
├── .dockerignore              # Docker build ignore rules
├── .vercelignore              # Vercel deploy ignore rules
├── pyproject.toml             # Vercel FastAPI entrypoint (backend.main:app)
├── pytest.ini                 # Pytest test discovery settings
├── requirements.txt           # Runtime Python dependencies
├── requirements-dev.txt       # Development & test dependencies
├── vercel.json                # Vercel deployment configuration (regions: ["bom1"])
├── render.yaml                # Optional Render Blueprint manifest
└── Dockerfile                 # Optional containerized deployment build
```

---

## Local Development

### Prerequisites

- **Python 3.12+**
- Virtual environment tool (`venv`)

### Setup & Run

```powershell
# 1. Clone the repository
git clone https://github.com/chaithaya632/ashtayodh.git
cd ashtayodh

# 2. Create and activate a virtual environment (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure local environment (optional; defaults to local SQLite ./ashtayodh.db)
Copy-Item .env.example .env

# 5. Start the development server
uvicorn backend.main:app --reload --port 8000
```

> **macOS / Linux:** replace step 2 & 4 with `source .venv/bin/activate` and `cp .env.example .env`.

Once running:
- **Public Portal:** http://127.0.0.1:8000/
- **Player Registration:** http://127.0.0.1:8000/player/register
- **Player Login:** http://127.0.0.1:8000/player/login
- **Admin Login:** http://127.0.0.1:8000/admin/login *(configure `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env`)*

---

## Environment Variables

Configure these in `.env` locally or in Vercel Project Settings (**Production / Preview**):

| Variable | Required | Default / Notes |
|:---------|:--------:|:----------------|
| `SECRET_KEY` | Prod | Signs admin & player session cookies (`APP_ENV=production` requires this outside Vercel) |
| `APP_ENV` | No | `development` (`production` enforces HTTPS cookies & strict config) |
| `ADMIN_USERNAME` | Prod | Admin sign-in username (dev fallback defined in `backend/config.py`) |
| `ADMIN_PASSWORD` | Prod | Initial seeded admin password — set a strong password before first deploy |
| `DATABASE_URL` | Prod | SQLAlchemy URL (`postgresql+psycopg://...`, `POSTGRES_URL`, or local `sqlite:///...`) |
| `SUPABASE_URL` | Opt | Supabase project URL for permanent uploaded image storage |
| `SUPABASE_SERVICE_ROLE_KEY` | Opt | Service key (or `SUPABASE_SECRET_KEY`) for Supabase Storage uploads/deletes |
| `SUPABASE_STORAGE_BUCKET` | Opt | Public media bucket name (default: `ashtayodh-media`) |
| `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_URL` | Opt | Optional Cloudflare R2 / S3 object storage fallback (used instead of local `./uploads` if configured) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Opt | Enables Admin **AI Enhance** via Gemini (default model: `gemini-3.5-flash-lite`) |
| `GROQ_API_KEY`, `OPENAI_API_KEY` | Opt | Optional AI Enhance fallbacks when `GEMINI_API_KEY` is unset |

---

## Running Tests

Run the full automated test suite (isolated temporary SQLite DB and temp upload directory):

```powershell
.venv\Scripts\python.exe -m pytest -v
```

`tests/test_app.py` verifies public pages, 8 events & 16 official PDF brackets, division toggles, admin auth & CSRF enforcement, finance visibility controls, bracket auto-advancement, safe WebP upload sanitization, player registration & role assignment, team stats small-profile views, ReportLab PDF export, AI notice enhancement, and idempotent catalog migrations.

---

## Routes & Public JSON API

| Type | Endpoint | Description |
|:-----|:---------|:------------|
| **SSR** | `GET /` | Landing portal with hero showcase, 8 events grid, interactive bracket stage, finance & tabs |
| **SSR** | `GET /events` • `/events/{slug}` | Events index and event bracket viewer (`?division=...`) |
| **SSR** | `GET /events/{slug}/teams/{team_id}` • `.../stats` | Team details roster and full statistics + mini-profile standings |
| **PDF** | `GET /events/{slug}/teams/{team_id}/stats.pdf` | Printable ReportLab statistics & squad report |
| **SSR** | `GET /finance` • `GET /tabs/{slug}` | Finance ledger (respects Admin public/private toggle) and custom announcement tabs |
| **SSR** | `GET /developers` | 2-member development team showcase & direct contact profiles |
| **Portal** | `GET/POST /player/register/{event_slug}` • `/player/login` • `/player/dashboard` | Player enrollment, login, password update, and drafted team roster |
| **Admin** | `GET/POST /admin/login` • `GET /admin` | Protected organizer dashboard (`?section=` `tabs`, `slides`, `finance`, `players`, `events`, `fixtures`) |
| **JSON** | `GET /api/tabs` • `/api/slides` • `/api/finance` • `/api/events` | Public JSON endpoints (`finance` enforces privacy setting) |
| **JSON** | `GET /api/events/{slug}/bracket` • `/api/events/{slug}/teams/{team_id}/stats` | Bracket fixtures/teams and full team stats + ordered player profiles |

---

## Deployment

- **Vercel + GitHub + Supabase (Active Production Setup):**
  - Pushes to `main` automatically deploy via the linked Vercel project (`regions: ["bom1"]` in `vercel.json`).
  - Point `DATABASE_URL` to Supabase PostgreSQL and set `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` for persistent team logo and player photo storage across serverless invocations.
  - On cold start, `_ensure_db_initialized()` idempotently verifies tables/columns, seeds defaults, syncs the tournament catalog under a PostgreSQL advisory lock, and enables Row-Level Security (`enable_rls_on_tables`).
- **Docker / Render:** Includes a ready-to-build `Dockerfile` and `render.yaml` Blueprint for container or PaaS hosting.

---

## Built By — 2-Member Development Team

Interested in building a custom event platform, institutional portal, AI solution, or security-hardened web application? Contact our 2-member engineering team:

| Member | Focus | Portfolio & Contact |
|:-------|:------|:--------------------|
| **Talari Harsha Vardhan Babu** *(Founder • CRACKIT AI • Highlighted Lead)* | Software, AI & Product Engineer (`B.Tech CSE, JNTUGV`) | **CRACKIT AI:** https://crackit.talariharsha.in/ • **Portfolio:** https://www.talariharsha.in/ • Email: `harshavardhantalari6@gmail.com` • Phone: `+91 8309558941` • [GitHub](https://github.com/harshavardhantalari6-source) • [LinkedIn](https://www.linkedin.com/in/talari-harsha-vardhan-1176b7384) |
| **Medisetti Chaitanya Swamy** *(Co-Developer)* | Application Security & Secure API Development (`B.Tech CSE, Avanthi`) | Portfolio: https://medisetti-chaitanya-swamy.vercel.app • Email: `swamys50047@gmail.com` • Phone: `+91 8978123879` • [GitHub](https://github.com/chaithaya632) • [LinkedIn](https://www.linkedin.com/in/chaitanya-swamy-medisetty-707427332) |
