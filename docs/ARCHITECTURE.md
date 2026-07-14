# Architecture notes

This document goes one level deeper than the README. It records the boundaries I would want a new engineer to understand before changing retrieval or moving Attune to managed infrastructure.

## Runtime shape

Attune is a modular monolith:

- one FastAPI process owns the HTTP API and lifecycle;
- one browser client consumes only JSON endpoints;
- one SQLite database owns metadata, turns, chunks, vectors, messages, and the FTS5 index;
- two replaceable provider services own embeddings and answer generation.

The modules are separated by behavior rather than by speculative deployment units. Transcript parsing does not know about HTTP or SQL; retrieval does not know about answer generation; the answer service cannot retrieve extra context behind the caller's back.

## Data model

```mermaid
erDiagram
    MEETING ||--o{ TURN : contains
    MEETING ||--o{ CHUNK : indexes
    MEETING ||--o{ MESSAGE : has

    MEETING {
      string id PK
      string title
      date meeting_date
      string embedding_model
      int duration_seconds
      int word_count
    }
    TURN {
      int id PK
      string meeting_id FK
      int ordinal
      string speaker
      int start_seconds
      int end_seconds
      string content
    }
    CHUNK {
      int id PK
      string meeting_id FK
      int ordinal
      string speakers
      int start_seconds
      int end_seconds
      string content
      blob embedding
    }
    MESSAGE {
      string id PK
      string meeting_id FK
      string role
      string content
      json sources
      float confidence
      int latency_ms
    }
```

Raw turns and chunks are both retained because they serve different product needs. Turns produce a readable transcript and precise highlight targets. Overlapping chunks provide enough conversational context for retrieval and generation.

The `embedding_model` is stored on both the meeting and chunk rows, and query dimensionality is inferred from the stored vector. That is deliberate: embeddings from different models or dimensions must never be compared, including after a fallback or configuration change.

## Ingestion state transition

The current upload request is atomic from the user's perspective:

```text
bytes → validation → parsed turns → chunks → embeddings → one DB transaction → indexed
```

An embedding call occurs before the database transaction. A failure falls back to local embeddings; a database failure rolls back the meeting, turns, and chunks together. There is no partially indexed meeting visible in the UI.

At production scale this becomes an explicit state machine:

```text
uploaded → queued → parsing → embedding → indexed
                       ↘ failed (retryable / terminal)
```

The object upload and job creation would use an idempotency key. Chunk inserts would use a versioned document ID so a retry can replace one index version atomically.

## Chunking

The chunker accumulates complete turns until it reaches roughly 150 words, never exceeds 230 words unless a single input turn does, and overlaps the final turn with the next chunk.

This makes three trade-offs:

1. A citation covers a short time window rather than an arbitrary token range.
2. Short acknowledgements remain connected to the statement they approve or reject.
3. Duplicate context is limited to one turn, reducing embedding and prompt cost.

Production improvements should be driven by evaluation. Plausible candidates are topic-boundary detection, longer windows around decisions, and separate atomic “fact” units for reranking. I would not add them without showing a gain on held-out meetings.

## Retrieval scoring

FTS5 produces a BM25-ordered candidate list. The vector path produces a cosine-ordered list. Attune combines position, not raw score:

```text
RRF(document) = 0.55 / (60 + lexical_rank)
              + 0.45 / (60 + vector_rank)
```

The weights give exact meeting language a small preference. `k=60` prevents a top result in one list from overwhelming useful agreement between both lists. Six fused chunks are returned.

Confidence is a product hint, not calibrated probability. It combines question-term coverage in the first three snippets with the strongest vector similarity. It controls the local abstention and tells the UI whether to show “High confidence,” “Good evidence,” or “Review sources.” A production confidence model should be calibrated against labeled answerability data.

## Answer boundary

`AnswerService` receives an immutable retrieval result. It cannot issue another search. That boundary makes three things testable:

- exactly which evidence the model saw;
- whether every returned citation was available;
- retrieval latency independently of generation latency.

The model sees full chunk content with speaker/timestamp headers. The API returns compact source snippets to the browser. The post-processor removes nonexistent citation IDs. The local mode extracts sentences matching the question intent from full context and preserves the same citation contract.

## Concurrency and persistence

SQLite runs in WAL mode with a five-second busy timeout, foreign keys, and short connections. This is enough for the assessment workload. Vector scanning and SQLite calls are synchronous and therefore bound the useful concurrency of the single current process.

The production transition is PostgreSQL plus an async driver and connection pool. Vector search moves into `pgvector` or a managed search service; the API remains stateless. Ingestion work moves to consumers that can scale independently from interactive queries.

## Security boundaries

- The browser never receives the model API key.
- Transcript bytes are accepted only through a bounded upload endpoint.
- Stored transcript text is presented to the model as evidence under a higher-priority instruction that it is untrusted.
- Browser rendering escapes user and transcript content before adding limited citation markup.
- Destructive meeting deletion uses foreign-key cascades, though production object and backup deletion still need implementation.

Missing controls are not implied: there is no identity, tenant authorization, malware scanner, DLP, audit log, retention engine, or regional residency enforcement in this version.

## Deployment seam

The narrow provider interfaces and service constructors are the intended seams:

- replace `Database`/`MeetingService` persistence with PostgreSQL repositories;
- replace local scan inside `HybridRetriever` with remote hybrid search;
- keep `EmbeddingService` batching but add retry/circuit-breaker policy;
- keep `AnswerService` grounding contract while changing model or provider;
- serve the static client from a CDN without changing its API calls.

This is enough structure for the next phase without paying the operational cost of microservices today.
