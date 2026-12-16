# Acme Financial — Data Classification and Handling Policy

**Policy ID:** SEC-310 | **Owner:** Chief Data Officer | **Effective:** January 15, 2026 | **Review cycle:** Annual

## 1. Purpose
To ensure information is protected in proportion to its sensitivity and regulatory requirements.

## 2. Classification Levels

| Level | Definition | Examples |
|---|---|---|
| Public | Approved for public release | Press releases, published rates, marketing material |
| Internal | Routine business information, low impact if disclosed | Org charts, internal announcements, this policy |
| Confidential | Significant harm if disclosed | Customer contact details, contracts, non-public financials, source code |
| Restricted | Severe harm or regulatory breach if disclosed | Account numbers, card data (PAN), national ID numbers, authentication secrets, M&A plans |

Data with no label is treated as **Confidential** until classified.

## 3. Labeling
Documents must carry their classification in the header or footer. Datasets registered on the AI platform must record their classification as metadata.

## 4. Handling Requirements
- **Storage:** Confidential and Restricted data must be stored only in approved, encrypted repositories. Restricted data may not be stored on laptops.
- **Transmission:** Restricted data may be transmitted only over approved encrypted channels. Restricted data must never be sent via email, even encrypted.
- **Printing:** Restricted data may be printed only on secure-release printers in Acme offices.
- **AI and analytics:** Restricted data must be tokenized or masked before use in model training, evaluation, or retrieval-augmented generation (RAG) indexes. Confidential data may be used in RAG only in projects approved by the Data Governance Council.

## 5. Retention
| Record type | Retention period |
|---|---|
| Customer account records | 7 years after account closure |
| Transaction records | 7 years |
| Employee records | 6 years after separation |
| Marketing consent records | Duration of consent plus 2 years |
| Model training datasets | 3 years after model retirement |

## 6. Disposal
Paper containing Confidential or Restricted data must be shredded using cross-cut shredders or secure bins. Storage media must be wiped to NIST 800-88 standard or physically destroyed, with a certificate of destruction retained for **3 years**.

## 7. Data Owners
Every dataset must have a named data owner at Director level or above who approves access requests and reviews classification **annually**.

## 8. Breach of Handling Rules
Mishandling of Restricted data must be reported as a security incident under SEC-320 within **1 hour** of discovery.
