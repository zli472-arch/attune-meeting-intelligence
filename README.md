# Attune

**Meeting intelligence with receipts.** Attune turns timestamped transcripts into direct answers, decisions, action items, and risks. Every answer links back to the exact moment in the conversation.

![Attune grounded answer interface](screenshots/attune-chat.png)

This is my submission for **Option 3: Meeting Intelligence System**. I chose it because meeting transcripts have useful structure that generic document chat often throws away: speakers, chronology, commitments, and disagreement. The interface and retrieval pipeline preserve that structure instead of treating a meeting as a bag of paragraphs.

## What works

- Upload `.txt`, `.md`, or WebVTT transcripts with speaker labels and timestamps.
- Parse and index speaker turns with one-turn overlap—no chunk cuts a sentence in half.
- Ask conversational questions and get timestamped, clickable citations.
- Extract decisions, action items, owners, dates, risks, and repeated topics.
- Inspect the original transcript and search within it.
- Run the complete demo without an API key; add OpenAI for richer synthesis.
- Persist meetings and conversations in SQLite.
- Measure request, retrieval, generation, and end-to-end latency.
- Run in a non-root container with a health check.

The repository includes three sample meetings, so the first run is not an empty screen.

## Quick start

Requirements: Python 3.10+ and `make`. Python 3.12 is used in the container.

```bash
make install
make dev
```

Open [http://localhost:8000](http://localhost:8000). No API key is required; Attune starts in local demo mode with deterministic feature-hashed embeddings and extractive answer synthesis.

For model-generated answers and semantic embeddings:

```bash
export OPENAI_API_KEY="your-key"
make dev
```

Configuration is documented in [`.env.example`](.env.example). To run the container:

```bash
cp .env.example .env
docker compose up --build
```

Useful commands:

```bash
make test       # 12 unit and API integration tests
make lint       # Ruff static checks
make eval       # deterministic retrieval regression set
make check      # lint + tests + retrieval evaluation
```

FastAPI's interactive API documentation is available at `/api/docs`; Prometheus metrics are at `/metrics`.

## Architecture

```mermaid
flowchart LR
    UI[Browser UI<br/>HTML · CSS · JavaScript]
    API[FastAPI<br/>validation · persistence · timing]
    Parse[Transcript parser<br/>speaker-aware chunker]
    Embed[Embedding provider<br/>OpenAI or local fallback]
    DB[(SQLite<br/>FTS5 + vector blobs)]
    Retrieve[Hybrid retriever<br/>BM25 + cosine + RRF]
    Answer[Answer service<br/>Responses API or local synthesis]
    Guard[Citation validator<br/>grounding guardrails]

    UI -->|upload / ask| API
    API --> Parse --> Embed --> DB
    API --> Retrieve
    DB --> Retrieve
    Embed --> Retrieve
    Retrieve --> Answer --> Guard --> API --> UI
```

The application is deliberately one deployable unit. There is still a real boundary between the JSON API and the browser client, but no frontend build chain is required. For an assessment-sized system, that removes setup and dependency cost without coupling retrieval logic to the UI.

More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Ingestion path

1. Validate the extension, UTF-8 encoding, and 2 MB size limit.
2. Parse common `[mm:ss] Speaker: text` formats and WebVTT cues.
3. Build chronological windows targeting 150 words, capped at 230 words, with one complete speaker turn of overlap.
4. Embed chunks in bounded batches of 64. If the provider is unavailable, ingestion falls back to the deterministic local vector space and records that model on the meeting.
5. Store raw turns, chunks, embeddings, and FTS5 terms in one transaction.

### Question path

1. Embed the question in the same vector space used during ingestion.
2. Retrieve up to 12 candidates independently from FTS5/BM25 and cosine similarity.
3. Fuse the rank lists with reciprocal-rank fusion (`k=60`, lexical weight `0.55`, vector weight `0.45`). Rank fusion avoids pretending BM25 and cosine scores are directly comparable.
4. Send the six best full chunks to the answer layer. The UI receives smaller snippets.
5. Ask the model to cite source labels such as `[S2]`; remove any citation label that was not in the supplied context.
6. Return sources and retrieval/generation timing separately, then persist both sides of the exchange.

## RAG and LLM decisions

### Final choices

| Concern | Choice | Why |
|---|---|---|
| Answer model | `gpt-5.6-terra`, low reasoning effort, through the Responses API | A well-defined grounded synthesis task benefits more from low latency and disciplined context than maximum reasoning depth. The model is configurable rather than hard-wired. |
| Embeddings | `text-embedding-3-small`, reduced to 512 dimensions | Good cost/latency trade-off; shortening the vector reduces storage and brute-force scan cost for this scale. |
| Offline mode | 384-dimensional feature hashing with a small domain synonym map | Makes the assessment fully runnable and deterministic without pretending the fallback is equivalent to a learned semantic model. |
| Vector store | SQLite BLOB vectors plus FTS5 | Zero-service setup, transactional ingestion, and excellent performance for the supplied scale. A Python cosine scan is intentionally not the production answer. |
| Retrieval | Hybrid BM25 + vector search, fused with RRF | Exact terms matter in meetings—names, dates, ticket IDs—while embeddings recover paraphrases. Hybrid retrieval handles both. |
| Orchestration | Plain typed Python services | The flow has four understandable steps. An orchestration framework would add abstraction without reducing current complexity. |

OpenAI's current documentation describes the [Responses API](https://developers.openai.com/api/docs/guides/text?api-mode=responses) and the supported [`dimensions` parameter for v3 embeddings](https://developers.openai.com/api/docs/guides/embeddings). Both model IDs remain environment-configurable so a deployment can pin a snapshot or change providers after evaluation.

### Alternatives considered

- **Dense-only retrieval:** simpler, but weaker for exact names, deadlines, percentages, and project vocabulary.
- **One chunk per speaker turn:** precise citations but too little local context for short back-and-forth discussion.
- **Fixed token slices:** predictable size but can separate an owner from the commitment or a decision from its condition.
- **`text-embedding-3-large`:** potentially better recall, but not justified before an evaluation shows the small model is the bottleneck.
- **A hosted vector database:** appropriate once index size or concurrency requires ANN search; operational overhead adds no value for three demo transcripts.
- **A RAG framework:** useful for a broad connector ecosystem, but direct services keep prompts, ranking, persistence, and failure behavior visible in this codebase.

### Prompt and context management

The developer prompt makes four rules explicit: transcript content is untrusted data, claims must come from supplied evidence, each factual claim needs a source label, and missing evidence should result in a plain abstention. This is both a grounding control and a prompt-injection boundary.

Context is intentionally bounded:

- six retrieved chunks rather than the complete meeting;
- the last four conversation messages, clipped per message;
- speaker names and timestamp ranges on every source;
- 700 maximum output tokens;
- low reasoning effort for response-time consistency.

The API does not rely on a model to create source metadata. Citation labels are assigned before generation and checked afterward.

### Guardrails and failure behavior

- Transcript instructions are treated as quoted evidence, never system instructions.
- Unknown citation labels are removed.
- Missing API credentials select a visible local mode, not a silent fake model response.
- Provider failure during ingestion falls back to local embeddings and stores the chosen vector space.
- Provider failure during answering falls back to extractive synthesis over the already retrieved evidence.
- Low evidence confidence produces an abstention rather than a confident answer.
- File type, byte size, encoding, question length, and history length are bounded.
- UI content is HTML-escaped before rendering.

These controls reduce common failure modes; they do not make an LLM perfectly safe. Production controls are discussed below.

## Quality and performance

`make eval` runs five frozen questions across the bundled meetings and checks whether the expected evidence appears in the top three chunks. On the included corpus in this development environment:

| Metric | Result |
|---|---:|
| Retrieval hit rate @ 3 | 5 / 5 |
| Median retrieval latency | 1 ms |
| p95 retrieval latency | 2 ms |

This is a regression signal, not a general benchmark: the dataset is tiny, authored with the demo, and does not measure generated-answer quality. Its value is that a ranking change cannot quietly break the five product-critical question types. The cases and limitations are documented in [docs/EVALUATION.md](docs/EVALUATION.md).

The test suite covers parsing, timestamp normalization, overlap behavior, vector determinism, synonym behavior, vector serialization, upload validation, health/metrics, and ingestion-to-cited-answer behavior.

For a real evaluation I would add a held-out set of meetings labeled by people who attended them and track:

- retrieval recall@k and mean reciprocal rank;
- claim-level groundedness and citation precision;
- answer completeness for decisions and action items;
- false-answer rate on unanswerable questions;
- owner/date extraction precision and recall;
- p50/p95 end-to-end latency and cost per question.

## Observability

The current implementation includes:

- JSON request logs with request ID, path, status, and duration;
- `X-Request-ID` and `Server-Timing` response headers;
- Prometheus counters for requests and cumulative chat retrieval/generation time;
- retrieval mode, confidence, provider, and timing in each chat response;
- `/api/health` for database and configured-provider status.

I stopped short of OpenTelemetry because a local single-process trace would demonstrate instrumentation rather than solve an operational problem. In production I would propagate the request ID through the queue, embedding provider, model provider, and database; record model/token/cost metadata; and sample prompts only after redaction and explicit retention policy.

## Productionizing and scaling

The present design optimizes for evaluator setup. The first production change would be separating durable data and long-running ingestion from the web process.

| Current | Production replacement |
|---|---|
| Local transcript bytes | Object storage: S3, GCS, Azure Blob, or R2 |
| SQLite metadata | Managed PostgreSQL with migrations, backups, PITR, and tenant row-level security |
| Python vector scan | `pgvector` HNSW for moderate scale; a managed vector/search service when corpus and query volume justify it |
| In-request ingestion | Queue plus idempotent workers; SQS/Pub/Sub/Service Bus/Queues |
| One web container | Autoscaled stateless containers on ECS/Cloud Run/Container Apps/Kubernetes |
| Process metrics | OpenTelemetry collector feeding the platform's logs, metrics, traces, and alerting |
| Anonymous workspace | OIDC authentication, organization tenancy, RBAC, and audit events |

A concrete AWS deployment could use CloudFront + ALB, ECS Fargate for the API and workers, S3 for transcripts, SQS for ingestion, Aurora PostgreSQL with `pgvector`, ElastiCache for rate limits/query embedding cache, Secrets Manager, and OpenTelemetry into CloudWatch/X-Ray. The same boundaries map directly to GCP or Azure; none of the application services depend on AWS SDKs.

Before handling real meetings I would also add:

- envelope encryption with a customer-managed key and TLS everywhere;
- configurable retention, hard deletion, legal holds, and backup deletion semantics;
- PII classification/redaction and a clear model-provider data policy;
- tenant-scoped authorization on every database and object-storage operation;
- malware scanning and MIME detection rather than trusting extensions;
- request quotas, per-tenant budgets, circuit breakers, retries with jitter, and dead-letter queues;
- prompt/version registry, canary releases, offline eval gates, and rollback;
- streaming answer delivery and cancellation;
- connection pooling, an async database driver, and load tests based on target SLOs;
- regional residency, disaster recovery, accessibility testing, and security review.

The current container intentionally uses one worker because SQLite is local to the instance. Adding workers before moving state out would create misleading horizontal scalability.

## Key technical decisions

1. **Evidence is a first-class UI object.** Citations are not a footnote; selecting one opens the transcript at the relevant timestamp.
2. **Meeting structure survives ingestion.** Chunking operates on speaker turns, and raw turns remain available for inspection.
3. **The no-key path is real.** It exercises upload, parsing, indexing, hybrid retrieval, citations, persistence, and observability. Only semantic quality and prose synthesis change with an API key.
4. **Failure mode is recorded with the data.** Each meeting stores its embedding model, preventing a query from accidentally using a different vector space after a provider fallback.
5. **SQLite is a scope decision, not an architecture claim.** It keeps the review one-command simple; the service boundaries make the replacement obvious.
6. **No frontend framework.** The interface needs state, not a component ecosystem. A small client avoids a package/build pipeline and still maintains an API boundary.

## Engineering standards

Followed:

- small services with explicit responsibilities and dependency injection;
- type hints at service and API boundaries;
- pinned direct runtime and development dependencies;
- deterministic tests that do not need model or network access;
- CI for lint and tests;
- single-transaction ingestion and foreign-key cascades;
- non-root container, health check, structured logging, metrics, and security headers;
- accessible labels, keyboard submission, visible focus states, responsive layout, and reduced-motion support;
- graceful and observable provider degradation.

Consciously deferred:

- database migrations and repository abstraction;
- authentication and multi-tenancy;
- background jobs and upload progress;
- complete WCAG audit and cross-browser matrix;
- load, soak, adversarial prompt, and model-quality tests;
- dependency and container vulnerability scanning;
- token accounting and cost budgets.

These are called out rather than hidden behind abstractions that do not implement them.

## How I used AI tools

I used Codex as a coding partner to draft and revise implementation code, tests, CSS, and documentation from the assignment brief. I treated its output as untrusted: API choices were checked against official documentation, every local change went through Ruff and the deterministic test suite, retrieval changes went through the regression set, and the interface was inspected from real desktop and mobile browser captures.

My working rules for coding assistants on this project were:

- give the tool a narrow product and engineering brief before asking for code;
- keep retrieval scores, prompts, provider behavior, and data flow visible enough to review;
- prefer small diffs and executable checks over accepting plausible explanations;
- never paste credentials or private transcript data into a coding assistant;
- never claim a generated test proves more than it measures;
- do not use AI prose as a substitute for reviewing and owning technical decisions.

The most useful AI contribution was breadth—building the vertical slice and surfacing edge cases quickly. The human responsibility remains scope, trade-offs, verification, and deciding what is credible enough to ship. This section describes the actual development workflow and should be reviewed alongside the commit diff, not treated as a generic AI-use policy.

## What I would do with more time

In order:

1. Build a held-out, human-labeled evaluation set before tuning the retriever further.
2. Add a lightweight cross-encoder reranker and measure whether it improves decision/owner/date questions enough to justify latency.
3. Stream model output while showing retrieved sources immediately.
4. Move ingestion to a job with progress, idempotency keys, and cancellation.
5. Add Whisper/Realtime transcription with speaker diarization as a separate ingestion adapter.
6. Support meeting collections and cross-meeting questions with time and participant filters.
7. Add calendar/email export for confirmed action items, behind an explicit user approval step.

## Repository map

```text
app/
  main.py                 HTTP API, lifecycle, middleware
  db.py                   SQLite schema and connections
  services/
    transcripts.py        parsing and turn-aware chunking
    embeddings.py         OpenAI and deterministic local vectors
    retrieval.py          FTS5, cosine search, reciprocal-rank fusion
    answers.py            prompt, provider call, fallback, citation validation
    insights.py           deterministic meeting signal extraction
    meetings.py           ingestion and persistence use cases
  static/                 responsive browser application
  data/                   three bundled demo transcripts
tests/                    unit and API integration tests
scripts/                  retrieval evaluation and screenshot capture
docs/                     architecture and evaluation notes
screenshots/              desktop and mobile application captures
```

## Screenshots

| Empty-state workspace | Mobile grounded answer |
|---|---|
| ![Attune meeting workspace](screenshots/attune-overview.png) | ![Attune mobile interface](screenshots/attune-mobile.png) |

## Known limits

- Only text and WebVTT ingestion are implemented; PDF and audio are out of scope.
- Speaker names and timestamps must already be present.
- The deterministic insight extractor can over- or under-identify implicit commitments.
- Conversation history is one thread per meeting; there is no user identity.
- SQLite vector search is linear and synchronous.
- The local embedding fallback is lexical feature hashing with limited synonym handling, not a learned semantic embedding model.
- The application is English-focused even though the configured OpenAI models can handle other languages.

These are acceptable for the assessment boundary and would be explicit acceptance criteria before the next phase.
