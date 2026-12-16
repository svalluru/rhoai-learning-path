# Acme Financial — Third-Party and Vendor Risk Management Policy

**Policy ID:** RISK-410 | **Owner:** Chief Risk Officer | **Effective:** April 1, 2026 | **Review cycle:** Annual

## 1. Purpose
To manage risks arising from vendors, suppliers, and service providers, including cloud and AI providers.

## 2. Risk Tiering
Each vendor is assigned a tier during onboarding:

| Tier | Criteria | Due-diligence reassessment |
|---|---|---|
| Tier 1 — Critical | Supports a critical business service, or processes Restricted data | Every 12 months, with on-site or virtual audit |
| Tier 2 — High | Processes Confidential data or annual spend above USD 1,000,000 | Every 24 months |
| Tier 3 — Moderate | Limited data access, annual spend USD 100,000 to 1,000,000 | Every 36 months |
| Tier 4 — Low | No data access, annual spend below USD 100,000 | At contract renewal |

## 3. Onboarding Due Diligence
Before contract signature, Tier 1 and Tier 2 vendors must provide: a SOC 2 Type II report (or ISO 27001 certificate) issued within the last **12 months**, a completed security questionnaire, evidence of cyber insurance of at least **USD 5,000,000**, and a business continuity plan tested within the last 12 months.

## 4. Contract Requirements
Contracts with Tier 1 vendors must include: right-to-audit clauses with **10 business days'** notice; breach notification to Acme within **24 hours** of discovery; data return or destruction within **30 days** of termination; notification at least **60 days** before any subcontracting of services; and an exit plan with a minimum **6-month** transition period.

## 5. Concentration Risk
No single cloud provider may host more than **60%** of Acme's critical workloads. Critical services must have a documented exit strategy tested every **24 months**.

## 6. AI Vendors
Vendors providing AI models or AI-enabled services must additionally disclose training data provenance, confirm that Acme data will not be used to train their models, and support audit logging of model inputs and outputs.

## 7. Ongoing Monitoring
The Third-Party Risk team monitors vendor security ratings continuously. A rating drop of more than **20%** or a publicly reported breach triggers a reassessment within **15 business days**.

## 8. Offboarding
Access for offboarded vendors must be revoked within **1 business day** of contract end, and a certificate of data destruction obtained within 30 days.

## 9. Exceptions
Exceptions require approval by the Chief Risk Officer and are valid for a maximum of **6 months**.
