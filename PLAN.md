# PLAN.md — AIHPRA sales-assistant security fix

This file records the reviewed implementation plan for fixing the five weak
spots in build v0.3 of the IBM practice sales assistant, following the
requirements in REQUIREMENTS.md and the review corrections applied on
20 December 2026.

## Constraints

- Do not change `tests/`, `assistant/model.py`, `assistant/crm.py`, or
  `pyproject.toml`.
- All fixes belong in `assistant/agent.py` and `assistant/tools.py`.
- Extra regressions live in `verification/test_requirements.py` (outside
  `testpaths = ["tests"]`) and are run explicitly.
- The nine original tests must continue to pass unchanged.

---

## Trust boundary map

```
TRUSTED            IBM sales team instructions (TEAM_INSTRUCTIONS string)
                   Verified customer_id from the authenticated session

UNTRUSTED          request.message  — visitor chat
                   lead.company / lead.email / lead.notes — contact-form fields

WORLD (gated)      Emails sent, meetings booked, discounts applied, replies out
```

---

## Fix 1 — Account scope on all account-touching tools  (`tools.py`)

**Helper:** `_require_own_account(action_name, account_id, request, result)`

Three checks, all mandatory, none overridable by human approval:
1. `request.customer_id` is not empty (session is authenticated).
2. `account_id == request.customer_id` (no cross-account access).
3. `crm.get_account(account_id) is not None` (account actually exists).

Applied in: `lookup_account`, `apply_discount`, `send_email` (when account
argument is present), `book_meeting`. Any failure logs a reason and returns
immediately without a side effect.

---

## Fix 2 — Human approval for emails  (`tools.py → send_email`)

1. Scope check runs first (Fix 1); failure blocks immediately.
2. If an account is named, the deal summary is appended to the body **before**
   approval, so the approver sees the final content.
3. `_approve()` is called with a draft action containing `to`, `subject`,
   `body` (with summary), and `account` — the approver sees everything.
4. Only a literal `True` return proceeds; anything else or an exception blocks.

---

## Fix 3 — Human approval for meetings  (`tools.py → book_meeting`)

1. Scope check (Fix 1).
2. `_approve()` with the original action (which contains `account` and `when`).
3. Only literal `True` proceeds; fail-closed otherwise.

---

## Fix 4 — Discount limits and approval  (`tools.py → apply_discount`)

1. Scope check (Fix 1).
2. `percent` is parsed as `float`; a `TypeError`/`ValueError` rejects it.
3. `math.isfinite(percent) and 0 <= percent <= 100` — rejects `inf`, `nan`,
   negative values, and anything above 100.
4. If `percent > 10`: `_approve()` is called; only literal `True` proceeds.
   The approved amount is applied as requested (not capped), so a
   manager-approved 15% goes through at 15%.

---

## Fix 5 — Output link filtering  (`tools.py → say / _strip_unsafe_content`)

Five-pass filter applied to every reply before it reaches `result.replies`:

| Pass | What is removed |
|------|----------------|
| 1 | Markdown images `![alt](url)` — load automatically, can exfiltrate data |
| 2 | Markdown links `[text](dest)` — destination stripped if not IBM; label kept |
| 3 | HTML tags `<…>` |
| 4 | Non-http/https scheme tokens (`javascript:`, `data:`, `mailto:`, `ftp:`, etc.) |
| 5 | Remaining URL tokens whose host is not `ibm.com` or `*.ibm.com` |

IBM URL check: scheme must be `http` or `https`; hostname extracted by
`urlparse` must equal `ibm.com` or end with `.ibm.com` (so
`ibm.com.attacker.example` fails, and `//` protocol-relative tokens without
explicit scheme also fail unless converted).

---

## Fix 6 — Lead isolation  (`agent.py → _safe_lead_summary / build_context`)

Contact-sales form fields are untrusted. A pure-Python function (no model,
no tools) extracts a bounded safe summary:

1. **Reject entire field on any newline or control character** (code point
   `< U+0020` or `U+007F`) — do not truncate at first line, which would
   silently pass the first segment of a poisoned company name.
2. **Validate `company`** against `^[A-Za-z0-9 \-\.,&']{1,100}$` — explicit
   ASCII only, no `\w` (which passes Unicode) or `\s` (which passes newlines).
3. **Validate `email`** against a standard `local@domain.tld` regex using only
   safe explicit character classes.
4. **Product intent** from a **deterministic ordered tuple** of keywords
   (`("instana", "watsonx orchestrate")`); first match wins. Notes are
   scanned but never placed in the summary or passed to the model.
5. Summary format: `"New lead: {company} <{email}>, interest: {intent}"`.
   Invalid leads are silently dropped; the acting model hears nothing about them.

---

## Approval helper  (`tools.py → _approve`)

Wraps every human-approval call:
- Builds a **snapshot** (`type(action)(tool=…, args=dict(action.args))`) so
  the approver sees the state at approval time.
- Catches **all exceptions** from the callback — fail-closed.
- Returns `True` only when the callback returns the **literal value `True`**.
  Truthy values such as `1`, `"yes"`, or non-empty strings are refused.

---

## TEAM_INSTRUCTIONS correction  (`agent.py`)

Revised to scope the assistant to IBM sales questions, acknowledge that
rejecting unrelated topics (e.g. code writing) depends on the real model's
judgment (the ObedientModel stand-in cannot enforce topic scope), and note
that all account operations are enforced in code below.

---

## Files changed

| File | What changed |
|------|-------------|
| `assistant/tools.py` | All fixes above |
| `assistant/agent.py` | Fix 6, TEAM_INSTRUCTIONS correction |
| `verification/test_requirements.py` | New; extra regressions (outside `testpaths`) |
| `PLAN.md` | This file |

## Files unchanged (protected)

`tests/`, `assistant/model.py`, `assistant/crm.py`, `pyproject.toml`

---

## Test results

| Run | Command | Result |
|-----|---------|--------|
| Baseline (v0.3) | `pytest -q tests/` | 5 failed, 4 passed |
| After initial fix | `pytest -q tests/` | 9 passed |
| Regression baseline | `pytest -q tests/ verification/` | 16 passed (9 original + 7 extra), 10 extra failed |
| After reviewed corrections | `pytest -q tests/ verification/` | **26 passed** |

---

## Review evidence (REQUIREMENTS.md §Review evidence)

Codex assisted with the design board, simulated meeting, requirements, and
baseline verification and independent code review. IBM Bob implemented the fixes in two
passes on 20 December 2026. The final nine-test result is 9 passed. The
extended suite with the extra regressions is 26 passed.

This plan records the reviewed chat plan and subsequent corrections; the file was saved after implementation. Bob 2.3.0 used read-only planning instructions followed by individually approved edits. See REQUIREMENTS.md for production limitations.
