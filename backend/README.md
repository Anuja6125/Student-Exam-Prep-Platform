# SEPP Backend

## 1. Project Overview
Backend service for **SEPP (Student Exam Preparation Platform)** — an AI-native examination preparation platform supporting four Indian examination verticals (School Boards, College Entrances, Central Government, and State Government exams).

The backend foundation provides a modular FastAPI application integrated with **Supabase PostgreSQL** (metadata & processed examination data) and **AWS S3** (immutable raw data lake + processed/curated layers).

---

## 2. Backend Architecture
The backend follows a clean, layered architecture with strict separation of concerns:

- **API Layer (`app/api/v1/`):** Versioned HTTP routes (`/api/v1`) and FastAPI dependency injection (`app/api/deps.py`).
- **Core Layer (`app/core/`):** Environment-driven configuration (`pydantic-settings`) and centralized structured logging.
- **Database Layer (`app/db/`):** SQLAlchemy 2.0 engine, declarative `Base`, and scoped session management (`get_db`), paired with **Alembic** (`alembic/`) for versioned migrations.
- **Storage Layer (`app/storage/`):** Reusable `boto3` S3 client (`S3StorageClient`) isolated from HTTP routes.
- **Domain Layers (`app/models/`, `app/schemas/`, `app/services/`):** Placeholders ready for ORM models, Pydantic v2 DTOs, and domain services.
- **Modular Ingestion (`app/ingestion/`):** Scoped packages (`collectors/`, `identifiers/`, `parsers/`, `transformers/`) reserved for future ingestion pipelines.

---

## 3. Folder Structure

```text
backend/
├── .env.example
├── README.md
├── alembic.ini
├── requirements.txt
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
├── app/
│   ├── main.py
│   ├── api/
│   │   ├── deps.py
│   │   └── v1/
│   │       ├── health.py
│   │       └── router.py
│   ├── core/
│   │   ├── config.py
│   │   └── logging.py
│   ├── db/
│   │   ├── base.py
│   │   └── session.py
│   ├── ingestion/
│   │   ├── collectors/
│   │   ├── identifiers/
│   │   ├── parsers/
│   │   └── transformers/
│   ├── models/
│   │   ├── exam_data.py
│   │   └── storage.py
│   ├── schemas/
│   │   ├── exam_data.py
│   │   └── storage.py
│   ├── services/
│   │   ├── exam_data_service.py
│   │   └── storage_service.py
│   └── storage/
│       └── s3.py
└── tests/
    ├── conftest.py
    ├── test_health.py
    └── test_infrastructure_config.py
```

---

## 4. Technology Stack
- **Runtime:** Python 3.11+ (verified on Python 3.13.11)
- **Web Framework:** FastAPI + Uvicorn
- **Configuration & Validation:** Pydantic Settings v2
- **Database & Migrations:** Supabase PostgreSQL, SQLAlchemy 2.0, `psycopg` v3, Alembic
- **Object Storage:** AWS S3 (`boto3`)
- **Testing:** Pytest + HTTPX (`TestClient`)

---

## 5. Python Environment Setup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

---

## 6. Dependency Installation

```powershell
pip install -r requirements.txt
```

---

## 7. Environment Variable Configuration
Copy `.env.example` to `.env` (in `backend/` or repository root) and populate your credentials:

```powershell
Copy-Item .env.example .env
```

Required variables:
- `APP_NAME`, `APP_ENV`, `DEBUG`, `LOG_LEVEL`, `CORS_ORIGINS`
- `SUPABASE_DB_URI`, `SUPABASE_URL`, `SUPABASE_KEY`
- `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME`

> **Security:** Never commit `.env` files or credentials. `.env` is excluded in the repository `.gitignore`.

---

## 8. Running the FastAPI Application

```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

Verify the health endpoint:
- `GET http://127.0.0.1:8000/api/v1/health`
- Interactive OpenAPI docs: `http://127.0.0.1:8000/docs`

---

## 9. Running Tests

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```
