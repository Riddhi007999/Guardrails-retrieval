# Guardrails Retrieval System - Production Architecture Plan


> Goal: Build a production-grade legal guardrails retrieval system that
> maximizes precision (target 95--98% on a curated benchmark) while
> remaining deterministic, explainable, and auditable. This document
> incorporates improvements for canonical metadata normalization,
> precomputed actionability, metadata-first retrieval, hybrid search,
> and evaluation.

> Reality check for this repository: the current schema supports the
> architecture, but the retrieval engine is not implemented yet, the
> taxonomy is not fully canonical, embeddings are currently stored as
> `DOUBLE PRECISION[]`, and benchmark-driven scoring weights do not yet
> exist. This plan is therefore an implementation target, not a
> description of the current production state.

------------------------------------------------------------------------

# 1. Design Principles

This system is **not** a legal search engine.

It is a **Guardrail Retrieval Engine**.

Its objective is to retrieve only legally enforceable communication
constraints governing marketing, advertising, promotional content,
public statements, disclosures, and claims.

Success is measured by precision, not recall. It is preferable to return
fewer highly relevant guardrails than many loosely related legal
sections.

------------------------------------------------------------------------

# 2. High-Level Architecture

``` text
Business Context
      │
      ▼
A. Context Understanding
      │
      ▼
B. Canonical Normalization
      │
      ▼
C. Metadata Profile Generation
      │
      ▼
D. Corpus Gate (Document Filtering)
      │
      ▼
E. Hybrid Retrieval
   ├── Full Text (BM25/FTS)
   ├── Dense Retrieval
   └── Reciprocal Rank Fusion
      │
      ▼
F. Candidate Expansion
      │
      ▼
G. Actionability Engine
      │
      ▼
H. Section-aware Scoring
      │
      ▼
I. Cross Encoder Re-ranking
      │
      ▼
J. Deduplication
      │
      ▼
K. Guardrail Formatter
```

# 3. Database Utilization

Every table participates in retrieval.

## guardrails_doc

Purpose: - Registry of trusted documents.

Use: - status='processed' - latest metadata version - authority -
document version - remove failed/deprecated documents

Never search documents marked pending or failed.

## guardrails_doc_metadata

This is the primary routing table.

Every metadata field has a retrieval purpose.

industry_tags - Primary routing.

sub_industry_tags - Fine-grained routing.

occupation_tags - Professional regulations.

audience_tags - Audience-specific communication.

domain_tags - Communication domains.

risk_tags - Claim risks.

service_tags - Service applicability.

content_applicability - Website, social, email, etc.

country_tags - Jurisdiction.

languages - Language routing.

primary_intent - Claims review, advertising review, disclosures, etc.

negative_tokens - Hard exclusion.

semantic_anchor_tokens - Retrieval boosting.

retrieval_gate - Custom routing logic.

Current repo constraint:

- source metadata is richer than the canonical DB fields
- several tags still have separator/alias collisions
- some source rows were backfilled for missing intent and language
- audience metadata is too coarse to fully support vulnerable-audience
  routing without query-time enrichment

## guardrails_doc_sections

Used for: - hierarchy - section title - parent-child context -
neighboring clauses - parser confidence

## guardrails_doc_chunks

Primary retrieval unit.

Search fields: - retrieval_text - chunk_text - context_text -
section_title

Add generated tsvector and GIN index.

## guardrails_doc_chunk_embeddings

Secondary retrieval only.

Recommendation: Upgrade DOUBLE PRECISION\[\] to pgvector with HNSW or
IVFFlat indexes for production.

Current repo constraint:

- embeddings are currently persisted as arrays, not pgvector
- this means approximate nearest neighbor indexes are not yet available
- dense retrieval should be treated as secondary until storage and
  query infrastructure are upgraded

# 4. Canonical Normalization Layer

This stage executes before metadata gating.

Purpose: Prevent metadata collisions.

Normalize: - lowercase - trim - replace spaces/hyphens with
underscores - remove duplicate separators - alias dictionary

Examples:

banking financial services banking-financial-services
banking_financial_services

↓

banking_financial_services

social media social-media

↓

social_media

Maintain a central alias registry.

Without this stage, hard metadata filtering reduces recall.

Implementation note:

- this registry must be built from the actual corpus vocabulary already
  present in `Document-details.json` and the synced database rows
- normalization must collapse spaces, hyphens, underscores, and known
  aliases into one canonical value
- metadata gating must run only on canonicalized values

# 5. Context Understanding

Extract: - industry - services - audience - jurisdiction - intent -
channels - claims

Use deterministic extraction followed by LLM normalization.

Output: Canonical retrieval profile.

Failure handling:

- if LLM normalization confidence is low, fall back to broader metadata
  gating rather than hard filtering on a possibly wrong label
- every normalized field should carry provenance and confidence

# 6. Claim Intelligence

Classify claims into reusable categories.

Examples: - performance - guarantee - superiority - safety -
environmental - scientific - pricing - testimonial - comparison

Generate risk tags.

Reason: Different claims trigger different regulatory obligations.

# 7. Audience Intelligence

Normalize audience.

If metadata lacks audience richness: derive query-time audience risk.

Example: consumer → general child → vulnerable elderly → vulnerable
professional → professional

This supplements stored metadata.

Current repo constraint:

- stored audience tags are sparse and mostly operational
- vulnerable classes such as minors, elderly people, and retail
  investors cannot be reliably inferred from metadata alone
- audience-sensitive restrictions therefore need a hybrid approach:
  metadata where available, query-time inference otherwise

# 8. Metadata Profile Generation

Build retrieval profile containing:

industry_tags sub_industry_tags risk_tags audience_tags service_tags
domain_tags country_tags content_applicability primary_intent

Also generate:

positive tokens negative tokens claim tokens communication tokens

# 9. Corpus Gate

Do NOT search the whole corpus.

Filter using:

processed documents

marketing relevance

primary intent

industry

domain

country

retrieval_gate

negative tokens

Introduce hard exclusions:

administrative_only

licensing_only

procedural_only

definitions_only

If a document has no communication-related section, exclude it before
retrieval.

Repo-aligned gating order:

1. `status='processed'`
2. country match
3. canonical industry/domain match
4. marketing relevance and primary intent
5. hard negative token exclusion
6. retrieval_gate evaluation
7. communication-related section availability

Important:

- do not rely on `industry` or `primary_intent` alone
- many documents are operational or mixed-purpose, so exclusion should
  also consider domain tags, marketing relevance, and section-level
  communication evidence

# 10. Retrieval Infrastructure

Sparse Retrieval

Implement PostgreSQL Full Text Search.

Create tsvector over:

section_title

retrieval_text

chunk_text

context_text

Use GIN indexes.

Required schema work before implementation:

- add generated `tsvector` column on chunk search text
- add GIN index for full-text retrieval
- add supporting indexes on metadata arrays used by the corpus gate
- define a SQL retrieval path for sparse ranking before adding dense
  ranking

Dense Retrieval

Initially:

Embedding search over filtered corpus.

Future:

pgvector + cosine similarity.

Never perform dense retrieval over entire corpus.

Repo-aligned rollout:

- phase 1: sparse retrieval is primary
- phase 2: dense retrieval over filtered candidates only
- phase 3: migrate embeddings to pgvector and add ANN indexes if
  latency and corpus size justify it

Hybrid Retrieval

Run sparse and dense retrieval independently.

Fuse using Reciprocal Rank Fusion.

Reason: Sparse handles exact legal terminology. Dense handles semantic
similarity.

# 11. Candidate Expansion

Join retrieved chunks with:

document

metadata

section

Bring:

authority

section path

section title

neighbor chunks

parser confidence

This improves explainability.

# 12. Precomputed Chunk Features

Compute during ingestion.

Store:

has_marketing_terms

has_prohibition_terms

has_disclosure_terms

has_substantiation_terms

has_claim_terms

section_is_definition

section_is_admin

section_is_penalty

communication_relevance_score

Benefits:

Deterministic filtering

Fast retrieval

Reduced runtime heuristics

Higher precision

Important implementation note:

- these features do not exist in the current schema and must be added
  explicitly
- they should be computed during ingestion or backfilled in a migration,
  not inferred ad hoc during every query

# 13. Actionability Engine

Purpose:

Remove legally relevant but operationally useless text.

Keep only chunks satisfying communication behavior.

Positive evidence:

must

shall

shall not

prohibited

advertisement

promotion

representation

claim

disclose

substantiation

Reject:

definitions

fees

licensing

authority powers

inspection

administration

forms

Actionability score combines: - precomputed flags - lexical evidence -
section context

Do not depend on lexical triggers alone.

Also account for:

- conditional prohibitions
- mandatory qualifiers and exceptions
- section title and parent-section context
- communication-relevant penalties or disclosures tied to claims

# 14. Section-aware Scoring

Legal meaning depends on hierarchy.

Boost:

Advertising

Claims

Promotion

Communication

Disclosure

Misleading

Substantiation

Reduce:

Schedules

Definitions

Forms

Administration

Hierarchy weighting:

Parent section

Sibling context

Neighbor chunks

# 15. Cross Encoder

Run only on top candidates.

Purpose:

Understand contextual legal relevance.

Do not use as first-stage retrieval.

Limit to Top-50 or Top-100 candidates.

Operational guidance:

- keep this optional in the first implementation
- introduce it only after sparse retrieval, gating, and actionability
  filtering are measured on a benchmark
- otherwise the system risks high latency without evidence of quality
  gain

# 16. Final Scoring

Weighted example:

Metadata Match = 30%

Sparse Score = 20%

Dense Score = 15%

Cross Encoder = 15%

Actionability = 10%

Section Score = 5%

Authority = 3%

Parser Confidence = 2%

Tune weights using benchmark dataset.

These weights are placeholders only.

They must not be treated as production defaults until benchmark tuning
exists.

# 17. Output Construction

Return only structured guardrails.

Each guardrail contains:

Summary

Type

Must Avoid

Must Disclose

Allowed With Conditions

Applicable Claims

Applicable Audience

Channels

Jurisdiction

Authority

Document

Section

Chunk

Confidence

Explainability

# 18. Evaluation Strategy

Build a gold-standard benchmark.

Each query should map to reviewed legal sections.

Measure:

Precision@5

Precision@10

Recall@20

MRR

nDCG

False Positive Rate

False Negative Rate

Legal Expert Agreement

Never tune weights without benchmark data.

Minimum benchmark requirement before calling the system high precision:

- representative queries across at least the major active industries in
  the current corpus
- positive and negative examples
- section-level relevance labels
- explicit guardrail-type labels such as disclosure, prohibition,
  substantiation, and conditional allowance

# 19. Production Recommendations

Implement: - Canonical metadata normalization - GIN FTS indexes -
pgvector migration - Ingestion-time chunk feature generation -
Metadata-first retrieval - Hybrid search - Cross-encoder reranking -
Continuous benchmark evaluation - Retrieval audit logs - Confidence
thresholds - Explainable outputs

Recommended implementation phases for this repo:

Phase 1:

- canonical metadata cleanup
- corpus gate
- sparse chunk retrieval
- precomputed actionability flags
- section-aware ranking

Phase 2:

- dense retrieval over gated candidates
- reciprocal rank fusion
- benchmark tuning

Phase 3:

- pgvector migration
- ANN indexes
- optional cross-encoder reranking

# 20. Summary

The retrieval engine should operate under the philosophy:

1.  Normalize everything.
2.  Reduce the search space using metadata.
3.  Retrieve using hybrid search.
4.  Filter using deterministic actionability.
5.  Score with legal structure.
6.  Re-rank with contextual understanding.
7.  Return only actionable, traceable communication guardrails.
