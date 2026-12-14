# LidLens.ai

LidLens turns credit card statement PDFs into a spending dashboard. A Python watcher processes files on disk, and a Next.js app reads the resulting transactions so you can filter purchases, inspect merchants and compare spending with category budgets.

![LidLens spending dashboard](docs/images/dashboard.png)

## Where statement data goes

![Statement processing from the watched folder through PDF unlocking, model extraction and local JSON to the dashboard, CSV and optional index](docs/images/statement-processing-flow.svg)

The watcher starts a Prefect flow when it finds a statement. The flow uses saved card settings to unlock the PDF, reads its text layer, splits the text into chunks and requests transaction rows. It checks the resulting JSON, exports CSV and can index the transactions in ChromaDB. The dashboard reads the structured JSON directly. SQLite holds settings such as profiles and budget limits. [Flow definition](pipeline/flows.py) · [Transaction loader](lib/data-loader.ts) · [Settings database](lib/db.ts)

**Cloud processing.** The batch extractor sends prompt text to Groq. With the default PII guard enabled, the input scanner masks recognized identifiers first. Transaction details can still reach the provider. If the Groq call fails, the batch extractor can try a configured Ollama instance. The separate one-off upload route uses its own Groq extractor. Unlocked PDFs, extracted rows and preferences persist on local storage. [Batch extractor](pipeline/pdf_extraction.py) · [One-off extractor](pipeline/adhoc_extractor.py) · [PII guard](pipeline/pii_guard.py)

## Start the dashboard and watcher

From the repository root, use Docker with Compose and create a local environment file.

```sh
cp .env.example .env
```

Set `NEXTAUTH_SECRET` to a fresh random value (`openssl rand -base64 32` generates one), choose an `AUTH_PASSWORD` for dashboard sign-in, and set `GROQ_API_KEY` for cloud extraction. Set `NEXTAUTH_URL` to `http://localhost:3000` for this local setup. Google sign-in also requires OAuth credentials and an `ALLOWED_EMAILS` list.

```sh
docker compose up --build
```

Open `http://localhost:3000` for the dashboard and `http://localhost:4200` for Prefect. Compose runs the dashboard and watcher together, starts Prefect separately, and mounts the host’s `data/` directory. An Ollama fallback requires an instance reachable from the application container. [Compose services](docker-compose.yaml) · [Model and storage configuration](config.yaml)

## Process a first statement

1. Sign in and open **Profile**. Add a card and configure the password components for its statements. The batch unlocker derives candidate passwords from this information.
2. Place a disposable, text-based statement PDF in `data/card_statements_locked/`. Watch the flow in Prefect. A successful extraction creates a per-statement JSON file in `data/card_statements_structured/` and an export in `data/card_statements_csv/`.
3. Open the dashboard, filter the transactions, and compare dates and amounts with the source statement. Failed or unparseable chunks can yield incomplete results. Image-only PDFs need a text layer before this batch path can extract transactions.

The dashboard also has a one-off extraction page. For an overview of the interface, see the [budget view](docs/images/budget.png), [profile view](docs/images/profile_setup.png) and [recorded walkthrough](docs/images/lidlens_full_demo.webp).

## Development and checks

Use Node.js 20 or 22 with npm for the dashboard, and Python 3.11 with uv for the pipeline. Run commands from the repository root. With `.env` configured as above, these commands install dependencies and start the dashboard in development mode.

```sh
npm ci
uv sync --frozen --python 3.11
npm run dev
```

To run the watcher against a local Prefect server, start `uv run prefect server start` in a second terminal. In a third, run `PREFECT_API_URL=http://127.0.0.1:4200/api uv run python pipeline/watcher.py`.

```sh
npm run lint
npm run build
uv run --with pytest pytest pipeline/test_pii_guard.py
```

The guard tests cover missing scanner dependencies, a scan failure and explicit opt-out. They run without uploading a statement. The optional Gmail attachment component has its own [dependencies](components/MailAttachmentExtractor/pyproject.toml) and [tests](components/MailAttachmentExtractor/test_main.py). Those tests currently include expectations for an older attachment-processing signature and filename format.

Released under the [MIT License](LICENSE).
