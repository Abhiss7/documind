# DocuMind — AI Document Q&A with Cited Answers

Upload PDFs, text or Markdown files and ask questions in plain language. DocuMind finds the
relevant passages with **hybrid search** and streams an answer from Google Gemini in which every
claim is cited back to the **exact file and page**.

**Stack:** FastAPI · PostgreSQL + pgvector · SQLAlchemy 2 · Google Gemini · Next.js 15 · React 19 ·
TypeScript · Tailwind CSS · Docker · GitHub Actions

## Features

- **Hybrid retrieval** — combines semantic search (pgvector, HNSW index, cosine distance) with
  keyword search (Postgres full-text, GIN index) and merges the two rankings with
  Reciprocal Rank Fusion. Semantic search catches paraphrases; keyword search catches exact
  terms like IDs, names and numbers that embeddings often miss.
- **Page-level citations** — chunks never cross a page boundary, so each `[n]` in an answer opens
  the exact passage and page it came from.
- **Streaming answers** over Server-Sent Events: sources arrive first, then tokens as they are
  generated.
- **Conversational follow-ups** — questions like "what about the second one?" are rewritten into a
  standalone search query using the chat history before retrieval.
- **Async ingestion** — uploads return immediately (HTTP 202); text extraction, chunking and batched
  embedding run in a background task, and the UI polls the document status.
- **Multi-user and isolated** — JWT auth with bcrypt-hashed passwords; every query is scoped to the
  signed-in user's documents. Optional filtering to selected documents.
- **Provider abstraction** — a `LLMProvider` protocol with a Gemini implementation and a
  deterministic offline implementation used in tests and keyless demos.
- **Tested against real Postgres + pgvector**, linted with Ruff, and run in CI on every push.

## Architecture

```
Next.js (React, TS)  ──REST + SSE──►  FastAPI
                                        │
        upload ─► background task: extract (pypdf) ─► chunk per page ─► embed (Gemini, batched)
                                        │                                         │
                                        ▼                                         ▼
                              PostgreSQL: users, documents, chunks(embedding vector, tsvector),
                                          conversations, messages(citations JSONB)
                                        │
        question ─► rewrite follow-up ─► vector top-k ┐
                                       keyword top-k ┴─► RRF merge ─► prompt with numbered
                                                                      passages ─► Gemini stream
```

### Request flow for a question

1. `POST /api/conversations/{id}/messages` with the question (and optional `document_ids`).
2. If the chat has history, the model rewrites the question into a standalone query.
3. Two queries run against the user's chunks: nearest neighbours by embedding and full-text
   matches ranked by `ts_rank_cd`. Each returns `4 × top_k` candidates.
4. Reciprocal Rank Fusion (`score = Σ 1 / (60 + rank)`) merges the lists; the best `top_k` are kept.
5. The passages are numbered and placed in the system prompt, which tells the model to answer only
   from them and cite each sentence.
6. The response streams as SSE events: `sources`, `token`…, `done`. The answer and its citations are
   saved to the conversation.

## Project layout

```
backend/
  app/
    main.py              FastAPI app, CORS, routers
    config.py            settings from environment
    db.py, models.py     SQLAlchemy models, pgvector + tsvector columns and indexes
    security.py          bcrypt, JWT, current-user dependency
    routers/             auth, documents, conversations (chat)
    services/
      chunking.py        text extraction and page-aware chunking
      ingestion.py       background ingestion pipeline
      retrieval.py       hybrid search + RRF
      rag.py             prompts, context building, citations
      llm.py             Gemini and offline providers
  tests/                 API and unit tests (real Postgres)
frontend/
  app/login, app/chat    pages
  components/            citation rendering
  lib/api.ts             typed API client and SSE stream parser
docker-compose.yml       Postgres (pgvector), API, web
```

## Run it

### With Docker

```bash
cp .env.example .env          # add your GEMINI_API_KEY
docker compose up --build
```

Open http://localhost:3000. API docs are at http://localhost:8000/docs.

No API key? Set `LLM_PROVIDER=fake` in `.env` to try the full flow offline.

### Locally

```bash
docker compose up -d db

cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # add your GEMINI_API_KEY
uvicorn app.main:app --reload

cd ../frontend
npm install
cp .env.example .env.local
npm run dev
```

### Tests

```bash
cd backend
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/documind_test pytest
```

The test database must exist and allow `CREATE EXTENSION vector`.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/auth/register`, `/api/auth/login` | Get a JWT |
| GET | `/api/auth/me` | Current user |
| POST | `/api/documents` | Upload (multipart), returns 202 |
| GET / DELETE | `/api/documents[/{id}]` | List, inspect, delete |
| POST / GET | `/api/conversations` | Create, list chats |
| GET | `/api/conversations/{id}/messages` | Chat history with citations |
| POST | `/api/conversations/{id}/messages` | Ask a question (SSE stream) |

## Design decisions

- **Why hybrid search?** Pure vector search misses exact tokens such as invoice numbers or product
  codes. Pure keyword search misses paraphrases. RRF merges both without tuning score scales.
- **Why chunk per page?** It keeps citations exact. The trade-off is that a sentence split across a
  page break lands in two chunks; the 40-word overlap reduces this inside a page.
- **Why re-normalise embeddings?** Gemini embeddings truncated to 768 dimensions are not unit
  length, and cosine search expects normalised vectors.
- **Why save the answer in a new DB session?** The request-scoped session can close before a
  streaming response finishes.

## Roadmap

- OCR for scanned PDFs
- Alembic migrations
- Re-ranking retrieved passages with a cross-encoder
- Durable task queue (Celery/RQ) for ingestion at scale

## Deploy (free tiers)

1. **Database — Neon:** create a project and copy its connection string. pgvector is
   available; the app runs `CREATE EXTENSION vector` on startup.
2. **API — Render:** New → Blueprint → select this repo (uses `render.yaml`). Set `DATABASE_URL`
   (Neon string), `GEMINI_API_KEY`, and `CORS_ORIGINS` (your Netlify URL).
3. **Web — Netlify:** import this repo (uses `netlify.toml`) and set
   `NEXT_PUBLIC_API_URL` to the Render URL.

Render's free plan sleeps when idle, so the first request after a pause can take ~50 seconds.
