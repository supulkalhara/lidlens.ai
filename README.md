# LidLens.ai

LidLens turns password-protected credit card statements into an inspectable transaction history. Drop a PDF into a watched folder, follow the extraction in Prefect, then open the Next.js dashboard to review purchases, merchants and category budgets. The dashboard reads the same per-statement JSON that the pipeline exports to CSV, so a developer can inspect the rows behind a chart and compare them with the PDF.

[Quickstart](#start-the-dashboard-and-watcher) · [Extraction pipeline](#from-pdf-to-transaction-rows) · [Privacy](#what-the-model-provider-receives) · [Offline example](#try-the-row-validator-without-a-statement) · [Demo](docs/images/lidlens_full_demo.webp)

![Dashboard showing the transaction and spending views](docs/images/dashboard.png)

## From PDF to transaction rows

| Stage | What happens | What you can inspect |
| --- | --- | --- |
| Intake and unlock | A directory watcher batches new PDF events. A Prefect flow uses the saved card profile to generate candidate passwords and opens the file locally. | Flow run and the PDF in `data/card_statements_unlocked/` |
| Text and extraction | The batch extractor reads the PDF text layer page by page, splits each page into chunks of up to 4,000 characters, and asks for an array of transactions from each chunk. | Per-statement JSON in `data/card_statements_structured/` |
| Validation and export | Python checks the decoded fields, reports suspicious rows and writes a CSV with nine fixed columns. | Validation issues in the flow logs and per-statement CSV in `data/card_statements_csv/` |
| Presentation and indexing | Next.js reads the structured JSON. SQLite stores profiles, budgets and preferences. The optional ChromaDB index stores searchable transaction descriptions and metadata. | Dashboard filters, CSV exports and the local index when enabled |

The extraction prompt asks for a positive amount and a separate debit or credit direction. It preserves installment progress and asks the model to exclude balances and totals. Those choices let a refund and a purchase share a schema while remaining distinguishable in the dashboard. The dashboard reads the JSON even when indexing is disabled. [Prefect flow](pipeline/flows.py) · [Extraction prompt and chunk loop](pipeline/pdf_extraction.py) · [CSV fields](pipeline/json_to_csv.py) · [Dashboard loader](lib/data-loader.ts)

## What the model provider receives

![Data boundary showing local PDFs, text chunks sent to Groq, and model results returned for local parsing](docs/images/batch-extraction-data-boundary.svg)

Groq is the first model call on the batch path. With the default PII guard enabled, the host scans each prompt and masks recognized identifiers before transmission. Transaction descriptions and amounts can still reach the provider. A missing scanner or an input-scan failure stops guarded input processing. The batch path can fall back to a configured Ollama endpoint on a Groq error. The dashboard’s one-off upload uses a separate Groq extractor.

Decrypted PDFs and structured results remain in the host’s data directory. Anyone handling that directory or its backups is handling statement data. [PII guard](pipeline/pii_guard.py) · [One-off extractor](pipeline/adhoc_extractor.py) · [End-to-end flow diagram](docs/images/statement-processing-flow.svg)

## Try the row validator without a statement

This example runs the repository’s validator with a fictional purchase. It needs uv and two configuration dependencies. It uses no model, API key or financial document. Run it from the repository root.

```sh
PYTHONPATH=pipeline uv run --no-project --with pyyaml --with python-dotenv python - <<'PYTHON'
from validate_extractions import validate_transaction

row = {
    "transaction_date": "04 Jan 2025", "description": "Example Books",
    "amount": 2400, "currency": "LKR", "direction": "debit",
    "category": "shopping", "is_installment": False,
    "installment_paid": None, "installment_total": None,
}
print(validate_transaction(row, 1))
print(validate_transaction({**row, "direction": "refund"}, 1))
PYTHON
```

The first call prints `[]`. The second prints `["Row 1: Invalid direction 'refund'"]`. A real refund should carry the `credit` direction in this schema. A row can pass every field check and still have the wrong amount. A chunk that fails to parse can also leave transactions out entirely. To evaluate a new statement format, compare the output with the source PDF for missing or duplicate rows, amount and direction mismatches, and incomplete installments. The validator reports findings, and the flow continues to CSV export. [Validation rules](pipeline/validate_extractions.py)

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
