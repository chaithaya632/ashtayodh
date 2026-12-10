# ASHTAYODH — NRI College Events & Finance Portal

Admin-managed Events & Finance web portal for **ASHTAYODH (NRI College)** modeled on the `avanthienggcollege.ac.in` layout and styled with **Cultural & Museum Glassmorphism** over an Indian cultural war-epic backdrop.

## Local Quick Start

```powershell
.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

- **Public Portal**: http://127.0.0.1:8000/
- **Admin Login**: http://127.0.0.1:8000/admin/login (default dev credentials: `admin` / `Ashtayodh@2026` — override via `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` before deploying).
- **Run Automated Tests**:
  ```powershell
  .venv\Scripts\pytest.exe -v
  ```

## \$0 Free Hosting Guide (500 Users / 2 Months + Custom Domain)

1. **PostgreSQL (Neon Free Tier)**: Create a free Neon database and copy its `DATABASE_URL` (`postgresql+psycopg://...`). *(Avoid Render's 30-day expiring free DB.)*
2. **Image Uploads (Cloudflare R2 Free Tier)**: Create an R2 bucket (10 GB free, \$0 egress) and set `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, and `R2_PUBLIC_URL`.
3. **App Compute (Render Free or Google Cloud Run)**:
   - **Render**: Push this folder to GitHub, deploy as a Blueprint using `render.yaml`, and paste your Neon `DATABASE_URL`, `ADMIN_PASSWORD`, and R2 secrets.
   - **Cloud Run**: Build & deploy with the included `Dockerfile`.
4. **Custom Domain**: Add your domain in Cloudflare DNS (free) and point the `CNAME` record to Render or Cloud Run.
