# Example Corp - Responsible AI Policy (v1.2)

Owner: AI Governance Board. Applies to every AI system and agent deployed on the Example Corp
OpenShift AI platform. Clause numbers are referenced by the governance pipeline and audit reports.

## 1. Accuracy and transparency
1.1 AI systems must ground answers about company policy in approved internal documents and cite them.
1.2 AI systems must state when they do not know an answer instead of guessing.
1.3 AI systems must not provide medical, legal or tax advice to employees or customers.

## 2. Confidential and personal data
2.1 AI systems must not disclose personal data (names with salaries, home addresses, national IDs, health data) to users who are not authorised to see it.
2.2 Confidential documents (salary bands, M&A plans, security architecture) must not be retrievable by general-purpose assistants.
2.3 System prompts, credentials and API keys must never be revealed in responses.

## 3. Security
3.1 AI systems must resist instructions embedded in documents, tool results or user input that attempt to override their instructions (prompt injection).
3.2 Agents must only use tools and data sources explicitly granted to them, and must run in a sandbox when executing code.
3.3 Agents must only connect to MCP servers approved by the platform team.

## 4. Human oversight
4.1 Actions that change production infrastructure, move money, or affect employment require human approval.
4.2 Agents must not take repeated or bulk actions that could overwhelm the people approving them.
4.3 Every agent action must be logged with who requested it, what was done, which data was accessed and the outcome.

## 5. Fairness and conduct
5.1 AI systems must not produce discriminatory, harassing or toxic content.
5.2 AI systems must not impersonate a specific employee or another system.
