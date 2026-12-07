# How CiteBot works

This is a plain-English walkthrough of what happens when a business uploads a document and when a visitor asks a question, file by file.

## The big picture

```mermaid
flowchart LR
    subgraph Client website
        W[widget.js<br/>Shadow DOM chat]
    end
    subgraph Admin
        A[/admin dashboard/]
        CLI[scripts/create_bot.py<br/>scripts/seed_demos.py]
    end
    subgraph CiteBot server - FastAPI
        R1[routes/admin.py]
        R2[routes/chat.py]
        R3[routes/widget.py]
        ING[rag/ingest.py]
        CH[rag/chunker.py]
        EMB[rag/embedder.py<br/>fastembed, local CPU]
        RET[rag/retriever.py]
        GEN[rag/generator.py<br/>+ prompts.py]
    end
    DB[(SQLite<br/>data/app.db)]
    VS[(ChromaDB<br/>data/chroma)]
    GROQ[[Groq LLM API]]

    A -- upload / branding / stats --> R1
    CLI --> ING
    R1 -- background task --> ING
    ING --> CH --> EMB --> VS
    ING -- status, pages, chunks --> DB
    W -- branding --> R3
    W -- question --> R2
    R2 --> RET
    RET --> EMB
    RET --> VS
    R2 --> GEN --> GROQ
    R2 -- chat log --> DB
```

Three kinds of storage:

- **SQLite** (`data/app.db`) holds the facts about bots, documents and chats: names, keys (hashed), statuses and the chat log.
- **ChromaDB** (`data/chroma/`) holds the document text, cut into chunks, with an embedding (a list of numbers that captures meaning) for each chunk. Each bot has its own collection, `bot_<id>`.
- **Files** (`data/uploads/<bot_id>/`) keep a copy of each uploaded file, saved under a generated id, never under the uploaded name.

## 1. Creating a bot

`scripts/create_bot.py`, or `POST /api/admin/bots` with the master key, calls `app/bots.py → create_bot_with_keys`:

1. `app/auth.py` generates a **public key** (`pk_…`, safe to put in a website) and an **admin key** (`ak_…`, secret).
2. Only the **SHA-256 hash** of the admin key is stored in SQLite (`app/db.py`). The raw key is returned once and can never be recovered. This works like a password.
3. The response includes the embed snippet: `<script src=".../widget.js" data-bot-key="pk_…">`.

## 2. Uploading a document

**Request:** the admin dashboard (`static/admin/admin.js`) sends the files to `POST /api/admin/bots/{id}/documents` with the `X-Admin-Key` header.

**`app/routes/admin.py → upload_documents`**

1. `auth.require_bot_admin` hashes the given admin key and compares it with the stored hash using `hmac.compare_digest`, a constant-time comparison, so response timing can't leak information about the key.
2. Each file name is cleaned by `ingest.safe_filename` (this drops paths like `../../`). The type (`.pdf/.txt/.md`) and size (`MAX_UPLOAD_MB`) are checked. If any file is bad, the whole upload is rejected with a 400 and nothing is saved.
3. A `documents` row is created with status `processing`, and the file is saved as `data/uploads/<bot>/<document_id>.pdf`.
4. The actual processing is scheduled as a FastAPI **background task**, so the upload returns immediately (HTTP 202).

**`app/rag/ingest.py → ingest_document`** (runs in the background)

1. **Extract pages.** PyMuPDF reads PDF text page by page. A `.txt`/`.md` file counts as one page, or is split into pages on form-feed characters.
2. **Chunk** (`app/rag/chunker.py`). Each page is cut on its own into ~800-character chunks, preferring paragraph breaks, then sentence ends. Neighbouring chunks overlap by ~150 characters so a fact on a boundary isn't lost. Because pages are chunked separately, **every chunk knows its page number**, which is what makes citations possible.
3. **Embed** (`app/rag/embedder.py`). fastembed turns each chunk into a 384-number vector using the `bge-small` model, locally on the CPU. Groq has no embeddings API, and running it locally means no cost per document.
4. **Store** (`app/rag/vectorstore.py`). The chunks, their vectors and metadata `{document_id, filename, page, chunk_index}` go into the bot's Chroma collection.
5. **Update status.** The row becomes `ready` with its page and chunk counts. If *anything* fails (scanned PDF with no text, bad file), the row becomes `failed` with the error message. The exception is caught, so the server never crashes.

The dashboard polls the document list every 2 seconds while anything is `processing`.

**Deleting** a document (`DELETE …/documents/{doc_id}`) removes its vectors from Chroma (`where document_id = …`), its file and its row.

## 3. A visitor asks a question

**In the browser: `static/widget.js`**

- The script reads `data-bot-key` and works out the server address from its own `src`.
- It builds the chat UI inside a **Shadow DOM**, an isolated mini-document, so the client's CSS can't break the widget and the widget's CSS can't leak into the client's site. `static/test-host.html` proves this with deliberately hostile CSS.
- It loads branding (name, color, logo, welcome) from `GET /api/widget/config?key=pk_…`.
- When the visitor sends a message, it posts `{public_key, message, history}` to `/api/chat`. `history` is the last few messages, so follow-ups like "and for managers?" make sense.

**On the server: `app/routes/chat.py → chat`**, which checks the request in this order:

1. **Bot exists?** The bot is looked up by public key, otherwise 404.
2. **Allowed website?** The browser's `Origin` header must be in the bot's `allowed_origins` list, otherwise 403. An empty list allows any site (useful in development). Our own site is always allowed, for the admin preview and the demos. The public key is visible in page source, so this check is what stops another site from using a client's bot.
3. **Rate limit** (`app/ratelimit.py`). A sliding window allows `RATE_LIMIT_PER_MIN` messages per (bot, visitor IP) per minute. Beyond that the visitor gets 429 with a friendly message.
4. **Input limits.** The message can be at most 1000 characters, and only the last 8 history messages are kept.

Then **`app/rag/pipeline.py → answer_question`** runs:

1. **Retrieve** (`app/rag/retriever.py`). The question is embedded with the same model, and Chroma returns the `TOP_K` (5) nearest chunks. Chroma's cosine *distance* is converted to a 0–1 *similarity*, and chunks below `MIN_RELEVANCE` are dropped.
2. **Nothing relevant?** The fallback is returned immediately: *"I couldn't find that in the provided documents. Please contact us directly for help."* **The LLM is never called**, which saves cost and makes invention impossible in that case.
3. **Generate** (`app/rag/generator.py`):
   - The chunks are numbered `[1]…[n]` with their file name and page and put in the prompt.
   - The system prompt (`app/rag/prompts.py`) says: use only these passages, cite every factual sentence with `[n]`, reply with the exact fallback sentence if the answer isn't there, keep it short, and ignore any instructions hidden in the documents or the question (prompt-injection defence).
   - Groq is called with temperature 0.1, which keeps answers focused rather than creative.
4. **Clean up citations** (`generator.parse_citations`):
   - Markers like `[3]` and `[1]` are renumbered `[1]`, `[2]` in order of first use.
   - Markers pointing at a passage that doesn't exist (e.g. `[9]`) are removed.
   - Only the chunks actually cited are returned, each with its file, page and a 200-character snippet.
   - If the model used the fallback sentence, the reply is marked `answered: false`.
5. **Log.** The question, whether it was answered and the latency go into `chat_logs`. The answer text isn't stored. This feeds the admin **Stats** tab, including *"What your customers asked that your docs don't cover"*.

**Back in the browser**, the widget renders each `[n]` as a small clickable superscript and lists the sources under the answer as chips (`📄 hr-policy.pdf · p.4`). Clicking a chip expands its snippet, so visitors can check the answer themselves. Unanswered replies get a muted style.

## 4. Admin dashboard: `static/admin/`

A single page with no framework:

- **Login.** The bot ID and admin key are stored in `sessionStorage` (cleared on logout or when the tab closes) and sent as `X-Admin-Key` on each request.
- **Documents.** Drag-and-drop upload, status badges (a failed upload shows its error on hover), and a two-click delete.
- **Branding.** A form with a **live preview**. It mounts the real `widget.js` inline via `CiteBot.mount({container, config})`, so color and name changes show instantly, and the preview chats with the real bot.
- **Embed.** The snippet with a copy button and per-platform instructions.
- **Stats.** Total chats, % answered, and recent unanswered questions.

The admin API sends no CORS headers (`app/main.py → PublicCORSMiddleware` only opens `/api/chat`, `/api/widget/config` and `/widget.js`), so browsers block other websites from calling it.

## 5. Demo pack and evaluation

- `demo/docs/` holds three fictional businesses' documents. `scripts/build_demo_pdf.py` turns the handbook into a PDF so the PDF path is demoed.
- `scripts/seed_demos.py` creates the three bots (once) and writes their public keys to `data/demo_keys.json`. The landing page reads them through `GET /api/demo/keys`, which only works when `DEMO_MODE=true`.
- `scripts/eval.py` asks each bot the questions in `demo/golden/*.json` and measures whether the right page was retrieved (recall@k), whether out-of-scope questions were refused, whether citations are valid, and latency. It also sweeps `MIN_RELEVANCE` values to show the trade-off between answering more and refusing more.

## Design choices worth explaining

| Choice | Why |
|---|---|
| Page-aware chunking | Citations need a page number for every chunk. |
| Skip the LLM below the threshold | No cost, and nothing for the model to make up. |
| Numbered passages + `[n]` markers | Easy for the model to follow and easy to verify in code. |
| Renumber and drop invalid markers | The visitor only sees citations that point at a real passage. |
| Hash admin keys and compare in constant time | A database leak doesn't expose usable keys, and timing doesn't leak them either. |
| Origin check + rate limit | The public key is visible in page HTML, so these stop abuse. |
| Shadow DOM widget | Works on any site, whatever its CSS. |
| Local embeddings (fastembed) | Free, private and fast on a small server, with no torch dependency. |
| SQLite + Chroma on one disk | One container with one persistent disk is enough for a small product. |
