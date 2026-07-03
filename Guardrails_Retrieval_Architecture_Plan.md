# Guardrails Retrieval Architecture Plan

# Objective

Design a production-grade retrieval architecture for regulatory
guardrails with a target of **high precision (95--98% on curated
corpora)**. Because legal retrieval cannot rely on semantic similarity
alone, the system prioritizes deterministic filtering, metadata gating,
lexical retrieval, explainable scoring, and section-aware validation.

> **Important:** No retrieval architecture can guarantee 95--98%
> accuracy across all legal corpora without high-quality metadata,
> curated documents, evaluation datasets, and continuous tuning. This
> design is intended to maximize precision and provide traceable,
> auditable retrieval.

------------------------------------------------------------------------

# Architecture

``` text
Business Context
      │
      ▼
1. Context Understanding
      │
      ▼
2. Metadata Normalization
      │
      ▼
3. Metadata Gate
      │
      ▼
4. Dynamic Token Generation
      │
      ▼
5. Hybrid Retrieval
   ├── BM25
   ├── Dense Vector
   └── Reciprocal Rank Fusion
      │
      ▼
6. Candidate Expansion
      │
      ▼
7. Actionability Filter
      │
      ▼
8. Section-aware Scoring
      │
      ▼
9. Cross Encoder Re-ranking
      │
      ▼
10. Deduplication
      │
      ▼
11. Guardrail Structuring
      │
      ▼
Final Response
```

# Database Usage

## guardrails_doc

Purpose - Document registry - Authority - Status - Version control

Use - Filter only processed documents - Remove deprecated versions -
Track authority - Track document version

Mandatory filters - status='processed' - latest metadata version - valid
document hash

------------------------------------------------------------------------

## guardrails_doc_metadata

Primary routing table.

Use every metadata field.

  Metadata                 Usage
  ------------------------ -----------------------------
  industry_tags            industry filtering
  sub_industry_tags        fine-grained routing
  occupation_tags          profession-specific rules
  audience_tags            audience restrictions
  domain_tags              marketing/advertising scope
  risk_tags                claim-risk routing
  service_tags             service applicability
  content_applicability    channel filtering
  country_tags             jurisdiction
  languages                language routing
  primary_intent           retrieval intent
  negative_tokens          exclusion
  semantic_anchor_tokens   retrieval boost
  retrieval_gate           custom routing logic

Never bypass metadata filtering.

------------------------------------------------------------------------

## guardrails_doc_sections

Purpose

-   preserve legal hierarchy
-   identify section context
-   section-aware ranking
-   retrieve neighbouring clauses
-   explainability

Use

-   section title boost
-   section path
-   parent-child hierarchy
-   parser confidence
-   normalized hierarchy level

------------------------------------------------------------------------

## guardrails_doc_chunks

Primary retrieval table.

Search over

-   retrieval_text
-   chunk_text
-   context_text
-   section_title
-   section_label

Chunk becomes the retrieval unit.

------------------------------------------------------------------------

## guardrails_doc_chunk_embeddings

Use ONLY after metadata filtering.

Purpose

-   semantic retrieval
-   synonym matching
-   terminology expansion

Never use embedding search over the full corpus.

------------------------------------------------------------------------

# Stage 1 Context Understanding

Extract

-   Industry
-   Services
-   Audience
-   Communication intent
-   Channels
-   Geography
-   Claims
-   Brand promises

Normalize into canonical taxonomy.

------------------------------------------------------------------------

# Stage 2 Claim Intelligence

Classify claims into categories.

Examples

-   performance
-   superiority
-   guarantee
-   safety
-   pricing
-   environmental
-   scientific
-   testimonial
-   comparison
-   accuracy

Generate claim risk tags.

------------------------------------------------------------------------

# Stage 3 Audience Intelligence

Normalize audience.

Examples

-   consumer
-   professional
-   vulnerable
-   minor
-   investor
-   business customer

Generate audience risk.

------------------------------------------------------------------------

# Stage 4 Metadata Gate

Filter documents before retrieval.

Apply

-   jurisdiction
-   industry
-   audience
-   service
-   domain
-   risk
-   intent


Apply retrieval_gate JSON rules.

Apply negative token exclusion.

Result: Only a small candidate document set proceeds.

------------------------------------------------------------------------

# Stage 5 Token Builder

Generate

Static tokens

Dynamic claim tokens

Audience tokens

Communication tokens

Obligation tokens

Regulatory phrases

Expand synonyms.

------------------------------------------------------------------------

# Stage 6 Hybrid Retrieval

Dense Search

-   embedding similarity

Sparse Search

-   PostgreSQL Full Text / BM25

Fuse

Reciprocal Rank Fusion.

Retrieve top N candidates.

------------------------------------------------------------------------

# Stage 7 Candidate Expansion

Join

Chunks Sections Document

Bring

Authority

Section title

Hierarchy

Neighbour chunks

------------------------------------------------------------------------

# Stage 8 Actionability Filter (Critical)

Keep only rules that regulate communication.

Positive indicators

-   shall
-   shall not
-   must
-   prohibited
-   disclose
-   disclaimer
-   evidence
-   substantiation
-   advertisement
-   claim
-   representation
-   promotion

Reject

Definitions

Licensing

Administration

Fees

Appeals

Organizational governance

Unless communication restrictions exist.

------------------------------------------------------------------------

# Stage 9 Section-aware Scoring

Boost

Advertising

Marketing

Claims

Communication

Misleading

Disclosure

Substantiation

Penalty only when tied to communication.

Reduce

Definitions

Schedules

Administration

Forms

------------------------------------------------------------------------

# Stage 10 Cross Encoder

Input

(Query, Chunk)

Use only Top 100 candidates.

Purpose

Contextual legal relevance.

Do not use as primary retrieval.

------------------------------------------------------------------------

# Stage 11 Final Scoring

Weighted score

Metadata Match 30%

BM25 20%

Dense Similarity 15%

Cross Encoder 15%

Actionability 10%

Section Score 5%

Authority Confidence 3%

Parser Confidence 2%

Tune using offline evaluation.

------------------------------------------------------------------------

# Stage 12 Deduplication

Deduplicate by

Document

Section

Rule meaning

Merge neighbour chunks.

------------------------------------------------------------------------

# Stage 13 Output Formatter

Return structured guardrails

-   Rule Summary
-   Must Avoid
-   Must Disclose
-   Allowed With Conditions
-   Applicable Audience
-   Applicable Claims
-   Channels
-   Jurisdiction
-   Source Document
-   Authority
-   Section
-   Chunk
-   Confidence

------------------------------------------------------------------------

# Indexing Recommendations

GIN index

tsvector on retrieval_text

IVFFlat/HNSW for embeddings

Indexes

country_tags

industry_tags

risk_tags

audience_tags

service_tags

content_applicability

primary_intent

domain_tags

negative_tokens

semantic_anchor_tokens

status

------------------------------------------------------------------------

# Performance Pipeline

Metadata Gate ≈ 100k docs → 2k docs

Hybrid Retrieval 2k docs → 300 chunks

Actionability Filter 300 → 80

Cross Encoder 80 → 20

Dedup 20 → 10

Final Guardrails 5--10 rules

------------------------------------------------------------------------

# Evaluation

Measure

Precision@5

Precision@10

Recall@20

MRR

nDCG

False Positive Rate

False Negative Rate

Legal Reviewer Agreement

Target

High Precision

Minimal false positives

Explainable retrieval

Auditable ranking

Deterministic filtering before AI.
