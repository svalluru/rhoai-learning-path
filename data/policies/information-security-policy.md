# Acme Financial — Information Security Policy

**Policy ID:** SEC-301 | **Owner:** Chief Information Security Officer (CISO) | **Effective:** January 15, 2026 | **Review cycle:** Annual

## 1. Purpose and Scope
This policy establishes the minimum security controls protecting Acme Financial information systems. It applies to all employees, contractors, and third parties with access to Acme systems.

## 2. Authentication
- Passwords must be at least **14 characters** and must not appear in known breached-password lists.
- Passwords are not force-rotated on a schedule but must be changed immediately if compromise is suspected.
- Multi-factor authentication (MFA) is mandatory for all remote access, email, cloud consoles, and production systems. Phishing-resistant MFA (FIDO2 security keys) is mandatory for privileged accounts.
- Accounts are locked after **5 consecutive failed** login attempts for **15 minutes**.

## 3. Access Control
- Access follows least privilege and is granted through role-based groups.
- Managers must recertify their team's access every **quarter** (every 90 days).
- Privileged access to production requires just-in-time elevation with a maximum session of **4 hours** and is recorded.
- Access for leavers must be revoked within **4 hours** of termination; for transfers, within **5 business days**.

## 4. Patch and Vulnerability Management
| Severity (CVSS) | Remediation deadline |
|---|---|
| Critical (9.0–10.0) | 7 calendar days |
| High (7.0–8.9) | 30 calendar days |
| Medium (4.0–6.9) | 90 calendar days |
| Low (below 4.0) | Next maintenance cycle |

Internet-facing systems with a known exploited vulnerability must be patched or mitigated within **72 hours**.

## 5. Encryption
Data classified Confidential or Restricted must be encrypted at rest using AES-256 and in transit using TLS 1.2 or higher. Encryption keys are managed in the corporate HSM and rotated every **12 months**.

## 6. Logging and Monitoring
Security logs are retained for **13 months** online and **7 years** in archive. The Security Operations Center (SOC) monitors alerts 24x7.

## 7. Security Training
All staff must complete security awareness training within **30 days** of joining and annually thereafter. Employees who fail **two** simulated phishing tests in a 12-month period must complete remedial training.

## 8. Endpoint Security
All endpoints must run the approved EDR agent and full-disk encryption. USB mass storage is blocked by default; exceptions require CISO approval.

## 9. Generative AI Use
Only approved internal AI services hosted on the Acme AI platform may process Confidential or Restricted data. Public AI tools may be used for Public data only.

## 10. Violations
Violations may result in disciplinary action up to termination and may be reported to regulators.
