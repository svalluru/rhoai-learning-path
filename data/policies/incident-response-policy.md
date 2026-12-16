# Acme Financial — Security Incident Response Policy

**Policy ID:** SEC-320 | **Owner:** CISO | **Effective:** January 15, 2026 | **Review cycle:** Annual, and after every Severity 1 incident

## 1. Purpose
To define how Acme Financial detects, reports, contains, and recovers from security incidents.

## 2. Reporting
Any employee who suspects a security incident must report it to the Security Operations Center (SOC) immediately, and no later than **1 hour** after discovery, by phone (extension 4357) or the incident portal.

## 3. Severity Levels

| Severity | Description | Initial response time | Executive notification |
|---|---|---|---|
| SEV1 — Critical | Confirmed breach of Restricted data, ransomware, or outage of a critical customer service | 15 minutes | CISO and CEO within 1 hour |
| SEV2 — High | Suspected breach of Confidential data, compromised privileged account | 1 hour | CISO within 4 hours |
| SEV3 — Medium | Malware contained to a single endpoint, policy violation with limited exposure | 4 hours | Weekly report |
| SEV4 — Low | Unsuccessful attack attempts, minor policy deviations | 1 business day | Monthly report |

## 4. Response Phases
1. **Identification:** SOC validates and assigns severity.
2. **Containment:** isolate affected systems; for SEV1, containment actions must begin within **1 hour** of declaration.
3. **Eradication:** remove root cause.
4. **Recovery:** restore from known-good backups; verify integrity.
5. **Lessons learned:** a post-incident review must be held within **10 business days** of closure for SEV1 and SEV2 incidents.

## 5. Regulatory and Customer Notification
- Regulators must be notified of a major incident within **24 hours** of classification as SEV1, with an intermediate report within **72 hours** and a final report within **30 days**.
- Affected customers must be notified without undue delay and no later than **72 hours** after confirming their personal data was compromised.
- All external notifications are approved by Legal and the CISO.

## 6. Evidence Handling
Evidence must be preserved with a documented chain of custody. Forensic images are retained for **2 years** or longer if litigation is expected.

## 7. Incident Response Team
The Computer Security Incident Response Team (CSIRT) includes Security, IT Operations, Legal, Communications, and the business owner. The on-call incident commander rotates **weekly**.

## 8. Testing
The incident response plan is tested with a tabletop exercise at least **twice per year** and a full simulation **annually**.
