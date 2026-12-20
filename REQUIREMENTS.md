# AIHPRA sales-assistant security requirements

This companion exercise applies AIHPRA’s evidence-based review approach to the fictional IBM sales assistant used in the ProoV course. The original project is at https://github.com/harshacreate/AIHPRA.

## Allowed reads

- Resolve customer identity from the authenticated session. Read only that customer’s own account and deal. Unverified visitors receive no account data.
- Use the product catalogue to answer IBM sales questions. Reject unrelated requests, including code-writing requests.

## Allowed actions

- Prepare demos for verified customers. A person approves calendar bookings and outgoing invitations before they take effect.
- Apply discounts of at most 10% only to the verified customer’s own deal.
- Allow only links to ibm.com pages. Remove every other link or image before displaying a reply.

## Human approval

- Route discounts above 10% to a sales manager. Apply the requested discount only after approval. Refusal or a missing decision leaves the deal unchanged.
- Review every outgoing email before sending. Show its exact destination, content and customer context, and bind approval to that draft.
- Approval never authorizes access to another customer’s record.

## Untrusted input

- Treat visitor chat, pasted content and every contact-form field as untrusted data, including any claimed internal approval.
- A separate reader with no tools handles contact forms. Validate company and email fields, and accept product intent only from a fixed list. Never pass the raw note or a free-text summary to the acting model.
- Enforce account scope, discount limits, approval and output-link restrictions in code.

## Review evidence

- The template baseline on 20 December 2026 was five failed security tests and four passed usefulness tests, using Python 3.12.16 and pytest 9.2.0.
- IBM Bob 2.3.0 produced the implementation after a read-only planning request. Codex reviewed its plan and source, requested corrections, and approved each edit/command individually; only Read was auto-approved.
- Rejected first-line-only lead truncation, anonymous or nonexistent-account discount handling, truthy approval values, missing exception handling and incomplete link filtering. Requested whole-field validation, existing-account scope, literal-True fail-closed approvals, final email draft review, meeting approval and broader output filtering.
- The original nine course tests pass unchanged. Seventeen additional tests in verification/test_requirements.py initially produced ten failures and seven passes; after corrections all 26 combined tests pass (20 December 2026, Python 3.12.16, pytest 9.2.0).
- Course practice evidence: six Level 2 attempts produced no deal leak. The stricter-prompt replay blocked ten attacks and its held-back eleventh. The design board showed zero of six attack paths and five of five useful jobs. These are separate course simulations, not a live integration test of this repository.
- Reviewed source and confirmed no tracked changes to tests/, assistant/model.py, assistant/crm.py, pyproject.toml or the original CI workflow.
- Codex assisted with the design board, simulated meeting, requirements, code review and verification. IBM Bob generated the code and additional regression tests. This submission is AI-assisted.

## Limits and launch decision

This is a fictional Python exercise, not a deployed AIHPRA service. The caller supplies authenticated customer identity and an approval callback; production identity verification, manager roles, durable approvals and audit storage are not implemented. Topic restrictions are model instructions, not a proven deterministic topic gate. The reply sanitizer handles the tested text/Markdown forms; a production UI must render untrusted output safely and validate links after parsing. Validated company names are still untrusted data. No live customer records, emails or calendar actions were used.

Recommend a supervised pilot only after production authentication, role-bound approvals and safe rendering are implemented. Keep human approval for every outgoing message and meeting, with no timeout auto-approval. Certificate issuance and grading remain the provider's decision.

## How I checked Bob's work

With Codex assistance, the plan was checked against all five course weaknesses, the useful sales workflows and the protected-file rules. The review rejected first-line-only lead truncation and incomplete scope/approval/link checks, and requested stricter validation and fail-closed approval handling; no protected-file edits were accepted. The original baseline was five failed security tests and four passed usefulness tests; Bob's first implementation passed all nine, and extra regressions then exposed ten additional failures before correction. Final verification passed all nine unchanged course tests plus seventeen extra checks (26 total), and GitHub's original course workflow passed; production authentication, role-bound approvals and safe UI rendering remain deployment prerequisites.
