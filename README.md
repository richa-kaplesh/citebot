# CiteBot: an embeddable "chat with your docs" widget

**Answers you can verify. No made-up facts.**

CiteBot is a small product for businesses. A business uploads its documents (policies, brochures, menus) and gets one `<script>` tag for its website. Visitors chat with a branded bot that:

- answers **only** from those documents,
- **cites the source (file + page)** for every claim, with a clickable snippet,
- says *"I couldn't find that in the provided documents…"* instead of inventing an answer.

The same codebase ships a **demo pack**: three fictional demo bots, a sales landing page and an evaluation script.

| Page | URL |
|---|---|
| Landing page with live demos | `http://localhost:8000/` |
| Admin dashboard | `http://localhost:8000/admin` |
| Widget test page (hostile CSS) | `http://localhost:8000/static/test-host.html?key=pk_...` |
| API docs (FastAPI) | `http://localhost:8000/docs` |

Stack: Python 3.11, FastAPI, Groq (LLM), fastembed `BAAI/bge-small-en-v1.5` (local CPU embeddings), ChromaDB, SQLite, PyMuPDF. The widget, admin and landing pages are plain HTML/CSS/JS with no build step. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it works.

---

## Local setup

Requires Python 3.11+.

```powershell
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
```

Edit `.env`:

- `GROQ_API_KEY`: get a free key at console.groq.com. Check the model list there and set `GROQ_MODEL` if the default has changed.
- `MASTER_ADMIN_KEY`: any long random string. It is only used to create bots through the API.
- `DEMO_MODE=true` if you want the landing page's live demos.

Start the server:

```powershell
uvicorn app.main:app --reload
```

The first time something is embedded, the embedding model (~70 MB) is downloaded into `data/models/`.

## Try the demo

```powershell
python scripts/seed_demos.py
```

This creates three demo bots for fictional businesses (an HR handbook as a PDF, a real-estate brochure and a restaurant menu), ingests their documents and writes the public keys to `data/demo_keys.json`. It is safe to run again; use `--reset` to re-ingest after editing `demo/docs/`. Then open `http://localhost:8000/` (with `DEMO_MODE=true`).

The demo bots' admin keys are in `data/demo_admin_keys.json`, so you can log in to `/admin` as any of them.

## Create a bot for a client

From the command line:

```powershell
python scripts/create_bot.py --name "Acme Help" --color "#0F766E" --docs handbook.pdf faq.md
```

Or through the API:

```powershell
curl.exe -X POST http://localhost:8000/api/admin/bots -H "X-Master-Key: YOUR_MASTER_KEY" -H "Content-Type: application/json" -d '{\"name\": \"Acme Help\"}'
```

Both print the bot `id`, the `public_key` and the **admin key, shown once only** (only its hash is stored). Give the client the bot ID and admin key. They log in at `/admin` to upload documents, set branding, copy the snippet and read stats.

## Embed it on a website

```html
<script src="https://YOUR-DOMAIN/widget.js" data-bot-key="pk_xxx" defer></script>
```

Paste it just before `</body>`. The admin dashboard's **Embed** tab has instructions for WordPress, Wix/Squarespace and plain HTML. For production, add the client's site (e.g. `https://client.com`) under **Allowed websites** in the Branding tab; the chat then refuses requests from other sites.

Ask a question directly:

```powershell
curl.exe -X POST http://localhost:8000/api/chat -H "Content-Type: application/json" -d '{\"public_key\": \"pk_xxx\", \"message\": \"How many leave days do I get?\"}'
```

```json
{
  "answer": "Employees get 18 days of paid leave per year [1].",
  "citations": [{"n": 1, "filename": "northwind-handbook.pdf", "page": 2, "snippet": "Leave policy ..."}],
  "answered": true
}
```

## Run the tests

```powershell
python -m pytest -q
```

Groq is mocked and a small fake embedder is used, so the tests run offline in a few seconds.

## Run the evaluation

```powershell
python scripts/seed_demos.py
python scripts/eval.py                  # uses Groq if GROQ_API_KEY is set
python scripts/eval.py --retrieval-only # no LLM calls
```

For each demo bot it reports **recall@k** (the expected page was retrieved), **refusal accuracy** on out-of-scope questions, **false refusals**, **citation validity** (every `[n]` points at a real passage) and **average latency**, plus a sweep of `MIN_RELEVANCE` values. The report is printed and written to `data/eval_report.md`. The questions are in `demo/golden/`.

### About `MIN_RELEVANCE`

Refusal has two layers:

1. **Retrieval threshold.** If no chunk scores at least `MIN_RELEVANCE`, the bot returns the fallback **without calling the LLM**.
2. **The prompt.** Otherwise, the LLM is told to answer only from the numbered passages and to reply with the exact fallback sentence if they don't contain the answer.

With `bge-small`, on-topic and off-topic similarity scores overlap. For example, "a recipe for sushi" scores 0.69 against a restaurant menu. So the threshold can't catch everything. On the demo set, `0.50` keeps 100% retrieval recall while catching about half of off-topic questions before the LLM, so it is the default. Re-run the eval after changing documents or the embedding model.

## Deploy (Render or Railway)

The app is a single container. It needs a **persistent disk mounted at `/app/data`**, which holds the SQLite database, the vectors, the uploaded files and the model cache.

1. Push the repository to GitHub.
2. Create a new web service from the repo. Both Render and Railway detect the `Dockerfile`.
3. Add a persistent disk/volume mounted at `/app/data` (1 GB is plenty to start).
4. Set the environment variables from `.env.example`. In particular, set `GROQ_API_KEY`, a strong `MASTER_ADMIN_KEY`, and `PUBLIC_BASE_URL` to your public URL (e.g. `https://citebot.onrender.com`). Set `DEMO_MODE=true` only on a demo instance.
5. Deploy, then seed the demos or create bots from the service's shell: `python scripts/seed_demos.py`.

The container listens on `$PORT` and runs uvicorn with `--proxy-headers`, so rate limiting sees visitors' real IPs.

Local Docker run:

```powershell
docker build -t citebot .
docker run -p 8000:8000 --env-file .env -v citebot-data:/app/data citebot
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `GROQ_API_KEY` | (none) | Groq API key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq chat model (`llama-3.3-70b-versatile` from the spec is no longer offered) |
| `MASTER_ADMIN_KEY` | `change-me` | Needed to create bots via the API |
| `EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | fastembed model |
| `DATA_DIR` | `./data` | SQLite, Chroma, uploads, model cache |
| `TOP_K` | `5` | Chunks retrieved per question |
| `MIN_RELEVANCE` | `0.50` | Similarity below which chunks are ignored |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `800` / `150` | Characters per chunk / overlap |
| `MAX_UPLOAD_MB` | `20` | Max size per uploaded file |
| `RATE_LIMIT_PER_MIN` | `20` | Chat messages per bot per visitor IP per minute |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Used in the embed snippet; always allowed as an origin |
| `DEMO_MODE` | `false` | Enables `GET /api/demo/keys` for the landing page |

## Project layout

```
app/            FastAPI app: config, db, auth, rate limit, bots, rag/ pipeline, routes/
static/         widget.js, admin dashboard, landing page, test-host.html
demo/           fictional demo docs (+ generated PDF) and golden question sets
scripts/        create_bot.py, seed_demos.py, eval.py, build_demo_pdf.py
docs/           ARCHITECTURE.md
tests/          pytest suite (Groq mocked)
```

## Roadmap (out of scope for now)

- User accounts and self-service signup
- Payments and billing
- Streaming responses
- OCR for scanned PDFs
- DOCX support
- Multi-language support
- Hosted deployment (managed by us)
- Per-bot custom fallback wording
