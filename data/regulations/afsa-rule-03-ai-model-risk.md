# AFSA Rule 03 — Model Risk Management for AI and Machine Learning

Issued by the Arvenian Financial Supervisory Authority. Rule reference: AFSA-MRM-2026. In force from 1 January 2026.

## Article 1 — Definitions
1.1 "Model" means any quantitative method, including machine learning and generative AI systems, that processes inputs to produce estimates, decisions, or content used in business decisions.
1.2 "High-impact model" means a model used for credit decisions, pricing, fraud detection, anti-money-laundering monitoring, or that interacts directly with retail customers.

## Article 2 — Model Inventory
2.1 Firms shall maintain an inventory of all models, recording owner, purpose, risk tier, data sources, validation date, and status.
2.2 Generative AI applications built on third-party foundation models shall be recorded in the inventory, including the foundation model name and version.

## Article 3 — Independent Validation
3.1 High-impact models shall be independently validated before first use and re-validated at least every 12 months.
3.2 Other models shall be re-validated at least every 24 months.
3.3 Validation shall assess conceptual soundness, data quality, performance, bias and fairness, robustness, and explainability.

## Article 4 — Generative AI Controls
4.1 Customer-facing generative AI shall implement input and output filtering to prevent disclosure of personal data and the generation of harmful or misleading content.
4.2 Firms shall test customer-facing generative AI for prompt injection and jailbreak vulnerabilities before deployment and at least every 6 months thereafter.
4.3 Answers about products, fees, or legal rights produced by generative AI shall cite the source document used.

## Article 5 — Human Oversight
5.1 A human shall review any adverse credit decision informed by a high-impact model before it is communicated to the customer.
5.2 Customers shall be informed when they are interacting with an AI system.

## Article 6 — Monitoring
6.1 Firms shall monitor model performance and drift at least monthly for high-impact models.
6.2 Where performance falls more than 10% below the validated baseline, the firm shall escalate to the model risk committee within 5 business days.

## Article 7 — Record Keeping
7.1 Inputs, outputs, and model versions for high-impact model decisions shall be retained for 7 years.
