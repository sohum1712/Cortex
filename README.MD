<div align="center">

# Cortex

**Your documents, answered — with citations you can check.**

A Retrieval-Augmented Generation (RAG) web app: add documents or web pages, ask in plain language, and open the exact passage behind each answer.

![Python](https://img.shields.io/badge/Python-3.11+-000000?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)
![Groq](https://img.shields.io/badge/LLM-Groq-000000?style=flat-square)
![ChromaDB](https://img.shields.io/badge/Vector%20store-ChromaDB-000000?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-000000?style=flat-square)

![Cortex landing page](docs/screenshots/01-landing.png)

</div>

---

## Contents

[Screenshots](#screenshots) · [Features](#features) · [Workflow](#workflow) · [Tech stack](#tech-stack) · [Services used](#services-used) · [Project structure](#project-structure) · [API routes](#api-routes) · [Run locally](#run-locally) · [Configuration](#configuration) · [Deploy](#deploy) · [Security and privacy](#security-and-privacy) · [Limitations](#limitations) · [Roadmap](#roadmap)

## Screenshots

![Full landing page](docs/screenshots/02-landing-full.png)

| Empty workspace | Sources added |
|---|---|
| ![Empty workspace](docs/screenshots/03-workspace-empty.png) | ![Sources added](docs/screenshots/04-ready.png) |

| Cited answer with the source margin | Library panel |
|---|---|
| ![Cited answer](docs/screenshots/06-cited-answer.png) | ![Library panel](docs/screenshots/05-library.png) |

| Sign up | Account |
|---|---|
| ![Sign up](docs/screenshots/08-signup.png) | ![Profile and settings](docs/screenshots/09-account-full.png) |

| Privacy policy | Page not found |
|---|---|
| ![Privacy policy](docs/screenshots/11-privacy.png) | ![Page not found](docs/screenshots/10-not-found.png) |

![Dark theme](docs/screenshots/07-dark.png)

| Mobile workspace | Mobile library | Mobile landing |
|---|---|---|
| <img src="docs/screenshots/12-mobile-app.png" width="250" alt="Mobile workspace"> | <img src="docs/screenshots/13-mobile-library.png" width="250" alt="Mobile library"> | <img src="docs/screenshots/14-mobile-landing.png" width="250" alt="Mobile landing page"> |

*The documents and account in these screenshots are fictional, and the answers in them are scripted test replies.*

## Features

**How it answers**

- Starts with the direct answer, bolds the key figure, and uses a table for comparisons
- Says what is missing instead of guessing, and knows which files you have loaded
- Each passage carries its file name and section heading, so similar documents are not mixed up
- Small projects are read whole; larger ones use hybrid search, with more passages for "compare" and "list all" questions
- Follow-ups such as "and in Canada?" are searched together with the previous question
- Keeps web and email addresses that are only clickable links in a PDF or Word file
- Suggests two next questions, and lets you limit a question to chosen files

Files added before this version need to be uploaded again to get headings and link addresses.

**Everything else**

- **Sources:** PDF (with OCR for scans), Word, text, Markdown, web pages, and a built-in sample.
- **Cited answers:** numbered citations open the passage, with the PDF page number.
- **Hybrid search:** meaning (vectors) plus exact words (BM25), merged by rank.
- **Projects and chats:** separate document sets, several saved chats each, Markdown export.
- **Guest or account:** try without signing up; creating an account keeps your work.
- **Plans and limits:** daily question limits per plan and for the whole site.
- **Site:** landing page, privacy, terms, 404, icons, web app manifest, social share image.
- **Themes:** light and dark, desktop and mobile, keyboard friendly.

### Plans

| | Guest | Free account | Pro |
|---|---|---|---|
| Questions per day | 20 | 100 | 1000 |
| Projects | 2 | 10 | 50 |
| Sources per project | 5 | 20 | 100 |

### Accounts

- Sign up with email and password, or continue with Google or GitHub
- Email confirmation and "forgot password" links (needs a Brevo key)
- Profile and settings: name, password, email change, connected accounts, sign out other devices, data export, delete account
- Until an email is confirmed, an account gets the guest question limit (only when email is set up)

Pro has no payment flow yet. An administrator assigns it:

```bash
python manage.py set-plan someone@example.com pro
```

## Workflow

```mermaid
flowchart LR
    L[Landing /] --> A[Workspace /app<br/>as guest]
    L --> S[/signup/]
    A --> P[Pick or create<br/>a project]
    P --> D[Add sources]
    D --> C[Ask in a chat]
    C --> V[Open citations]
    V --> C
    A --> S
    S --> A2[Same projects,<br/>higher limits] --> AC[/account/]
```

### Indexing and answering

```mermaid
flowchart TB
    F[File or link] --> X[Extract text<br/>pypdf, OCR, DOCX, HTML]
    X --> K[Chunks: 800 chars, 100 overlap]
    K --> E[Embed: all-MiniLM-L6-v2 ONNX]
    E --> DB[(SQLite or Postgres<br/>text and vectors)]
    Q[Question] --> M{Summary request?}
    M -- yes --> O[Passages spread over all sources]
    M -- no --> H[Vector search + BM25<br/>rank fusion]
    DB --> O
    DB --> H
    O --> PR[Rules + history + numbered passages]
    H --> PR
    PR --> G[Groq] --> R[Streamed answer with citations] --> SQ[(Database)]
```

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, Flask (app factory), Gunicorn (1 process, 8 threads) |
| RAG | LangChain (`langchain-core`, `langchain-groq`, text splitters) |
| Search | Cosine similarity with NumPy + BM25 keyword ranking |
| Database | SQLite locally, Postgres when `DATABASE_URL` is set |
| Auth | Email and password (scrypt), Google and GitHub OAuth, signed cookie |
| OCR | Tesseract (in the Docker image) |
| Embeddings | all-MiniLM-L6-v2 on ONNX Runtime (in process, no PyTorch) |
| LLM | Groq, default `openai/gpt-oss-20b` |
| Parsing | pypdf, BeautifulSoup, requests |
| Frontend | Plain HTML, CSS and JavaScript; marked + DOMPurify for Markdown |
| Embedding runtime | The ONNX model and tokenizer bundled with the `chromadb` package |

## Services used

| Service | Purpose | Key needed | What is sent |
|---|---|---|---|
| [Groq API](https://console.groq.com) | Writes answers | `GROQ_API_KEY` | Question, recent chat, retrieved passages |
| Chroma model bucket (AWS S3) | One-time embedding model download (~80 MB) | No | Nothing |
| jsDelivr CDN | marked and DOMPurify scripts | No | Standard browser request |
| Google Fonts | Inter and Space Grotesk | No | Standard browser request |
| Neon (hosted) | Postgres database | `DATABASE_URL` | Accounts, document text, chats |
| Brevo | Confirmation and reset emails | `BREVO_API_KEY` | Recipient address and the message |
| Google, GitHub | Social sign-in | Client ID and secret | The sign-in request |
| Sentry (optional) | Error reports | `SENTRY_DSN` | Error details, no request bodies |
| Render or Railway (optional) | Hosting | Account | Your code |

## Project structure

```
├── app.py · wsgi.py · manage.py · config.py
├── backend/
│   ├── factory.py      # app setup, security headers, monitoring
│   ├── pages.py        # HTML pages, favicon, manifest, robots
│   ├── auth.py         # passwords, email links, account settings
│   ├── oauth.py        # Google and GitHub sign-in
│   ├── mail.py         # account emails
│   ├── routes.py       # projects, sources, chats, questions
│   ├── services.py     # guests and users, plans, limits, cleanup
│   ├── db.py           # queries
│   └── web.py          # request helpers, cross-site check
├── core/
│   ├── loaders.py      # PDF, OCR, DOCX, text, safe web fetching
│   ├── database.py     # SQLite / Postgres and the schema
│   ├── embeddings.py · chunking.py · vector_store.py · ranking.py
│   ├── llm_rag.py      # retrieval, prompt, streaming
│   └── sample.py
├── frontend/
│   ├── templates/      # base, landing, app, auth, forgot, reset, account, notice, privacy, terms, 404
│   └── static/         # css, js, icons, img, favicon.svg
├── tests/ · eval/ · docs/screenshots/
└── Dockerfile · render.yaml · railway.toml · gunicorn.conf.py
```

## API routes

**Pages:** `/` · `/app` · `/login` · `/signup` · `/forgot` · `/reset` · `/notice/<kind>` · `/account` · `/pricing` · `/privacy` · `/terms`
**Files:** `/favicon.ico` · `/site.webmanifest` · `/robots.txt`

| Method | Route | Body |
|---|---|---|
| GET | `/api/health` | |
| GET | `/api/state?project=&chat=` | |
| POST | `/api/auth/signup`, `/api/auth/login` | `{"email","password"}` |
| POST | `/api/auth/logout` | |
| POST | `/api/auth/forgot` | `{"email"}` |
| POST | `/api/auth/reset` | `{"token","password"}` |
| POST | `/api/auth/resend` | |
| GET | `/verify`, `/confirm-email` | `?token=` from the email |
| GET | `/auth/<google\|github>` and `/callback` | OAuth |
| PATCH | `/api/account` | `{"name"}` |
| POST | `/api/account/password` | `{"current","password"}` |
| POST | `/api/account/email` | `{"email","current"}` |
| POST | `/api/account/logout-all` | |
| DELETE | `/api/account/providers/<name>` | |
| GET | `/api/account/export` | |
| DELETE | `/api/account` | `{"password"}` or `{"confirm":"DELETE"}` |
| POST | `/api/projects` | `{"name"}` |
| PATCH, DELETE | `/api/projects/<pid>` | `{"name"}` for PATCH |
| POST | `/api/projects/<pid>/upload` | multipart `files` |
| POST | `/api/projects/<pid>/url` | `{"urls":[…]}` (max 5) |
| POST | `/api/projects/<pid>/sample` | |
| DELETE | `/api/projects/<pid>/sources/<sid>` | |
| POST | `/api/projects/<pid>/chats` | |
| DELETE | `/api/chats/<cid>` | |
| POST | `/api/chats/<cid>/messages` | `{"message", "sources"?}`, answered as Server-Sent Events |

Events: `{"sources":[…]}`, then `{"token":"…"}` repeated, then `{"done":true}` or `{"error":"…"}`.
Errors are JSON `{"error":"…"}` with status 400, 401, 403, 404, 409, 413, 429 or 503.

## Run locally

Get a free API key at [console.groq.com](https://console.groq.com).

**Windows (PowerShell)**

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then put your GROQ_API_KEY in .env
python app.py
```

**macOS / Linux**

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then put your GROQ_API_KEY in .env
python app.py
```

Open http://localhost:5000. The first document you add downloads the embedding model once.

**Tests**

```bash
python -m unittest discover -s tests -v
```

**Retrieval quality** (30 questions on fictional documents, in `eval/questions.json`)

```bash
python eval/run_eval.py             # search only
python eval/run_eval.py --answers   # also asks the model; uses Groq quota
python eval/hard.py --retrieval     # similar documents and follow-ups; free
python eval/hard.py                 # the same, scoring the model's answers (14 requests)
```

On this set both plain vector search and hybrid search find the right passage in the top 3 for 30 of 30 questions (28 ranked first). The set is too easy to show a difference, so add questions from your own documents.

`eval/hard.py --retrieval` uses four near-identical handbooks: the model is given the needed text for 11 of 11 questions (10 of 11 with an approximation of the earlier search). The full answer score for this version has not been measured yet.

With `--answers` (model `openai/gpt-oss-20b`), 30 of 30 replies included a citation and none said the answer was missing (measured on the previous version of the prompt). The script does not check that each answer is correct.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `GROQ_API_KEY` | — | Required |
| `GROQ_MODEL` | `openai/gpt-oss-20b` | Any Groq chat model |
| `GROQ_FALLBACK_MODELS` | `openai/gpt-oss-120b,llama-3.3-70b-versatile` | Tried in order when a model is rate limited or missing |
| `SECRET_KEY` | generated into `DATA_DIR` | Signs the workspace cookie; set it in production |
| `COOKIE_SECURE` | `false` | `true` behind HTTPS |
| `TRUST_PROXY` | `0` | Reverse proxies in front (1 on Render and Railway) |
| `DATA_DIR` | `./data` | Where local data is stored |
| `DATABASE_URL` | — | Postgres connection string; empty uses SQLite |
| `PUBLIC_URL` | — | Site address used in email and sign-in links (Render sets it) |
| `BREVO_API_KEY`, `MAIL_FROM` | — | Turn on confirmation and reset emails |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | — | Turn on Google sign-in |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | — | Turn on GitHub sign-in |
| `WORKSPACE_TTL_DAYS` | `30` | Delete unused guest projects at startup; `0` keeps them |
| `GUEST_` / `FREE_` / `PRO_DAILY_QUESTIONS` | `20` / `100` / `1000` | Questions per day per plan |
| `DAILY_QUESTION_LIMIT` | `2000` | Questions per day for the whole site |
| `AUTH_PER_MINUTE` | `10` | Sign-up and login attempts per IP |
| `CONTACT_EMAIL` | — | Shown on privacy and terms pages |
| `SENTRY_DSN` | — | Error monitoring |
| `OCR_MAX_PAGES` | `30` | Scanned pages read per PDF; `0` disables |
| `MAX_UPLOAD_MB` / `MAX_SOURCES` | `20` / `20` | Per request / per project on the Free plan |
| `CHAT_PER_MINUTE` / `INGEST_PER_MINUTE` | `20` / `10` | Per IP address |
| `TOP_K`, `CHUNK_SIZE`, `CHUNK_OVERLAP` | `8`, `800`, `100` | Retrieval tuning |
| `FULL_CONTEXT_CHARS` | `10000` | Projects with less text than this are sent to the model whole |
| `EMBED_CACHE_DIR` | `~/.cache/chroma/…` | Embedding model location |
| `EMBED_PROVIDER` | `onnx` | `ollama` for local development (install `langchain-ollama`) |

A local `.env` file takes priority over variables already set on your machine.

## Deploy

### Free: Render + Neon + Brevo

The app peaked at about **290 MB** in a local test, inside Render's 512 MB free instance. Render's free disk is wiped on restart, so data goes to Neon, and it blocks email ports, so mail goes through Brevo's API.

1. **Neon** ([neon.com](https://neon.com)): create a project and copy the connection string.
2. **Brevo** ([brevo.com](https://www.brevo.com)): verify a sender address and create an API key.
3. **Render**: push to GitHub, then New → Blueprint → select the repo. Enter `GROQ_API_KEY`, `DATABASE_URL`, `BREVO_API_KEY`, `MAIL_FROM`.
4. **Google** ([console.cloud.google.com](https://console.cloud.google.com/apis/credentials)): create an OAuth client of type "Web application" with redirect URL `https://YOUR-APP.onrender.com/auth/google/callback`.
5. **GitHub** ([github.com/settings/developers](https://github.com/settings/developers)): create an OAuth app with callback `https://YOUR-APP.onrender.com/auth/github/callback`.
6. Add both IDs and secrets in Render. In the Render shell or locally with the same variables, run `python manage.py check`.

Free-tier trade-offs: the service sleeps when idle, so the first visit is slow; Neon, Brevo and Groq each have their own limits; scanned PDFs are not read without the Docker image.

### Other hosts

```bash
docker build -t cortex .
docker run -p 5000:5000 -e GROQ_API_KEY=your_key -e SECRET_KEY=long_random_string \
  -e COOKIE_SECURE=false -e TRUST_PROXY=0 -v cortex-data:/app/data cortex
```

Without `DATABASE_URL`, keep `DATA_DIR` on persistent storage. Keep one Gunicorn process: the rate limiter is in memory.

### Before you launch

- [ ] Run `python manage.py check` against the production settings.
- [ ] Sign up, receive both emails, and try Google and GitHub sign-in on the live site.
- [ ] Set `CONTACT_EMAIL` and have the privacy policy and terms checked for your country.
- [ ] Watch the Groq limits: `openai/gpt-oss-20b` allowed 100 requests a day on the tier used in development, shared by all visitors.

## Security and privacy

- Uploaded files are not stored; extracted text, vectors and chats are kept until deleted or expired.
- Guests and accounts can reach only their own projects and chats.
- Passwords are stored as salted scrypt hashes. Login and sign-up are rate limited.
- Web links to private or internal addresses are blocked. DNS rebinding could still get past this, so restrict outbound traffic if the host has a private network.
- Model output is sanitised; a Content Security Policy and cross-site request check are on.
- Never commit `.env`. Rotate any key that has been shared.

## Limitations

- Projects added before storage moved into the database must be uploaded again.
- No payments.
- One server instance only.
- OCR is English only and needs the Docker image (or a local Tesseract).
- Web pages that need JavaScript or a login cannot be read.
- Answers can be wrong; check the cited passage.

## Roadmap

- [ ] Payments for the Pro plan
- [ ] Cross-encoder re-ranking
- [ ] pgvector and Redis, to run more than one instance
- [ ] Self-host fonts and scripts

## License

[MIT](LICENSE)
