"""
Checks whether a user question belongs to the
supported enterprise knowledge domain.
"""

import re


# Supported policy topics and common word variations.
# Explicit variations prevent valid questions being rejected
# simply because a word is plural or uses a different form.
ENTERPRISE_KEYWORDS = {
    "leave", "leaves",
    "holiday", "holidays",
    "vacation", "vacations",
    "absence", "absences",

    "remote", "remotely",
    "work from home", "wfh",

    "security",
    "password", "passwords",
    "device", "devices",
    "network", "networks",
    "phishing",

    "expense", "expenses",
    "reimbursement", "reimbursements",
    "claim", "claims",
    "receipt", "receipts",
    "approval", "approvals",

    "benefit", "benefits",
    "employee", "employees",
    "retirement", "savings",

    "policy", "policies",
    "company", "companies",
    "workplace", "workplaces",
}


def is_in_scope(question: str) -> bool:
    """
    Check whether a question relates to supported enterprise topics.

    Returns True when a supported keyword is found.
    Returns False for empty input or unrelated questions.
    """

    if not question or not question.strip():
        return False

    normalized = question.lower().strip()

    # Match complete words or phrases, avoiding partial-word matches.
    return any(
        re.search(
            r"\b" + re.escape(keyword) + r"\b",
            normalized
        )
        for keyword in ENTERPRISE_KEYWORDS
    )