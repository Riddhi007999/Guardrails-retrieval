CREATE TABLE IF NOT EXISTS guardrails_doc (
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

CREATE TABLE IF NOT EXISTS guardrails_doc_metadata (
    doc_id UUID PRIMARY KEY REFERENCES guardrails_doc(doc_id),
    raw_metadata JSONB NOT NULL,
    metadata_hash CHAR(64) NOT NULL,
    metadata_version INTEGER NOT NULL,
    industry_tags TEXT[] NOT NULL,
    sub_industry_tags TEXT[],
    occupation_tags TEXT[],
    audience_tags TEXT[],
    domain_tags TEXT[] NOT NULL,
    risk_tags TEXT[],
    service_tags TEXT[],
    content_applicability TEXT[],
    country_tags TEXT[] NOT NULL,
    languages TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    primary_intent TEXT[],
    negative_tokens TEXT[],
    semantic_anchor_tokens TEXT[],
    retrieval_gate JSONB,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS guardrails_doc_sections (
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

CREATE TABLE IF NOT EXISTS guardrails_doc_chunks (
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

CREATE TABLE IF NOT EXISTS guardrails_doc_chunk_embeddings (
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
