# ADR-004: BM25 rather than embeddings

**Status:** accepted for v1

## Context
Diagnosis needs the right runbook and similar past incidents. Embeddings handle paraphrase better, but need a model
download or an API, and give results that vary between versions.

## Decision
BM25 over title, symptoms and body, with light stemming and a stopword list. BM25Plus rather than Okapi: with ten
documents, Okapi gives common terms a negative weight.

## Consequences
- No download, no network, deterministic, and good enough for ten runbooks and 300 incidents.
- Retrieval depends on shared words, so runbooks list symptoms the way employees say them.
- Retrieval informs the diagnosis but never decides anything, so a poor match can't cause an unsafe action.
- Embeddings can replace `BM25Index` behind the same `search` method.
