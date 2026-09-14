import logging
import sys

from ..config import LOG_LEVEL

_CONFIGURED = False


def _configure_root():
    global _CONFIGURED

    if _CONFIGURED:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s %(extra_fields)s",
            datefmt="%H:%M:%S",
        )
    )

    root = logging.getLogger("guc_friend")
    root.setLevel(getattr(logging, LOG_LEVEL.upper(), logging.INFO))
    root.addHandler(handler)
    root.propagate = False

    _CONFIGURED = True


class _ExtraFieldsAdapter(logging.LoggerAdapter):
    """
    Lets call sites pass extra={...} freely (chat_id, latency_ms, etc.)
    without every log line needing a matching custom Formatter field.
    Renders extras as a compact key=value tail instead.
    """

    def process(self, msg, kwargs):
        extra = kwargs.pop("extra", None)

        if extra:
            rendered = " ".join(f"{key}={value}" for key, value in extra.items())
            kwargs["extra"] = {"extra_fields": f"[{rendered}]"}
        else:
            kwargs["extra"] = {"extra_fields": ""}

        return msg, kwargs


def get_logger(name: str):
    """
    Development-friendly structured logging. Not a metrics/tracing
    platform -- just readable console output with consistent fields
    (chat_id, latency_ms, etc.) instead of scattered print() calls.
    """

    _configure_root()

    return _ExtraFieldsAdapter(
        logging.getLogger(f"guc_friend.{name}"),
        {},
    )
