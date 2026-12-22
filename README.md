# ADPS — Automated Document Processing System

Django application that automatically processes uploaded documents: text extraction
(embedded text + OCR), classification, structured field extraction with human review,
configurable workflow automation, notifications, audit logging and analytics.

## Features

| Area | What it does |
|---|---|
| Upload & library | Drag-and-drop multi-upload, extension + real-MIME validation, size/page limits, SHA-256 duplicate detection, collections, search (PostgreSQL full-text + invoice number / vendor), filters, secure download/preview |
| Processing engine | Celery pipeline: validate → job → extract text per page → OCR where needed → clean → classify → extract fields → validate → store → notify → run workflows. Idempotent, retry-safe, one active job per document |
| OCR | Tesseract via pytesseract, PyMuPDF rasterisation, per-page decision (digital vs scanned pages mixed in one PDF), page numbers, OCR confidence and duration, page/time limits, own `ocr` queue |
| Classification | **Rule-based** keyword scoring (not AI), admin-editable categories and weights. Pluggable via `CLASSIFIER_BACKEND` for a future AI classifier |
| Extraction | Regex profiles for invoices, receipts, contracts, academic documents, financial statements, letters, IDs; admin-defined rules; optional LLM provider; originals preserved, corrections recorded; regex hits carry no fake confidence, heuristic hits are marked *uncertain*, nothing is “verified” until a human corrects/confirms |
| Workflows | Visual builder (HTML/CSS/vanilla JS) backed by a real engine: 6 triggers, 6 conditions, 9 actions, ordering, activate/deactivate, dry-run test, execution history, scheduled runs, follow-ups, duplicate-run prevention |
| Analytics | Dashboards from live DB rows, 7/30/90-day and custom ranges, Chart.js charts, CSV and PDF exports; admin analytics, job monitoring, recurring-failure view |
| Security | Role-based access, owner-only document access (404 for others), no public media URL, CSRF, rate limiting, macro/zip-bomb rejection, nosniff headers, append-only audit log, env-based secrets, hardened production settings |

## Project layout

```
config/          settings (base/dev/prod), Celery app, URLs
core/            shared helpers (forms, rate limiting, template tags, test helpers)
accounts/        custom user, roles, auth, profile, user management
documents/       Document, Collection, upload/validation services, library, downloads
processing/      jobs, logs, pages, reports, OCR + text extraction, pipeline, Celery tasks
classification/  categories + classifier interface and rule-based engine
extraction/      field profiles, regex engine, LLM provider, review/corrections, rules admin
workflows/       models, schema, condition/action engine, runner, builder UI
notifications/   in-app notifications (+ optional email), contract-expiry task
analytics/       selectors, charts data, CSV/PDF exports, dashboards
audit/           immutable audit log
templates/ static/ docker/
```

## Local setup (Windows PowerShell)

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

* **OCR on Windows:** install Tesseract (e.g. the UB Mannheim installer) and set
  `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe` in `.env`.
* `python-magic-bin` (installed automatically on Windows) provides libmagic.
* The default dev setting `CELERY_TASK_ALWAYS_EAGER=True` runs tasks inline, so no Redis
  or worker is needed. To use a real worker: set it to `False`, run Redis (WSL/Docker) and
  ```powershell
  celery -A config worker -l info -Q default,ocr --pool=solo
  celery -A config beat -l info
  ```
* Legacy `.doc` uploads need `antiword` or LibreOffice on the server; otherwise users are
  asked to upload `.docx`.
* Tests: `python manage.py test` (OCR tests are skipped when Tesseract is missing).

The first administrator is created with `createsuperuser` (superusers are always
administrators). Other users can be promoted in **Administration → Users**.
Default categories are seeded by a migration and can be edited in **Administration → Categories**.

## Production on Render

1. Push the repo to GitHub and create a **Blueprint** from `render.yaml`.
2. The blueprint creates PostgreSQL, Redis (Key Value) and one Docker web service. The
   image contains Tesseract, libmagic and antiword. `SERVICE_ROLE=all` runs gunicorn +
   Celery worker + beat in one container with a persistent disk at `/data`
   (documents are stored in `/data/private_media`).
3. Set `ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` for a custom domain, then
   create the first admin: Render shell → `python manage.py createsuperuser`.
4. Give the service at least 1–2 GB RAM if you process many scanned documents.

**Scaling out:** Render services do not share disks, so a separate worker service requires
S3-compatible storage: `pip install -r requirements-s3.txt`, set `USE_S3=True`,
`AWS_STORAGE_BUCKET_NAME`, keys (and `AWS_S3_ENDPOINT_URL` for R2/MinIO), then run
`SERVICE_ROLE=web`, `worker` and `beat` as separate services. File access still goes through
authorised Django views; the bucket must stay private.

Docker locally: `docker compose up --build`.

## Configuration reference

All settings come from environment variables — see `.env.example`. Important ones:
`SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `MEDIA_ROOT`, `MAX_UPLOAD_SIZE_MB`, `MAX_PDF_PAGES`,
`OCR_*`, `PROCESSING_TIME_BUDGET`, `ALLOW_USER_WORKFLOWS`, `NOTIFICATION_EMAIL_ENABLED`.

### Optional AI extraction

Set `LLM_PROVIDER` (`anthropic` or `openai` for any OpenAI-compatible API), `LLM_API_KEY` and
`LLM_MODEL`. The LLM only fills fields the regex rules missed; its values are labelled “AI”, carry
the model’s self-reported confidence, and still require human review. **Document text is sent to
the provider** — enable only if that is acceptable.

## Design decisions worth knowing

* **Statuses:** Pending → Queued → Processing → Completed / Failed / Requires review.
  “Requires review” is set when required fields are missing, validation warns, OCR confidence is
  low, pages failed, or a required AI value is low-confidence. A human “Confirm as final” is a
  separate step (`ExtractedData.is_confirmed`).
* **Success rate** = completed ÷ (completed + requires review + failed) in the selected range.
* **“Document uploaded” workflows** run once after the first processing attempt finishes, so
  category and extracted fields are available to conditions.
* **Workflow actions never emit events**, so workflows cannot trigger each other in a loop.
* **Search:** PostgreSQL full-text search with a GIN index (migration `documents/0002`); SQLite
  falls back to `icontains`.
* `WorkflowTrigger` is stored as `Workflow.trigger_type` + `trigger_config` (one trigger per workflow).
* Extraction regexes are heuristics. Always review results for important documents.
