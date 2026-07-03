Below is a senior-engineering retrieval plan for your **existing Guardrails database**, optimized to return only precise, actionable marketing/content compliance rules.

Your current schema already supports this well: documents are stored in `guardrails_doc`, metadata/routing tags in `guardrails_doc_metadata`, structural hierarchy in `guardrails_doc_sections`, granular searchable rule chunks in `guardrails_doc_chunks`, and embeddings in `guardrails_doc_chunk_embeddings`. 

---

# Guardrails Retrieval System Plan

## 1. Retrieval Objective

The system should retrieve **only regulatory rules that directly govern brand communication**, especially:

* What the brand **can say**
* What the brand **must disclose**
* What the brand **must avoid**
* Which claims require evidence
* Which audiences trigger stricter standards
* Which content formats or channels are regulated

The retrieval system should **not** return general legal or medical rules unless they directly affect marketing, advertising, public claims, patient communication, consumer content, or promotional messaging.

---

# 2. Core Retrieval Principle

Use a **token-first retrieval architecture**, supported by metadata gates and section-aware ranking.

The primary retrieval mechanism should be:

```text
Business Context → Claim/Audience Interpretation → Token Expansion → Metadata Gate → Lexical Chunk Retrieval → Rule Classification → Section-Aware Ranking → Final Guardrails
```

Embeddings can be used as a fallback or secondary reranker, but not as the primary retrieval driver, because legal guardrails require precision and explainability.

---

# 3. Input Interpretation Layer

## Input

The system receives a business context such as:

```json
{
  "industry": "healthcare",
  "services": ["advanced cancer treatment", "diagnostics"],
  "audience": ["patients", "caregivers"],
  "content_intent": "marketing campaign",
  "claims": [
    "advanced treatment",
    "high success rate",
    "personalized care",
    "improves survival"
  ],
  "jurisdiction": ["India"],
  "channels": ["website", "social media", "brochure"]
}
```

## Normalize the context into retrieval dimensions

Create a normalized internal representation:

```json
{
  "industry_tags": ["healthcare"],
  "service_tags": ["treatment", "diagnostics", "oncology"],
  "audience_tags": ["patients", "caregivers", "vulnerable_audience"],
  "domain_tags": ["advertising_compliance", "healthcare_marketing"],
  "risk_tags": [
    "misleading_claims",
    "cure_guarantee",
    "substantiation_required",
    "patient_targeting",
    "therapeutic_claims"
  ],
  "content_applicability": ["website", "social_media", "brochure"],
  "primary_intent": ["claims_review", "marketing_review"],
  "country_tags": ["India"]
}
```

This normalized object becomes the basis for metadata filtering and token generation.

---

# 4. Claim and Audience Interpretation

The system should separately interpret:

## A. Claims being made

Classify each claim into claim-risk categories.

Examples:

| Claim Type        | Example                    | Risk Tags                                      |
| ----------------- | -------------------------- | ---------------------------------------------- |
| Cure claim        | “Guaranteed cure”          | `cure_guarantee`, `absolute_claim`             |
| Performance claim | “95% success rate”         | `performance_claim`, `substantiation_required` |
| Superiority claim | “Best treatment available” | `superiority_claim`, `comparative_claim`       |
| Accuracy claim    | “100% accurate diagnosis”  | `accuracy_claim`, `misleading_claims`          |
| Safety claim      | “No side effects”          | `safety_claim`, `absolute_claim`               |
| Outcome claim     | “Improves survival”        | `therapeutic_claim`, `clinical_outcome_claim`  |

## B. Audience being targeted

Audience strongly affects rule applicability.

Examples:

| Audience         | Retrieval Impact                                                  |
| ---------------- | ----------------------------------------------------------------- |
| Patients         | Higher sensitivity, healthcare advertising rules                  |
| Children         | Stricter consumer protection and vulnerability rules              |
| Elderly users    | Vulnerable audience protections                                   |
| Retail investors | Financial promotion restrictions                                  |
| Consumers        | Misleading advertising and disclosure rules                       |
| Professionals    | May allow more technical claims, but still require substantiation |

For healthcare, patient-facing communication should trigger stricter retrieval than B2B medical professional content.

---

# 5. Token Taxonomy

Create a controlled token dictionary. This is critical because retrieval is token-first.

## A. Industry Tokens

```text
healthcare, medical, hospital, clinic, diagnostics, treatment, pharma,
financial_services, banking, insurance, education, real_estate
```

## B. Marketing/Content Tokens

```text
advertising, advertisement, marketing, promotion, promotional,
claim, representation, statement, communication, publicity,
website, social media, brochure, consumer communication
```

## C. Claim Risk Tokens

```text
misleading, deceptive, false, unfair, unsubstantiated,
guarantee, guaranteed, cure, assured, best, safest, accurate,
success rate, efficacy, performance, clinically proven,
scientifically proven, evidence, substantiation
```

## D. Audience Tokens

```text
consumer, patient, public, vulnerable, children, elderly,
caregiver, retail investor, borrower, insured person
```

## E. Obligation Tokens

```text
shall not, must not, prohibited, required, disclose,
disclaimer, evidence, substantiation, consent, warning,
limitation, qualification, adequate disclosure
```

---

# 6. Metadata Gate

Before searching chunks, filter documents using `guardrails_doc_metadata`.

Your schema already supports this through fields such as:

* `industry_tags`
* `sub_industry_tags`
* `audience_tags`
* `domain_tags`
* `risk_tags`
* `service_tags`
* `content_applicability`
* `country_tags`
* `primary_intent`
* `negative_tokens`
* `semantic_anchor_tokens`
* `retrieval_gate` 

## Recommended SQL-style gate

```sql
SELECT d.doc_id
FROM guardrails_doc d
JOIN guardrails_doc_metadata m
  ON d.doc_id = m.doc_id
WHERE d.status = 'processed'
  AND m.country_tags && :country_tags
  AND m.industry_tags && :industry_tags
  AND (
    m.domain_tags && ARRAY[
      'advertising_compliance',
      'marketing_compliance',
      'consumer_protection',
      'healthcare_marketing'
    ]
  )
  AND (
    m.risk_tags && :risk_tags
    OR m.audience_tags && :audience_tags
    OR m.service_tags && :service_tags
    OR m.primary_intent && ARRAY['claims_review', 'marketing_review']
  )
  AND NOT (
    m.negative_tokens && :input_tokens
  );
```

## Purpose

This prevents broad irrelevant documents from entering the candidate pool.

For example:

```text
Input: healthcare brand promotes advanced treatment to patients

Good candidates:
- Healthcare advertising rules
- Misleading medical claim rules
- Patient communication rules
- Evidence-backed treatment claim rules

Bad candidates:
- Hospital licensing rules
- Medical negligence law
- Clinical establishment registration rules
- General health data retention rules
```

---

# 7. Token-Based Chunk Retrieval

After document gating, search inside `guardrails_doc_chunks`.

The `guardrails_doc_chunks` table is the main retrieval target because it stores granular rule text, section labels, section titles, section paths, and optimized `retrieval_text`. 

## Recommended search fields

Use:

* `retrieval_text` as the primary lexical search field
* `chunk_text` for rule content
* `context_text` for neighboring context
* `section_title` and `section_path` for section-aware ranking

## PostgreSQL full-text search

Add a generated `tsvector` index if not already present:

```sql
ALTER TABLE guardrails_doc_chunks
ADD COLUMN retrieval_tsv tsvector
GENERATED ALWAYS AS (
  to_tsvector(
    'english',
    coalesce(section_title, '') || ' ' ||
    coalesce(context_text, '') || ' ' ||
    coalesce(retrieval_text, '') || ' ' ||
    coalesce(chunk_text, '')
  )
) STORED;

CREATE INDEX idx_guardrails_chunks_retrieval_tsv
ON guardrails_doc_chunks
USING GIN (retrieval_tsv);
```

## Token query example

For healthcare treatment marketing:

```text
(
  advertising OR marketing OR promotion OR promotional OR claim OR representation
)
AND
(
  misleading OR deceptive OR false OR unsubstantiated OR guarantee OR cure
)
AND
(
  patient OR consumer OR public
)
AND
(
  treatment OR therapy OR diagnosis OR clinical OR medical
)
```

---

# 8. Rule-Type Filtering

After retrieving chunks, classify whether each chunk is an actionable communication guardrail.

Only keep chunks containing one or more of these rule patterns:

## A. Prohibition patterns

```text
shall not
must not
may not
prohibited
not make
not claim
not represent
not advertise
not imply
```

## B. Disclosure patterns

```text
shall disclose
must disclose
required disclosure
clear and conspicuous
adequate disclosure
prominently disclose
include disclaimer
```

## C. Evidence/substantiation patterns

```text
substantiated
evidence
scientific evidence
clinical evidence
competent and reliable evidence
adequate proof
verifiable
```

## D. Sensitive audience patterns

```text
patient
consumer
child
minor
elderly
vulnerable
retail investor
borrower
insured person
```

## E. Marketing applicability patterns

```text
advertisement
marketing
promotion
public communication
representation
commercial communication
website
social media
brochure
labeling
packaging
```

Reject chunks that are merely:

* Definitions without obligations
* Administrative procedures
* Licensing conditions unrelated to communication
* Penalty provisions unless they explain prohibited content
* General legal principles without marketing/content applicability

---

# 9. Section-Aware Retrieval

The system should preserve legal hierarchy.

Your database has a dedicated `guardrails_doc_sections` table and chunk-level section metadata including `section_id`, `section_label`, `section_title`, and `section_path`. 

## Use section context to avoid partial or misleading retrieval

For each candidate chunk:

1. Retrieve its section metadata.
2. Attach:

   * document title
   * authority
   * section label
   * section title
   * section path
   * chunk text
3. Optionally retrieve neighboring chunks from the same section.
4. Collapse duplicate chunks under the same section.

## Example output format

```json
{
  "rule_id": "doc_id:section_id:chunk_id",
  "authority": "Healthcare Advertising Regulator",
  "document_title": "Healthcare Advertising Guidelines",
  "section": {
    "label": "Section 4.2",
    "title": "Misleading Therapeutic Claims",
    "path": ["Advertising", "Therapeutic Claims", "Misleading Claims"]
  },
  "guardrail_type": "prohibition",
  "applies_to": {
    "industry": ["healthcare"],
    "audience": ["patients"],
    "claims": ["cure", "success rate", "treatment outcome"]
  },
  "rule_text": "Advertisements must not claim or imply guaranteed cure or assured treatment outcomes unless supported by legally acceptable evidence.",
  "actionable_guardrail": {
    "can_say": [
      "Treatment may help eligible patients when clinically appropriate."
    ],
    "must_disclose": [
      "Results vary by patient condition.",
      "Claims must be supported by clinical evidence."
    ],
    "must_avoid": [
      "Guaranteed cure",
      "100% success",
      "No risk",
      "Assured recovery"
    ]
  }
}
```

---

# 10. Ranking Strategy

Use a deterministic scoring model.

## Suggested scoring formula

```text
final_score =
  metadata_score * 0.30
+ token_match_score * 0.30
+ rule_actionability_score * 0.20
+ section_relevance_score * 0.10
+ audience_claim_alignment_score * 0.10
```

## A. Metadata score

Boost if metadata matches:

* country
* industry
* service
* audience
* risk
* content applicability
* intent

## B. Token match score

Boost exact matches for:

* claim tokens
* audience tokens
* obligation tokens
* marketing/content tokens

## C. Rule actionability score

Boost chunks containing:

```text
must
shall
shall not
prohibited
required
disclose
evidence
substantiation
```

## D. Section relevance score

Boost section titles containing:

```text
advertising
marketing
claims
misleading
promotion
consumer communication
patient communication
disclosure
```

Demote section titles containing:

```text
registration
licensing
fees
administration
appeals
penalty
definitions
governance
```

## E. Audience-claim alignment score

Boost when the chunk matches both:

```text
claim risk + target audience
```

Example:

```text
"cure" + "patient"
"guaranteed return" + "retail investor"
"safe for children" + "children"
"zero risk" + "consumer"
```

---

# 11. Negative Filtering

Use `negative_tokens` from `guardrails_doc_metadata` and runtime negative filters.

## Runtime negative filters

For healthcare marketing, exclude chunks dominated by:

```text
license application
hospital registration
professional misconduct
criminal penalty
drug manufacturing
import license
clinical trial approval
data retention
tax
employment
procurement
```

Unless the chunk also contains advertising/content obligation tokens.

## Rejection rule

A chunk should be rejected if:

```text
no marketing/content token
AND no claim-risk token
AND no audience communication token
AND no disclosure/prohibition/evidence token
```

This is important to avoid retrieving broad “medical law” results.

---

# 12. Retrieval Query Flow

## Step 1: Parse business context

```python
context = parse_business_context(user_input)
```

Output:

```json
{
  "industry": "healthcare",
  "claims": ["advanced treatment", "high success rate"],
  "audience": ["patients"],
  "intent": "marketing",
  "jurisdiction": ["India"]
}
```

## Step 2: Generate tags and tokens

```python
retrieval_profile = build_retrieval_profile(context)
```

Output:

```json
{
  "industry_tags": ["healthcare"],
  "audience_tags": ["patients"],
  "risk_tags": ["misleading_claims", "cure_guarantee", "substantiation_required"],
  "tokens": [
    "advertising",
    "marketing",
    "promotion",
    "claim",
    "patient",
    "treatment",
    "cure",
    "guarantee",
    "misleading",
    "evidence",
    "substantiation"
  ]
}
```

## Step 3: Metadata-gated document selection

```sql
SELECT doc_id
FROM guardrails_doc_metadata
WHERE country_tags && :country_tags
  AND industry_tags && :industry_tags
  AND (
    risk_tags && :risk_tags
    OR audience_tags && :audience_tags
    OR service_tags && :service_tags
    OR primary_intent && :primary_intent
  )
  AND NOT negative_tokens && :input_tokens;
```

## Step 4: Chunk retrieval

```sql
SELECT
  c.chunk_id,
  c.doc_id,
  c.section_id,
  c.section_label,
  c.section_title,
  c.section_path,
  c.context_text,
  c.chunk_text,
  c.retrieval_text
FROM guardrails_doc_chunks c
WHERE c.doc_id = ANY(:candidate_doc_ids)
  AND c.retrieval_tsv @@ websearch_to_tsquery('english', :token_query);
```

## Step 5: Actionability filtering

Keep only chunks where text contains communication-governing obligations:

```python
is_actionable = has_any(text, [
    "shall not", "must not", "prohibited", "not claim",
    "not advertise", "misleading", "deceptive",
    "must disclose", "shall disclose", "disclaimer",
    "substantiated", "evidence", "clinical evidence"
])
```

## Step 6: Section-aware ranking

Join with `guardrails_doc_sections`:

```sql
SELECT
  c.*,
  s.section_title,
  s.section_path,
  s.body_text
FROM guardrails_doc_chunks c
JOIN guardrails_doc_sections s
  ON c.doc_id = s.doc_id
 AND c.section_id = s.section_id
WHERE c.chunk_id = ANY(:candidate_chunk_ids);
```

## Step 7: Deduplicate

Deduplicate by:

```text
doc_id + section_id + normalized rule meaning
```

Keep the highest-scoring chunk per section unless multiple chunks contain distinct obligations.

## Step 8: Final output shaping

Return only structured guardrails:

```json
{
  "can_say": [],
  "must_disclose": [],
  "must_avoid": [],
  "evidence_required": [],
  "source_rules": []
}
```

---

# 13. Hybrid Retrieval Fallback

Although token-based retrieval should be primary, embeddings can help when:

* business context uses unusual wording
* document language differs from user terminology
* token search returns too few candidates
* synonyms are not covered in taxonomy

Use `guardrails_doc_chunk_embeddings` only after metadata gating. The embeddings table stores chunk-level vector representations linked by `chunk_id` and `doc_id`. 

Recommended hybrid approach:

```text
1. Metadata gate
2. Token retrieval
3. If fewer than N results:
   run vector search over gated docs only
4. Merge candidates
5. Apply actionability filters
6. Rank using deterministic legal relevance scoring
```

Do not allow vector search alone to return final rules.

---

# 14. Example: Healthcare Brand Promoting Advanced Treatment

## Input

```json
{
  "industry": "healthcare",
  "service": "advanced treatment",
  "audience": "patients",
  "intent": "marketing",
  "claims": [
    "advanced treatment",
    "high success rate",
    "improves outcomes"
  ]
}
```

## Generated risk profile

```json
{
  "risk_tags": [
    "misleading_claims",
    "therapeutic_claims",
    "substantiation_required",
    "cure_guarantee",
    "patient_targeting"
  ],
  "tokens": [
    "advertising",
    "marketing",
    "promotion",
    "claim",
    "patient",
    "treatment",
    "therapy",
    "cure",
    "guarantee",
    "success rate",
    "outcome",
    "clinical evidence",
    "substantiation",
    "misleading"
  ]
}
```

## Should retrieve

```text
Rules restricting guaranteed cure claims
Rules requiring evidence for treatment outcome claims
Rules prohibiting misleading patient-facing medical advertisements
Rules requiring disclaimers or qualifications around success rates
Rules restricting exaggerated safety or efficacy claims
```

## Should not retrieve

```text
Hospital registration rules
Medical licensing rules
General patient record rules
Clinical establishment inspection rules
Doctor qualification rules unless tied to advertising claims
General criminal penalty sections
```

---

# 15. Production Architecture

## Components

```text
Business Context Parser
        ↓
Claim & Audience Risk Classifier
        ↓
Token Expansion Engine
        ↓
Metadata Gate
        ↓
Token-Based PostgreSQL Retrieval
        ↓
Actionability Classifier
        ↓
Section-Aware Ranker
        ↓
Deduplication Layer
        ↓
Guardrail Formatter
```

---

# 16. Minimal Implementation Milestones

## Milestone 1: Metadata-gated lexical retrieval

Implement:

* tag normalization
* document filtering using `guardrails_doc_metadata`
* full-text search over `guardrails_doc_chunks.retrieval_text`
* basic scoring

## Milestone 2: Actionability filter

Add deterministic filters for:

* prohibition
* disclosure
* substantiation
* sensitive audience
* marketing/content applicability

## Milestone 3: Section-aware output

Use:

* `section_label`
* `section_title`
* `section_path`
* `doc_id`
* `chunk_id`

Return source-backed, section-aware guardrails.

## Milestone 4: Claim/audience intelligence

Add risk classification for:

* guarantees
* performance claims
* superiority claims
* safety claims
* accuracy claims
* vulnerable audience targeting

## Milestone 5: Hybrid fallback

Use embeddings only when token retrieval has low recall.

---

# 17. Final Recommended Retrieval Contract

The retriever should expose an API like:

```json
{
  "business_context": {
    "industry": "healthcare",
    "services": ["advanced treatment"],
    "audience": ["patients"],
    "intent": "marketing",
    "claims": ["high success rate", "advanced treatment"],
    "country": ["India"],
    "channels": ["website", "social media"]
  },
  "retrieval_mode": "token_first",
  "max_rules": 10,
  "strict_actionable_only": true
}
```

And return:

```json
{
  "guardrails": [
    {
      "guardrail_type": "prohibition",
      "risk": "cure_guarantee",
      "rule_summary": "Do not claim or imply guaranteed cure or assured treatment outcomes.",
      "must_avoid": [
        "Guaranteed cure",
        "Assured recovery",
        "100% success"
      ],
      "must_disclose": [
        "Results may vary by patient condition.",
        "Claims must be supported by clinical evidence."
      ],
      "applies_when": {
        "industry": "healthcare",
        "audience": "patients",
        "claim_type": "treatment outcome"
      },
      "source": {
        "doc_id": "...",
        "chunk_id": "...",
        "section_label": "...",
        "section_title": "...",
        "section_path": ["...", "..."]
      }
    }
  ],
  "excluded_reasoning": {
    "excluded_general_laws": true,
    "excluded_non_marketing_rules": true,
    "excluded_non_actionable_definitions": true
  }
}
```

---

# 18. Key Design Rule

The system should never ask:

```text
“Which laws are related to healthcare?”
```

It should ask:

```text
“Which legally enforceable sections restrict or require specific things in patient-facing healthcare marketing claims?”
```

That distinction is what prevents noisy retrieval and keeps the output useful for compliant content creation.
