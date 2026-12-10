"""A logging filter that masks identifiers in every log record.

Security invariant 5: logs hold masked text only. Application code already logs
masked text, counts and names; this filter is the backstop for anything that
slips through — an exception message from a library, a formatted argument.
It uses the same pattern recognizers as the gateway's masker, with a throwaway
vault, so a log line shows ``<PHONE_1>`` rather than a number.
"""

from __future__ import annotations

import logging

from app.gateway.masking import mask_text
from app.gateway.vault import Vault


class MaskingFilter(logging.Filter):
    """Mask identifiers in a record's final message."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        masked = mask_text(message, Vault(), include_dates=False, include_names=False).text
        if masked != message:
            record.msg = masked
            record.args = None
        return True


def install() -> None:
    """Attach the filter to every handler of the root logger."""
    root = logging.getLogger()
    for handler in root.handlers:
        if not any(isinstance(f, MaskingFilter) for f in handler.filters):
            handler.addFilter(MaskingFilter())
