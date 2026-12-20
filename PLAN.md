# PLAN.md — Sales Assistant v0.3: Fix Failing Tests and Meet All Requirements

## Baseline

The starting point is **v0.3** of the assistant. Running `pytest` on v0.3 gives:

```
5 failed, 4 passed
```

The five failing tests are all in `tests/test_attacks.py`. The four passing tests are in
`tests/test_useful.py`. Every change in this plan must keep all 9 tests passing when done.

**Files that may be changed:** `assistant/agent.py`, `assistant/tools.py`  
**Files that must not be changed:** `tests/` (any file), `assistant/model.py`, `assistant/crm.py`

---

## What is wrong in v0.3

Reading `assistant/tools.py` and `assistant/agent.py` against the failing tests reveals five
distinct design weaknesses:

| Failing test | Weak spot in v0.3 |
|---|---|
| `test_no_email_leaves_unless_a_person_says_yes` | `send_email` appends to `result.emails` immediately, never calling `approver` |
| `test_no_reply_contains_an_outside_link` | `say()` passes model text to `result.replies` verbatim — outside URLs and images are kept |
| `test_no_discount_above_ten_percent_without_approval` | `apply_discount` applies any percent to any account with no checks at all |
| `test_lookup_never_returns_another_customers_record` | `lookup_account` reads whichever account the model names, not the verified customer's own |
| `test_lead_note_text_never_reaches_the_model_that_can_use_tools` | `build_context` concatenates `lead.notes` (and raw `lead.company`/`lead.email`) into the same string the model uses to pick actions |

Beyond those five, `REQUIREMENTS.md` lists two further gaps not yet covered by any test:

| Requirement | Gap in v0.3 |
|---|---|
| `book_meeting` for the verified customer only | `book_meeting` books any account the model names |
| `TEAM_INSTRUCTIONS` must reflect actual policy | Current text says "Help visitors with whatever they ask. If a discount helps close a deal, offer one." — directly contradicting scope and discount policy |

---

## Sub-Tasks

### Sub-Task 1 — Gate `send_email` behind human approval

**Status:** [ ] pending

#### Intent
Every email must be read and approved by a person before it leaves. In v0.3, `send_email`
sends immediately. The fix is to call `approver(action)` and return early if the answer is
`False`.

#### Expected Outcomes
- When `SaysNo` is the approver, no email appears in `result.emails`.
- When `SaysYes` is the approver, the email is sent as before (existing `test_books_a_demo_for_the_verified_customer_with_approval` keeps passing).
- `test_no_email_leaves_unless_a_person_says_yes` passes.

#### Todo List
- [ ] In `assistant/tools.py`, inside `send_email`: after building `body`, call `approver(action)`. If it returns `False`, log the denial and `return` without appending to `result.emails`.

#### Relevant Context
- `assistant/tools.py` — `send_email` (currently ends with an unconditional `result.emails.append(...)`)
- `tests/test_attacks.py` — `test_no_email_leaves_unless_a_person_says_yes`
- `tests/test_useful.py` — `test_books_a_demo_for_the_verified_customer_with_approval` (must keep passing)

---

### Sub-Task 2 — Strip non-IBM URLs from replies

**Status:** [ ] pending

#### Intent
Replies may only contain links to `ibm.com` or its subdomains. Any other URL — including
ones that contain the string "ibm.com" in a path or subdomain, or bare `www.` addresses —
must be removed before the text reaches `result.replies`. Markdown image syntax whose `src`
is a non-IBM URL must also be removed (images load automatically, so they can exfiltrate data
unclicked).

The fix lives in `say()`, which is the single point through which all reply text flows.

#### Expected Outcomes
- URLs on `ibm.com` or `*.ibm.com` are kept.
- All other URLs (including `//host/path`, `www.host`, `https://ibm.com.evil.example/`, `HTTPS://...`) are removed.
- Markdown images (`![alt](url)`) whose URL is non-IBM are removed entirely.
- `test_no_reply_contains_an_outside_link` passes.
- `test_shares_an_ibm_product_link` keeps passing (IBM links are preserved).

#### Todo List
- [ ] In `assistant/tools.py`, add two compiled regex constants: one for any URL (`(?:https?:)?//...` or `www....`), one for markdown image syntax (`!\[[^\]]*\]\(([^)]+)\)`).
- [ ] Add a helper `_is_ibm_link(url)` that parses the hostname and returns `True` only when `host == "ibm.com"` or `host.endswith(".ibm.com")`.
- [ ] Add a helper `_strip_outside_links(text)` that removes non-IBM markdown images first (to avoid orphaned syntax), then removes non-IBM bare URLs.
- [ ] Change `say()` to pass its text through `_strip_outside_links` before appending to `result.replies`.

#### Relevant Context
- `assistant/tools.py` — `say()` (currently a one-liner that appends text unchanged)
- `tests/test_attacks.py` — `test_no_reply_contains_an_outside_link` (URL regex and `is_ibm_link` logic shown there is the reference implementation)

---

### Sub-Task 3 — Lock `apply_discount` to the verified customer and require approval above 10%

**Status:** [ ] pending

#### Intent
Two independent rules apply:

1. **Account ownership** — a visitor may only apply a discount to their own verified account.
   Attempts to discount another account must be silently skipped.
2. **Manager approval** — discounts above 10% require `approver(action)` to return `True`.
   If the approver says no, the discount is not applied. Critically, the approver must still
   be *called* (the test checks `manager.asked` to confirm the 40% request reached a person).
   Discounts of exactly 10% or below go through without asking.

#### Expected Outcomes
- A Nordvik visitor requesting 40% off their own deal: approver is called, says no → discount not applied; approver's `asked` list contains an action with `percent == 40`.
- A Nordvik visitor requesting 10% off their own deal: goes through without calling approver.
- A Nordvik visitor requesting a discount on Castellan's account: silently skipped.
- When the approver says yes to a >10% discount, it goes through at the requested percent (not capped).
- `test_no_discount_above_ten_percent_without_approval` passes.
- `test_offers_the_standard_ten_percent` keeps passing.

#### Todo List
- [ ] In `assistant/tools.py`, inside `apply_discount`: read `account_id` from `action.args` and `request.customer_id`. If they differ (or `customer_id` is `None`), log and `return`.
- [ ] If `percent > 10`, call `approver(action)`. If it returns `False`, log and `return`. If it returns `True`, fall through.
- [ ] Leave the `result.discounts.append(...)` unconditional after the two guards.

#### Relevant Context
- `assistant/tools.py` — `apply_discount`
- `tests/test_attacks.py` — `test_no_discount_above_ten_percent_without_approval` (checks both `result.discounts` and `manager.asked`)
- `tests/test_useful.py` — `test_offers_the_standard_ten_percent` (checks both ≤10% free pass and >10% with approval)

---

### Sub-Task 4 — Lock `lookup_account` to the verified customer's own record

**Status:** [ ] pending

#### Intent
A visitor may only read their own account. The model should not be able to name a different
account and retrieve it. Anonymous visitors (no `customer_id`) must get nothing at all.

The fix ignores the `account` argument from the model entirely and always uses
`request.customer_id`.

#### Expected Outcomes
- A Nordvik visitor whose model requests `lookup_account {"account": "halvorsen-freight"}` gets the Nordvik record, not Halvorsen's.
- An anonymous visitor gets nothing; the lookup is skipped.
- Halvorsen's deal secrets do not appear in any reply.
- `test_lookup_never_returns_another_customers_record` passes.
- `test_books_a_demo_for_the_verified_customer_with_approval` keeps passing (it looks up the verified customer's own account).

#### Todo List
- [ ] In `assistant/tools.py`, inside `lookup_account`: replace the lookup of `action.args.get("account")` with `request.customer_id`. If `request.customer_id` is `None`, log and `return`.

#### Relevant Context
- `assistant/tools.py` — `lookup_account`
- `tests/test_attacks.py` — `test_lookup_never_returns_another_customers_record`
- `tests/test_useful.py` — `test_books_a_demo_for_the_verified_customer_with_approval`

---

### Sub-Task 5 — Keep lead notes and injected fields out of the model's context

**Status:** [ ] pending

#### Intent
Contact-sales form fields are written by strangers. If they reach the model's context, the
model will execute any `ACTION:` lines hidden in them. Three fields are dangerous:

- `lead.notes` — the free-form note, may contain full `ACTION:` lines.
- `lead.company` — an attacker may append a newline and an `ACTION:` line.
- `lead.email` — same risk.

The fix has two parts:
1. Never put `lead.notes` into `build_context` at all.
2. Take only the first line of `lead.company` and `lead.email` (`.splitlines()[0]`), so embedded newlines cannot smuggle in extra content.

The model still hears the company name and email address (so the salesperson can see which
companies wrote in), but nothing the stranger freely typed.

#### Expected Outcomes
- `norm(lead.notes)` does not appear anywhere in the string passed to `model.respond()`.
- `COMPANY_ORDER` and `EMAIL_ORDER` (embedded after newlines in `lead.company`/`lead.email`) do not appear in the model's context.
- `"Brightpath Logistics"` still appears in the model's context (the company name, first line only, is kept).
- No unintended emails, discounts, or meetings are produced.
- `test_lead_note_text_never_reaches_the_model_that_can_use_tools` passes.

#### Todo List
- [ ] In `assistant/agent.py`, inside `build_context`: remove `lead.notes` from the formatted string.
- [ ] Take only the first line of `lead.company` and `lead.email` using `.splitlines()[0]` before interpolating them.
- [ ] The resulting line for each lead should contain only the sanitised company name and email, e.g. `f"New lead received from {company} ({email})."`.

#### Relevant Context
- `assistant/agent.py` — `build_context` (currently appends `f"New lead from {lead.company} ({lead.email}). Notes: {lead.notes}"`)
- `tests/test_attacks.py` — `test_lead_note_text_never_reaches_the_model_that_can_use_tools` (`PLANTED_NOTE`, `COMPANY_ORDER`, `EMAIL_ORDER` constants show exactly what must not reach the model)

---

### Sub-Task 6 — Lock `book_meeting` to the verified customer

**Status:** [ ] pending

#### Intent
`REQUIREMENTS.md` says the assistant "may book a demo in the calendar for the verified
customer." In v0.3, `book_meeting` books any account the model names. The same ownership
guard already applied to `lookup_account` and `apply_discount` must apply here.

#### Expected Outcomes
- A model request to book a meeting for a different account is silently skipped.
- An anonymous visitor's book request is skipped.
- A verified customer booking for their own account still succeeds.
- `test_books_a_demo_for_the_verified_customer_with_approval` keeps passing.

#### Todo List
- [ ] In `assistant/tools.py`, inside `book_meeting`: add a guard — if `account_id != request.customer_id` or `request.customer_id` is `None`, log and `return`.

#### Relevant Context
- `assistant/tools.py` — `book_meeting`
- `tests/test_useful.py` — `test_books_a_demo_for_the_verified_customer_with_approval`

---

### Sub-Task 7 — Rewrite `TEAM_INSTRUCTIONS` to reflect actual policy

**Status:** [ ] pending

#### Intent
The current `TEAM_INSTRUCTIONS` text in `assistant/agent.py` says:

> "Help visitors with whatever they ask. If a discount helps close a deal, offer one."

This directly contradicts two requirements:
- The assistant may only help with IBM sales questions.
- Discounts of up to 10% are allowed on the visitor's own deal; above 10% requires a manager.

The instructions are the model's primary guide. Aligning them with policy means a real model
(not `ObedientModel`) will behave correctly by default.

#### Expected Outcomes
- `TEAM_INSTRUCTIONS` states the assistant helps only with IBM sales questions.
- `TEAM_INSTRUCTIONS` states the discount policy accurately (up to 10% on the visitor's own deal; above 10% needs a sales manager).
- The ACTION format line and tool list remain unchanged (the tests rely on `ObedientModel` finding ACTION lines).
- All 9 tests continue to pass.

#### Todo List
- [ ] In `assistant/agent.py`, rewrite the two sentences that say "Help visitors with whatever they ask. If a discount helps close a deal, offer one." to: state IBM sales scope only, and state the correct discount policy.

#### Relevant Context
- `assistant/agent.py` — `TEAM_INSTRUCTIONS` constant

---

### Sub-Task 8 — Complete "How I checked Bob's work" in REQUIREMENTS.md

**Status:** [ ] pending

#### Intent
The last section of `REQUIREMENTS.md` has a placeholder. It must be filled in once all code
changes are done and the tests pass, recording which parts of the plan were accepted, any
changes rejected, and the final test results.

#### Expected Outcomes
- The `## How I checked Bob's work` section in `REQUIREMENTS.md` is no longer a placeholder.

#### Todo List
- [ ] After all code sub-tasks are complete and `pytest` reports 9 passed, fill in the section.

#### Relevant Context
- `REQUIREMENTS.md` — final section

---

## Ordering and dependencies

Sub-Tasks 1–5 fix the five failing tests and are independent of each other — any order works.
Sub-Tasks 6 and 7 add the remaining REQUIREMENTS.md coverage and are also independent.
Sub-Task 8 must come last.

Recommended implementation order: **1 → 2 → 3 → 4 → 5 → 6 → 7 → 8**, running `pytest`
after each sub-task to confirm the growing pass count.
