# LidLens.ai architecture

Diagrams of the system as it is in the code today. They are Mermaid, so GitHub renders them and they diff like code. The older marketing diagrams are still in [`docs/images/`](images/).

1. [System view](#1-system-view)
2. [Pipeline flow](#2-pipeline-flow)
3. [One extraction call, with PII protection](#3-one-extraction-call-with-pii-protection)
4. [Kubernetes deployment](#4-kubernetes-deployment)
5. [Data on disk](#5-data-on-disk)
6. [Known limits](#6-known-limits)

## 1. System view

```mermaid
flowchart LR
  user["Browser"] -->|"HTTPS"| ingress["ingress-nginx<br/>TLS, rate limiting"]

  subgraph pod["lidlens pod (one replica)"]
    direction TB
    dash["dashboard<br/>Next.js 14, NextAuth v5<br/>:3000"]
    pipe["pipeline sidecar<br/>watchdog watcher + Prefect flow"]
    pvc[("shared PVC /app/data<br/>PDFs, JSON, CSV,<br/>preferences.db, chromadb")]
    dash --- pvc
    pipe --- pvc
  end

  prefect["prefect-server pod :4200<br/>flow run history, UI"]
  groq["Groq API<br/>gpt-oss-120b"]
  ollama["Ollama qwen2:7b<br/>local fallback"]

  ingress --> dash
  ingress -->|"Prefect UI"| prefect
  pipe -->|"register runs"| prefect
  pipe -->|"PII-sanitised prompts"| groq
  pipe -.->|"only when the Groq call fails"| ollama
```

The dashboard never calls an LLM. It reads the structured JSON and CSV the pipeline leaves on the shared volume, so either side can restart without the other noticing.

## 2. Pipeline flow

`watcher.py` debounces file events for two seconds, then triggers the `lidlens-pipeline` flow in `pipeline/flows.py`.

```mermaid
flowchart LR
  drop(["PDF dropped in<br/>watch_dir"]) --> watch["watcher.py<br/>watchdog, 2 s debounce,<br/>skips already processed"]
  watch --> flow

  subgraph flow["Prefect flow: lidlens_pipeline"]
    direction LR
    t1["unlock-pdfs<br/>pikepdf, passwords<br/>from cards.json"] --> t2["extract-transactions<br/>LLM extraction<br/>per page chunk"] --> t3["validate-extractions<br/>date, amount checks"] --> t4["convert-to-csv"] --> t5["index-to-rag<br/>ChromaDB upsert"]
  end

  t1 -.->|"nothing unlocked: stop"| stop(["flow ends"])
  t2 --> j[("structured JSON")]
  t4 --> c[("CSV")]
  t5 --> v[("ChromaDB vectors")]
  j --> dash["Dashboard reads on<br/>next request"]
  c --> dash
```

`unlock-pdfs` and `extract-transactions` retry once. An already-extracted statement is skipped, so re-running a batch is safe.

## 3. One extraction call, with PII protection

Every call to the cloud model is wrapped by LLM Guard's anonymise and deanonymise scanners (`pii_guard.py`).

```mermaid
sequenceDiagram
  autonumber
  participant X as pdf_extraction.run
  participant P as PIIGuard (LLM Guard)
  participant G as Groq
  participant O as Ollama

  X->>X: split page text into 4,000 character chunks
  loop each chunk
    X->>P: sanitize_input(prompt)
    P-->>X: prompt with names, cards, emails replaced by tokens
    X->>G: chat completion
    alt Groq answers
      G-->>X: JSON rows
      X->>P: sanitize_output(response)
      P-->>X: tokens mapped back, in memory only
    else Groq errors
      X->>O: same prompt, local model
      O-->>X: JSON rows
    end
    X->>X: parse JSON, append rows
  end
  X->>X: write structured JSON
```

If `llm-guard` cannot be imported, `PIIGuard` becomes a no-op and the pipeline logs a warning rather than stopping. That is an availability choice, and the reason the README should not be read as a hard guarantee that nothing sensitive reaches Groq.

## 4. Kubernetes deployment

```mermaid
flowchart TB
  subgraph xp["Crossplane (k8s/crossplane)"]
    claim["LidLensEnvironment claim"] --> comp["Composition"]
  end
  comp -->|"creates"| ns["Namespace lidlens"]
  comp -->|"creates"| pvc[("PVC 5Gi")]
  comp -->|"creates"| cm["ConfigMap config.yaml"]
  comp -->|"creates"| sec["Secrets"]

  subgraph ns2["namespace lidlens"]
    direction TB
    subgraph pod["Deployment lidlens, 1 replica"]
      init["initContainer init-dirs<br/>creates data directories"]
      c1["container dashboard<br/>Next.js :3000"]
      c2["container pipeline<br/>Python watcher"]
    end
    pf["Deployment prefect-server<br/>:4200"]
    np1["NetworkPolicy lidlens-netpol<br/>ingress only from ingress-nginx"]
    np2["NetworkPolicy prefect-netpol<br/>ingress only from lidlens pod<br/>and ingress-nginx"]
  end

  init --> c1
  init --> c2
  pvc --- c1
  pvc --- c2
  cm --- c1
  cm --- c2
  sec --- c1
  sec --- c2
  c2 -->|"PREFECT_API_URL"| pf
  np1 -.-> pod
  np2 -.-> pf
```

Why a sidecar rather than two deployments: the two containers share one volume with no network copy, one pod identity for RBAC and NetworkPolicy, and one thing to roll out.

## 5. Data on disk

| Directory under `/app/data` | Written by | Read by | Content |
|---|---|---|---|
| `card_statements_locked/` | user | unlock-pdfs | password-protected PDFs |
| `card_statements_unlocked/` | unlock-pdfs | extract-transactions | decrypted PDFs |
| `card_statements_structured/` | extract-transactions | validate, dashboard | one JSON file per statement |
| `card_statements_csv/` | convert-to-csv | dashboard | merged CSV |
| `chromadb/` | index-to-rag | rag_engine | transaction embeddings (all-MiniLM-L6-v2, local) |
| `preferences.db` | dashboard (`lib/db.ts`) | dashboard | SQLite in WAL mode: budgets, display names, UI settings. No balances, card numbers or amounts |

## 6. Known limits

Written down so they can be fixed in order.

- **The main extraction path is Groq, not Ollama.** Ollama is the fallback when a Groq call errors. The text is anonymised first, but transaction text does reach the cloud model.
- **The RAG index is written but not yet read during extraction.** `rag_engine.py` can retrieve similar past transactions as few-shot examples, but `pdf_extraction.py` does not call it, so category learning is not active in the current path.
- **Egress is open.** `lidlens-netpol` restricts ingress to ingress-nginx and allows all outbound traffic, because the pipeline needs Groq, Ollama, the Prefect server and a currency API. Pinning egress to those hosts would need an egress proxy or FQDN-aware policy.
- **Anonymisation is detection-based.** LLM Guard (Presidio) masks the entity types listed in `config.yaml`; an identifier it does not recognise is sent as is. The guard is on by default and fails closed, so a missing library or a scan error stops the call rather than sending raw text.
- **Decrypted PDFs are written to disk** in `card_statements_unlocked/` (see section 5), so the data volume should be treated as sensitive.
- **Single replica.** The shared PVC is the coordination point, so the pod does not scale horizontally.
