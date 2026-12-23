"""Auth helpers.

Auth is API-key only (see the `auth_gate` middleware in app/main.py): the mobile
app authenticates with a shared `X-API-Key`. There is no per-user login — a field
is tagged with the farmer's mobile number at creation time (unverified), and the
app scopes a farmer's fields by passing that number.
"""

from __future__ import annotations

import re
from typing import Optional


def normalize_phone(raw: str) -> Optional[str]:
    """Canonicalise a phone number so the same farmer's number always maps to
    the same key, however it's typed. Digits only; a national trunk 0 is
    dropped and a bare 10-digit number is assumed Indian (+91). Returns the
    canonical string, or None if it doesn't look like a phone number.

    e.g. '9876543210', '098765 43210', '+91 98765-43210' -> '919876543210'.
    """
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]               # drop national trunk 0
    if len(digits) == 10:
        digits = "91" + digits            # default to India
    if 11 <= len(digits) <= 15:
        return digits
    return None
