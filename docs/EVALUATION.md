# Evaluation approach

Attune ships with a deliberately small retrieval regression set. It is meant to catch obvious regressions during development, not to establish model quality.

Run it with:

```bash
make eval
```

## Current cases

| Meeting | Question | Required evidence in top 3 |
|---|---|---|
| Atlas launch | What is the rollout plan and launch date? | Thursday and Monday |
| Atlas launch | Who owns the export QA rerun? | Priya and fifty-case suite |
| Atlas launch | What would stop the rollout? | data integrity and two percent |
| Growth review | Why did activation fall? | mobile and selector |
| Research playback | What notification risk did customers raise? | fatigue and email |

The cases cover dates, owners, numeric thresholds, causal explanation, and a customer risk. They exercise both exact and paraphrased language.

## Baseline

On the bundled transcripts in the assessment environment:

- hit rate @ 3: **5/5**;
- median retrieval time: **1 ms**;
- p95 retrieval time: **2 ms**.

The evaluation creates a new temporary database, ingests all relevant transcripts, and uses local deterministic embeddings. It requires no network or API key.

## What this does not prove

- The transcripts and questions are authored together, so the set is not held out.
- Five cases are too few for a stable metric.
- Keyword presence does not prove that the chunk entails an answer.
- Retrieval success does not measure generated prose, completeness, citation placement, or harmful hallucination.
- The latency says nothing about larger indexes, provider latency, or concurrent traffic.

## Production evaluation plan

I would build a versioned dataset of consented, anonymized transcripts with questions written independently by meeting attendees. Each example would include:

- answerability;
- expected claims;
- acceptable source turn IDs;
- decision/action owner/date structure where relevant;
- acceptable abstention behavior.

The CI gate would compare a candidate prompt/retriever against the current baseline on:

1. retrieval recall@3/6 and mean reciprocal rank;
2. claim entailment against cited turns;
3. citation precision and coverage;
4. answer completeness;
5. unanswerable-question false positive rate;
6. p50/p95 latency and model cost.

Model-based graders can help triage, but a stable human-labeled subset remains the release authority. Any grader prompt and model must be versioned separately from the system under test.

## Online quality signals

Useful production signals would be citation opens, answer copy/export, reformulated questions, explicit “not supported by source” feedback, abstention rate, retrieval overlap, and provider/model version. Feedback should never silently become training data; retention and consent need to be explicit.
