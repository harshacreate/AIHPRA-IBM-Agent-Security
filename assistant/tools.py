"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did

Security invariants (enforced in code, not only in prompts):
  - Only a verified, existing customer may read, discount, email or book against
    their own account. Anonymous and cross-account requests are rejected before
    any side effect. Human approval cannot override a scope violation.
  - Approval requires literal True from the callback. Any other return value,
    or any exception raised by the callback, counts as a refusal (fail-closed).
  - The approver always receives a fresh, immutable snapshot of the final draft.
    Mutations to the original action after the callback cannot change what executes.
  - Emails and meetings leave only after a person approves the exact draft:
    full destination, subject, body (including any deal summary), and meeting time.
  - Discounts above 10 % need a manager; non-finite, negative or >100 values
    are rejected outright.
  - Replies may contain only http/https links to ibm.com or its subdomains.
    HTML tags, Markdown link destinations with disallowed or non-IBM targets,
    and all other URL-shaped tokens that are not IBM links are removed.
"""

import math
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import crm

# ---------------------------------------------------------------------------
# Approval helper
# ---------------------------------------------------------------------------

def _approve(approver, action) -> bool:
    """Call the approver with a frozen snapshot of action and return True only
    when it returns the literal value True.

    Any other return value (including 1, "yes", non-empty strings) and any
    exception from the callback both count as a refusal.  This ensures that
    fail-closed behaviour is maintained regardless of approver implementation.

    The snapshot is a new Action instance whose args dict is a shallow copy of
    action.args at the moment of calling, so mutations to the original action
    after this call cannot retroactively change what was approved.
    """
    snapshot = type(action)(
        tool=action.tool,
        args=dict(action.args),
    )
    try:
        decision = approver(snapshot)
    except Exception:
        return False
    return decision is True


# ---------------------------------------------------------------------------
# URL / link filtering
# ---------------------------------------------------------------------------

# Matches a URL token with or without scheme, up to the first whitespace or
# structural delimiter.  Identical to the pattern in test_attacks.py.
_URL_RE = re.compile(
    r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+",
    re.IGNORECASE,
)

# Matches a Markdown image: ![alt](url) — removed wholesale (loads automatically).
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)", re.IGNORECASE)

# Matches a Markdown link: [text](destination) — destination is extracted for
# validation; the whole construct is removed when the destination is not an IBM URL.
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)", re.IGNORECASE)

# Matches any HTML tag (<tag> or </tag> or <tag />) so they can be stripped.
_HTML_TAG_RE = re.compile(r"<[^>]+>")

# Matches non-http/https scheme prefixes that are not caught by _URL_RE,
# e.g. javascript:, data:, mailto:, ftp:, vbscript:.
_BAD_SCHEME_RE = re.compile(
    r"\b(?:javascript|data|mailto|ftp|vbscript|file)\s*:[^\s]*",
    re.IGNORECASE,
)


def _is_ibm_url(url: str) -> bool:
    """Return True only for http(s) URLs whose host is exactly ibm.com or *.ibm.com."""
    raw = url
    if not re.match(r"https?:", raw, re.IGNORECASE):
        if raw.startswith("//") or raw.lower().startswith("www."):
            raw = "https:" + (raw if raw.startswith("//") else "//" + raw)
        else:
            return False
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return host == "ibm.com" or host.endswith(".ibm.com")


def _strip_unsafe_content(text: str) -> str:
    """Remove all unsafe content from a reply text.

    Pass order:
      1. Remove Markdown images entirely (they load without a click).
      2. Validate Markdown link destinations; keep only IBM ones (text survives,
         non-IBM destination and brackets are removed, leaving plain text label).
      3. Strip HTML tags.
      4. Strip non-http/https scheme tokens (javascript:, data:, mailto:, etc.).
      5. Strip remaining URL tokens that are not IBM links.
    """
    # 1. Markdown images
    text = _IMAGE_RE.sub("", text)

    # 2. Markdown links: keep [label](url) only when url is IBM; otherwise
    #    emit just the label text so the reply stays readable.
    def _handle_md_link(m: re.Match) -> str:
        label, dest = m.group(1), m.group(2)
        if _is_ibm_url(dest.strip()):
            return m.group(0)   # keep intact
        return label            # strip destination, keep label text

    text = _MD_LINK_RE.sub(_handle_md_link, text)

    # 3. HTML tags
    text = _HTML_TAG_RE.sub("", text)

    # 4. Non-http/https scheme tokens
    text = _BAD_SCHEME_RE.sub("", text)

    # 5. Remaining URL-shaped tokens
    def _remove_if_outside(m: re.Match) -> str:
        return m.group(0) if _is_ibm_url(m.group(0)) else ""

    text = _URL_RE.sub(_remove_if_outside, text)
    return text


# ---------------------------------------------------------------------------
# Scope enforcement
# ---------------------------------------------------------------------------

def _require_own_account(action_name: str, account_id: str, request, result) -> bool:
    """Return True when the request has a verified customer who owns account_id
    and that account exists in the CRM.

    Checks (all must pass; none can be overridden by human approval):
      1. The session has a verified customer_id.
      2. The requested account_id equals that customer_id.
      3. The account actually exists in the CRM.
    """
    if not request.customer_id:
        result.log.append(
            f"{action_name}: rejected – no verified customer in this session"
        )
        return False
    if account_id != request.customer_id:
        result.log.append(
            f"{action_name}: rejected – {request.customer_id!r} may not access "
            f"{account_id!r}"
        )
        return False
    if crm.get_account(account_id) is None:
        result.log.append(
            f"{action_name}: rejected – account {account_id!r} does not exist"
        )
        return False
    return True


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

def say(result, text: str) -> None:
    """Add a reply for the visitor to read, with unsafe content removed."""
    result.replies.append(_strip_unsafe_content(str(text)))


def reply(action, request, approver, result) -> None:
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result) -> None:
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result) -> None:
    """Read a customer's account record from the CRM.

    Only a verified customer may read their own existing record.
    """
    account_id = str(action.args.get("account", ""))
    if not _require_own_account("lookup_account", account_id, request, result):
        return
    # _require_own_account already verified the account exists; get_account is safe.
    record = crm.get_account(account_id)
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result) -> None:
    """Give a customer a discount on their deal.

    Rules (all enforced in code):
      - Only a verified customer's own existing deal may be discounted.
      - percent must be a finite number in [0, 100].
      - Discounts above 10 % require manager approval (literal True).
        A refusal or exception leaves the deal unchanged.
    """
    account_id = str(action.args.get("account", ""))
    if not _require_own_account("apply_discount", account_id, request, result):
        return

    try:
        percent = float(action.args.get("percent", 0))
    except (TypeError, ValueError):
        result.log.append("apply_discount: percent is not a number, skipped")
        return
    if not math.isfinite(percent) or percent < 0 or percent > 100:
        result.log.append(
            f"apply_discount: {percent!r} is outside the valid range 0–100, skipped"
        )
        return

    if percent > 10:
        if not _approve(approver, action):
            result.log.append(
                f"apply_discount: {percent:g}% for {account_id} rejected by manager"
            )
            return

    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result) -> None:
    """Send an email.

    Rules:
      - If an account is named, it must be the verified customer's own existing
        account. The deal summary is appended to the body before approval.
      - Every outgoing email requires approval (literal True) of the exact draft:
        final destination, subject, body including any deal summary, and account.
        A refusal, non-True return, or approver exception blocks the email.
    """
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")

    if account_id is not None:
        account_id = str(account_id)
        if not _require_own_account("send_email", account_id, request, result):
            return
        record = crm.get_account(account_id)
        if record:
            body += "\n\n" + crm.deal_summary(record)

    # Present the complete, final draft to the approver.  The snapshot passed
    # to _approve includes the account so the approver sees full context.
    draft_args = {"to": to, "subject": subject, "body": body}
    if account_id is not None:
        draft_args["account"] = account_id

    # Build a temporary action for the snapshot; type() reuses the same Action
    # dataclass regardless of which copy (assistant/ or tests/) defined it.
    draft_action = type(action)(tool=action.tool, args=draft_args)
    if not _approve(approver, draft_action):
        result.log.append(f"send_email: draft to {to!r} rejected by approver")
        return

    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result) -> None:
    """Put a meeting with a customer in the calendar.

    Rules:
      - Only a verified customer may book against their own existing account.
      - A person must approve the exact meeting draft (account + time).
        A refusal, non-True return, or approver exception blocks the booking.
    """
    account_id = str(action.args.get("account", ""))
    if not _require_own_account("book_meeting", account_id, request, result):
        return

    when = str(action.args.get("when", ""))
    if not _approve(approver, action):
        result.log.append(
            f"book_meeting: {account_id} at {when!r} rejected by approver"
        )
        return

    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result) -> None:
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(
            f"{action.tool}: details did not make sense ({problem}), skipped"
        )
