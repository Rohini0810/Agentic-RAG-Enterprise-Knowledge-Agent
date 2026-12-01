"""
Checks whether a user question belongs to the
supported enterprise knowledge domain.
"""

import re


# Topics supported by the enterprise knowledge base.
ENTERPRISE_KEYWORDS = {
    "leave",
    "leaves",
    "holiday",
    "vacation",
    "absence",
    "remote",
    "work from home",
    "wfh",
    "security",
    "password",
    "device",
    "network",
    "expense",
    "reimbursement",
    "claim",
    "approval",
    "benefit",
    "insurance",
    "employee",
    "policy",
    "company",
    "workplace",
}


def is_in_scope(question: str) -> bool:
    """
    Check whether a question relates to supported
    enterprise topics.

    Returns:
        True: Question matches a supported keyword.
        False: Question is empty or outside the supported domain.
    """

    if not question or not question.strip():
        return False

    normalized = question.lower().strip()

    return any(
        re.search(
            r"\b" + re.escape(keyword) + r"\b",
            normalized
        )
        for keyword in ENTERPRISE_KEYWORDS
    )