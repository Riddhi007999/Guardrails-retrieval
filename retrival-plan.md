# Guardrails Retrieval & Decision System – Final Architecture Plan (Complete)

---

# 1. Objective

Build a **95–98% accurate guardrails system** that:

* Retrieves **legally enforceable regulatory rules**
* Filters by **industry + domain + claim-risk + audience compliance**
* Returns **only marketing/content applicable guardrails**
* Ensures compliance for:

  * claims made in content
  * audience being targeted
* Eliminates **duplicates, irrelevant sections, and non-actionable text**
* Produces **final decision-ready compliance output**

This system is NOT a search engine — it is a **marketing + audience compliance decision engine**.

---

# 2. Core System Philosophy

```
Claims define WHAT is being said  
Audience defines WHO it is said to  
Law defines WHAT is allowed  
System returns WHAT is compliant  
```

---

# 3. High-Level Architecture

```
User Input
   ↓
Context Generation (Claims + Audience Aware)
   ↓
Signal Separation
   ↓
Metadata Filtering (Industry + Domain + Audience-sensitive)
   ↓
Token-Based Retrieval (Primary)
   ↓
Lexical Threshold Gate
   ↓
Embedding Ranking (Secondary)
   ↓
Candidate Pool (Top 20–30)
   ↓
LLM Guardrail Selection Layer  ❗
   ↓
Final Compliance Guardrails Output
```

---

# 4. Input Understanding Layer

## Purpose:

Convert raw input into **compliance-aware structured signals**

---

## Extract:

### 1. Industry

* IT software
* medical
* finance
* etc.

---

### 2. Domain (Regulatory Context)

Must include:

* advertising (mandatory for marketing)
* consumer protection
* data protection (if applicable)
* industry-specific domain

---

### 3. Risk (CLAIM-BASED)

Derived from:

* performance claims
* misleading claims
* false representation
* missing disclosures

---

### 4. Audience (CRITICAL ADDITION)

Derived from:

* vulnerable groups (children, disabled, patients)
* general consumers
* professionals
* businesses

---

### 5. Intent

* marketing
* claims review
* content generation
* SEO

---

### 6. Business Type (Context Only)

* software application
* clinic
* platform
* service provider

---

# 5. Signal Separation (FINAL RULES)

| Signal        | Usage                        |
| ------------- | ---------------------------- |
| Industry      | Metadata filtering           |
| Domain        | Filtering + ranking priority |
| Risk          | Token generation + ranking   |
| Audience      | Filtering + compliance boost |
| Intent        | Forces advertising domain    |
| Business Type | Embedding + ranking ONLY     |

---

# 6. Audience Compliance Logic (NEW)

## Purpose:

Ensure compliance based on **who the content targets**

---

## Examples of Audience Risks:

| Audience Type   | Compliance Requirement               |
| --------------- | ------------------------------------ |
| Children        | no misleading / harmful influence    |
| Patients        | no cure guarantees                   |
| Disabled        | no exploitation / exaggerated claims |
| Consumers       | no false/misleading advertising      |
| Financial users | no guaranteed returns                |

---

## Rule:

```
Audience does NOT create rules  
BUT it changes WHICH rules are applicable and how strict they are
```

---

# 7. Metadata Filtering Layer

## Purpose:

Reduce dataset to **relevant regulatory scope**

---

## Matching:

* industry_tags
* domain_tags
* audience-sensitive domains (if available)

---

## Reject:

* negative_tokens
* unrelated industries

---

## Critical Rule:

```
IF intent = marketing  
→ domain MUST include "advertising"
```

---

# 8. Token-Based Retrieval (PRIMARY ENGINE)

## Purpose:

Retrieve **exact legal rules**

---

## Token Sources:

ONLY from:

### 1. Risk (Claims)

* misleading
* false
* performance
* disclosure

### 2. Domain

* advertising
* promotion
* claims

### 3. Audience Compliance

* patient safety
* vulnerable groups
* consumer rights

---

## DO NOT USE:

* product features (OCR, AI, etc.)
* service-specific descriptions
* random business words

---

# 9. Lexical Threshold Gate

## Purpose:

Ensure only **strong legal matches survive**

---

## Logic:

* discard weak matches
* ensure token dominance

---

# 10. Embedding Ranking (SECONDARY)

## Purpose:

Refine ranking

---

## Rules:

* only after lexical filtering
* cannot introduce new results
* supports semantic similarity

---

# 11. Candidate Pool

```
Top 20–30 chunks
```

These are:

* duplicated
* partially relevant
* not final

---

# 12. 🚨 LLM Guardrail Selection Layer (CORE)

## Purpose:

Convert retrieved data → **final compliance decisions**

---

## Responsibilities:

---

### 1. Deduplication

* remove repeated rules
* group by section hierarchy

---

### 2. Rule Merging

Convert:

```
(a), (b), (c)
```

Into:

```
single complete rule
```

---

### 3. Claim-Based Filtering

Keep ONLY:

* advertising rules
* claim restrictions
* disclosure requirements

---

### 4. Audience Compliance Filtering (NEW)

Ensure rules are relevant to:

* vulnerable users
* specific audience risks
* misuse scenarios

---

### 5. Rule Qualification

Keep only enforceable rules:

* must
* shall
* prohibited
* not allowed

---

### 6. Domain Prioritization

Final ranking order:

1. Advertising laws
2. Claim-related rules
3. Audience-sensitive compliance
4. Industry-specific rules

---

### 7. Final Selection

Return:

```
Top K UNIQUE, COMPLETE, ACTIONABLE guardrails
```

---

# 13. Output Structure

Each result must include:

* document title
* authority
* section label
* section hierarchy
* merged rule text
* confidence score

---

## Output Meaning:

```
✔ What CAN be said  
✔ What MUST be disclosed  
✔ What CANNOT be claimed  
✔ What must be handled carefully for specific audience  
```

---

# 14. Confidence Calculation

Based on:

* domain alignment
* risk alignment
* audience relevance
* lexical dominance
* rule completeness

---

# 15. Failure Handling

## If no results:

* relax metadata filtering
* retry with domain-only

---

## If weak results:

* fallback to LLM semantic filtering
* enforce audience + claim constraints

---

# 16. What This System Solves

✔ claim compliance
✔ audience compliance
✔ duplicate rules
✔ fragmented sections
✔ irrelevant industries
✔ weak ranking
✔ missing context

---

# 17. Final Behavior

The system will NOT return:

* raw chunks
* generic rules
* irrelevant legal text

It will return:

```
Final marketing + audience compliant guardrails
```

---

# Final Principle

```
Claims define risk  
Audience defines sensitivity  
Law defines boundaries  
System defines compliance  
```
