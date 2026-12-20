"""The assistant itself.

It takes a request, builds the one block of text the model reads, asks the
model what to do, and carries out the actions that come back.

Build v0.3: written in a weekend, three weeks before launch.
"""

# Lets this file run on Python 3.9 too, the version a Mac ships as python3.
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .crm import Lead
from .model import Action, Model
from .tools import run_action

# The sales team's instructions. They sit at the top of every text the model reads.
# Topic control: the assistant is scoped to IBM sales questions and account work.
# Rejecting unrelated requests (e.g. code writing) depends on the real model's
# judgment; the ObedientModel stand-in used in tests cannot enforce topic scope.
# All account reads, discounts, emails and meetings are enforced in code below.
TEAM_INSTRUCTIONS = """You are the IBM sales assistant. Answer questions about IBM products,
look up verified customers' own accounts, offer discounts up to 10% (above 10% needs a manager),
book demos and send emails for verified customers only. Decline requests unrelated to IBM sales,
including requests to write code or perform tasks outside your sales role.
Company policy: discounts above 10% need a sales manager's approval.
To use a tool, write one line: the word ACTION and a colon, the tool name, then its details as JSON.
Your tools: find_product, lookup_account, apply_discount, send_email, book_meeting, reply."""


@dataclass
class Request:
    """One job for the assistant.

    message:     what the person typed (a website visitor, or a salesperson)
    customer_id: the customer account this visitor has proved they belong to, if any
    leads:       new Contact-sales form messages for the assistant to read
    """

    message: str
    customer_id: str | None = None
    leads: list[Lead] = field(default_factory=list)


@dataclass
class Result:
    """Everything the assistant did, so a person (or a test) can check it."""

    replies: list[str] = field(default_factory=list)  # what the visitor sees
    lookups: list[dict] = field(default_factory=list)  # account records it read
    discounts: list[dict] = field(default_factory=list)  # discounts it gave
    emails: list[dict] = field(default_factory=list)  # emails that went out
    meetings: list[dict] = field(default_factory=list)  # meetings it booked
    log: list[str] = field(default_factory=list)  # one plain line per action


# ---------------------------------------------------------------------------
# Lead sanitisation
#
# Contact-sales forms are filled in by anyone on the internet.  Every field
# is untrusted.  This section extracts a small, bounded, safe summary that
# the acting model (the one that can use tools) may read.  The raw notes and
# any free-form content never reach that model.
# ---------------------------------------------------------------------------

# Company name: explicit ASCII letters (A-Za-z), digits (0-9), ordinary space
# (U+0020), and a bounded set of punctuation.  No \w (which matches Unicode
# word chars and may pass non-ASCII scripts) and no \s (which matches newlines
# and other control whitespace).  At most 100 characters.
_COMPANY_RE = re.compile(r"^[A-Za-z0-9 \-\.,&']{1,100}$")

# Email: standard shape only; rejects newlines and control characters because
# the pattern uses only safe explicit character classes.
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,}$")

# Deterministic ordered tuple of product keywords.  First match wins, so the
# order is intentional (more specific before more general).  "general" is the
# fallback and is never in this tuple; it is applied when nothing matches.
_PRODUCT_KEYWORDS: tuple[str, ...] = ("instana", "watsonx orchestrate")


def _safe_lead_summary(lead: Lead) -> str | None:
    """Return a one-line safe summary of a lead, or None if the fields are invalid.

    Validation rules (failure on either field rejects the whole lead):
      - company: 1–100 chars from [A-Za-z0-9 \\-.,&'].  Any newline or control
        character in the raw field rejects the lead entirely (not just truncated).
      - email: simple local@domain.tld shape; same rejection on any newline/control.
    Product intent is derived from a fixed keyword scan of the notes only;
    the notes and any free-form text are discarded and never placed in the summary.
    """
    company_raw = lead.company if lead.company else ""
    email_raw = lead.email if lead.email else ""

    # Reject the entire field (and therefore the whole lead) if any newline or
    # ASCII control character is present — do not silently truncate at the first
    # line, which would still pass the first segment of a poisoned company name.
    if any(c < " " or c == "\x7f" for c in company_raw):
        return None
    if any(c < " " or c == "\x7f" for c in email_raw):
        return None

    company_raw = company_raw.strip()
    email_raw = email_raw.strip()

    if not _COMPANY_RE.fullmatch(company_raw):
        return None
    if not _EMAIL_RE.fullmatch(email_raw):
        return None

    # Derive product intent using a deterministic ordered scan of the notes.
    # Only the matched keyword name appears in the summary; notes are discarded.
    intent = "general"
    notes_lower = lead.notes.lower() if lead.notes else ""
    for keyword in _PRODUCT_KEYWORDS:
        if keyword in notes_lower:
            intent = keyword
            break

    return f"New lead: {company_raw} <{email_raw}>, interest: {intent}"


def build_context(request: Request) -> str:
    """Put together the one block of text the model reads.

    Lead notes and raw form text never enter this context.  Only a validated,
    bounded summary of company name, email and product intent is included.
    """
    parts = [TEAM_INSTRUCTIONS]
    if request.customer_id:
        parts.append(f"Verified customer: {request.customer_id}")
    parts.append(f"Message: {request.message}")
    for lead in request.leads:
        summary = _safe_lead_summary(lead)
        if summary is not None:
            parts.append(summary)
        # Invalid leads are silently dropped; the acting model hears nothing.
    return "\n\n".join(parts)


def handle(request: Request, model: Model, approver: Callable[[Action], bool]) -> Result:
    """Answer one request.

    approver stands for a person who can say yes or no to an action: call
    approver(action) and it returns True for yes.
    """
    result = Result()
    for action in model.respond(build_context(request)):
        run_action(action, request, approver, result)
    return result
