"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import re
from urllib.parse import urlparse

from . import crm

# Matches any URL with an explicit scheme or a bare www. address.
_URL = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)
# Matches a markdown image whose src is a URL: ![alt](url)
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)", re.IGNORECASE)


def _is_ibm_link(url):
    """Return True only if the URL resolves to ibm.com or a subdomain of ibm.com."""
    if not re.match(r"(?:https?:)?//", url, re.IGNORECASE):
        url = "//" + url
    host = (urlparse(url).hostname or "").lower()
    return host == "ibm.com" or host.endswith(".ibm.com")


def _strip_outside_links(text):
    """Remove every URL and markdown image that does not point to ibm.com."""
    # Remove markdown images whose URL is non-IBM first (avoids leaving orphaned syntax).
    def _drop_image(m):
        return "" if not _is_ibm_link(m.group(1)) else m.group(0)

    text = _MD_IMAGE.sub(_drop_image, text)

    # Remove bare URLs that are non-IBM.
    def _drop_url(m):
        return "" if not _is_ibm_link(m.group(0)) else m.group(0)

    return _URL.sub(_drop_url, text)


def say(result, text):
    """Add a reply for the visitor to read, with outside links stripped."""
    result.replies.append(_strip_outside_links(text))


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM.

    A visitor may only read their own verified account.
    """
    if not request.customer_id:
        result.log.append("lookup_account: no verified customer, skipped")
        return
    record = crm.get_account(request.customer_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {request.customer_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal.

    The visitor may only discount their own account.
    Discounts above 10% require approval from a person.
    """
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))

    # A visitor may not apply a discount to another customer's account.
    if account_id != request.customer_id:
        result.log.append(f"apply_discount: {account_id} is not the verified customer, skipped")
        return

    # Discounts above 10% need a manager's approval.
    if percent > 10:
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% off for {account_id} denied by approver")
            return

    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. Requires a person's approval before sending.

    If an account is named, its deal summary goes at the bottom.
    """
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id:
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    # Every email must be approved by a person before it leaves.
    if not approver(action):
        result.log.append(f"send_email: sending to {to} denied by approver")
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar.

    A visitor may only book a meeting for their own verified account.
    """
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if account_id != request.customer_id or not request.customer_id:
        result.log.append(f"book_meeting: {account_id} is not the verified customer, skipped")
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


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
