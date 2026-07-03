# Guardrails System Database Schema Analysis

The Guardrails database (named `Guardrails`) is structured to store, filter, and retrieve regulatory document chunks, metadata tags, sections, and vector embeddings. It contains 5 main tables under the `public` schema in PostgreSQL.

---

## Database Architecture Overview

The tables are designed with a parent-child relational model centered around the `guardrails_doc` table. Below is the Entity-Relationship (ER) structure:

```mermaid
erDiagram
    guardrails_doc ||--|| guardrails_doc_metadata : "has metadata"
    guardrails_doc ||--o{ guardrails_doc_sections : "contains sections"
    guardrails_doc ||--o{ guardrails_doc_chunks : "contains chunks"
    guardrails_doc ||--o{ guardrails_doc_chunk_embeddings : "contains embeddings"
    guardrails_doc_chunks ||--|| guardrails_doc_chunk_embeddings : "has vector embedding"
```

---

## 1. Table: `guardrails_doc`
This table acts as the primary registry for all ingested regulatory documents, tracking document source details, verification hashes, and ingestion status.

### Schema Definition
```sql
CREATE TABLE guardrails_doc (
    doc_id UUID PRIMARY KEY,
    source_rel_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    title TEXT NOT NULL,
    authority TEXT,
    doc_hash CHAR(64) NOT NULL,
    source_path_hash CHAR(64),
    metadata_hash CHAR(64) NOT NULL,
    metadata_version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### Column Descriptions

| Column | Data Type | Nullable | Constraints / Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `doc_id` | `UUID` | No | `PRIMARY KEY` | The unique identifier generated for the document. |
| `source_rel_path` | `TEXT` | No | | Relative path of the document file in the source repository. |
| `file_name` | `TEXT` | No | | The physical name of the file (e.g., `ccpa_rules.pdf`). |
| `title` | `TEXT` | No | | The descriptive title of the document. |
| `authority` | `TEXT` | Yes | | The regulatory body or authority issuing the document (e.g., `RBI`, `CCPA`). |
| `doc_hash` | `CHAR(64)` | No | | A SHA-256 hash of the document contents used to detect content changes. |
| `source_path_hash` | `CHAR(64)` | Yes | | A hash representing the unique path to identify path changes. |
| `metadata_hash` | `CHAR(64)` | No | | A SHA-256 hash of the metadata associated with the document. |
| `metadata_version` | `INTEGER` | No | | Version number tracking changes in the metadata mapping schema. |
| `status` | `TEXT` | No | Default: `'pending'` | Ingestion processing status (e.g., `pending`, `processed`, `failed`). |
| `created_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp indicating when the document record was created. |
| `updated_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp indicating when the document record was last updated. |

---

## 2. Table: `guardrails_doc_metadata`
Stores domain-specific classification tags, applicability metrics, country coverage, and retrieval control structures for each document. It has a $1:1$ relationship with `guardrails_doc`.

### Schema Definition
```sql
CREATE TABLE guardrails_doc_metadata (
    doc_id UUID PRIMARY KEY REFERENCES guardrails_doc(doc_id),
    raw_metadata JSONB NOT NULL,
    metadata_hash CHAR(64) NOT NULL,
    metadata_version INTEGER NOT NULL,
    industry_tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    sub_industry_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    occupation_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    audience_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    domain_tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    risk_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    service_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    content_applicability TEXT[] DEFAULT ARRAY[]::TEXT[],
    country_tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    languages TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    primary_intent TEXT[] DEFAULT ARRAY[]::TEXT[],
    negative_tokens TEXT[] DEFAULT ARRAY[]::TEXT[],
    semantic_anchor_tokens TEXT[] DEFAULT ARRAY[]::TEXT[],
    retrieval_gate JSONB,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### Column Descriptions

| Column | Data Type | Nullable | Constraints / Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `doc_id` | `UUID` | No | `PRIMARY KEY`, `FOREIGN KEY` | Refers to `guardrails_doc(doc_id)`. |
| `raw_metadata` | `JSONB` | No | | The complete, unparsed JSON payload mapping all registry parameters. |
| `metadata_hash` | `CHAR(64)` | No | | Hash of the metadata configuration. |
| `metadata_version` | `INTEGER` | No | | Schema configuration model version. |
| `industry_tags` | `TEXT[]` | No | Default: `ARRAY[]::TEXT[]` | Targeted industries (e.g., `healthcare`, `finance`). |
| `sub_industry_tags` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Specialized sub-industries (e.g., `dentistry`, `banking`). |
| `occupation_tags` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Business job roles (e.g., `advisor`, `agent`). |
| `audience_tags` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Targeted consumer group (e.g., `retail investors`). |
| `domain_tags` | `TEXT[]` | No | Default: `ARRAY[]::TEXT[]` | Broad regulatory domains (e.g., `advertising_compliance`). |
| `risk_tags` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Types of risks addressed (e.g., `misleading claims`). |
| `service_tags` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Specific services impacted (e.g., `investment advisory`). |
| `content_applicability` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Media where this applies (e.g., `television`, `social media`). |
| `country_tags` | `TEXT[]` | No | Default: `ARRAY[]::TEXT[]` | Geopolitical jurisdictions (e.g., `India`, `USA`). |
| `languages` | `TEXT[]` | No | Default: `ARRAY[]::TEXT[]` | List of supported translation languages. |
| `primary_intent` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Primary user intent triggers (e.g., `claims_review`). |
| `negative_tokens` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Token triggers that exclude this document from search. |
| `semantic_anchor_tokens` | `TEXT[]` | Yes | Default: `ARRAY[]::TEXT[]` | Semantic anchors that boost document relevance. |
| `retrieval_gate` | `JSONB` | Yes | | Specific conditional rules for matching during retrieval. |
| `processed_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp when metadata was processed and synchronized. |

---

## 3. Table: `guardrails_doc_sections`
Captures the structural layout and section hierarchy of the documents, preserving section levels and paths.

### Schema Definition
```sql
CREATE TABLE guardrails_doc_sections (
    section_pk UUID PRIMARY KEY,
    doc_id UUID NOT NULL REFERENCES guardrails_doc(doc_id),
    section_id TEXT NOT NULL,
    parent_section_id TEXT,
    section_label TEXT NOT NULL,
    section_title TEXT NOT NULL,
    section_level INTEGER NOT NULL,
    normalized_hierarchy_level INTEGER NOT NULL,
    section_path TEXT[] NOT NULL,
    parser_confidence DOUBLE PRECISION,
    body_text TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (doc_id, section_id)
);
```

### Column Descriptions

| Column | Data Type | Nullable | Constraints / Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `section_pk` | `UUID` | No | `PRIMARY KEY` | Primary key representing the section. |
| `doc_id` | `UUID` | No | `FOREIGN KEY` | Refers to `guardrails_doc(doc_id)`. |
| `section_id` | `TEXT` | No | | Local unique ID of the section within the document. |
| `parent_section_id` | `TEXT` | Yes | | ID of the parent section, establishing tree structure. |
| `section_label` | `TEXT` | No | | Numerical or alphabetical label (e.g., `Section 5` or `(a)`). |
| `section_title` | `TEXT` | No | | The title header of the section. |
| `section_level` | `INTEGER` | No | | Indentation level or depth within document hierarchy. |
| `normalized_hierarchy_level` | `INTEGER` | No | | Uniformly normalized level for depth alignment. |
| `section_path` | `TEXT[]` | No | | Absolute hierarchy path (e.g., `["Section 5", "(b)", "(i)"]`). |
| `parser_confidence` | `DOUBLE PRECISION`| Yes | | Confidence score of the parser extraction. |
| `body_text` | `TEXT` | Yes | | The raw text contained inside the section. |
| `created_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp indicating creation. |

---

## 4. Table: `guardrails_doc_chunks`
Stores self-contained chunks extracted from sections. These are targeted directly during lexical and semantic search.

### Schema Definition
```sql
CREATE TABLE guardrails_doc_chunks (
    chunk_id UUID PRIMARY KEY,
    doc_id UUID NOT NULL REFERENCES guardrails_doc(doc_id),
    section_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    section_label TEXT NOT NULL,
    section_title TEXT NOT NULL,
    section_path TEXT[] NOT NULL,
    context_text TEXT,
    chunk_text TEXT NOT NULL,
    retrieval_text TEXT NOT NULL,
    language_code TEXT NOT NULL DEFAULT 'unknown',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (doc_id, chunk_id)
);
```

### Column Descriptions

| Column | Data Type | Nullable | Constraints / Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `chunk_id` | `UUID` | No | `PRIMARY KEY` | Unique ID of the chunk. |
| `doc_id` | `UUID` | No | `FOREIGN KEY` | Refers to `guardrails_doc(doc_id)`. |
| `section_id` | `TEXT` | No | | Local ID of the section this chunk was extracted from. |
| `chunk_index` | `INTEGER` | No | | Order position of the chunk within the section. |
| `section_label` | `TEXT` | No | | Section identifier label. |
| `section_title` | `TEXT` | No | | Title of the parent section. |
| `section_path` | `TEXT[]` | No | | Section path array for contextual assembly. |
| `context_text` | `TEXT` | Yes | | Surrounding text from parent elements to maintain context. |
| `chunk_text` | `TEXT` | No | | The actual granular text snippet containing the rule. |
| `retrieval_text` | `TEXT` | No | | Concatenated text optimised for indexing and keyword matching. |
| `language_code` | `TEXT` | No | Default: `'unknown'` | Code representing the language of the chunk (e.g., `en`, `hi`). |
| `created_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Creation timestamp. |

---

## 5. Table: `guardrails_doc_chunk_embeddings`
Holds the vector representations of the chunks used for semantic similarity search.

### Schema Definition
```sql
CREATE TABLE guardrails_doc_chunk_embeddings (
    chunk_id UUID PRIMARY KEY REFERENCES guardrails_doc_chunks(chunk_id) ON DELETE CASCADE,
    doc_id UUID NOT NULL REFERENCES guardrails_doc(doc_id) ON DELETE CASCADE,
    model_name TEXT NOT NULL,
    language_code TEXT NOT NULL DEFAULT 'unknown',
    embedding_dimension INTEGER NOT NULL,
    embedding_text TEXT NOT NULL,
    embedding_vector DOUBLE PRECISION[] NOT NULL,
    content_hash CHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### Column Descriptions

| Column | Data Type | Nullable | Constraints / Defaults | Description |
| :--- | :--- | :--- | :--- | :--- |
| `chunk_id` | `UUID` | No | `PRIMARY KEY`, `FOREIGN KEY` | Reference to `guardrails_doc_chunks(chunk_id)`. |
| `doc_id` | `UUID` | No | `FOREIGN KEY` | Reference to `guardrails_doc(doc_id)`. |
| `model_name` | `TEXT` | No | | Name/ID of the embedding model used. |
| `language_code` | `TEXT` | No | Default: `'unknown'` | Language associated with the embedding text. |
| `embedding_dimension` | `INTEGER` | No | | The length of the vector array (e.g., `768`, `1536`). |
| `embedding_text` | `TEXT` | No | | The text string that was converted into the vector. |
| `embedding_vector` | `DOUBLE PRECISION[]` | No | | Float array representation of the vector. |
| `content_hash` | `CHAR(64)` | No | | Unique SHA-256 hash tracking content integrity. |
| `created_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp when the embedding was generated. |
| `updated_at` | `TIMESTAMPTZ` | No | Default: `NOW()` | Timestamp when the embedding was last updated. |
