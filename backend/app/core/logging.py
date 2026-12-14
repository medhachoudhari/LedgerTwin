"""Structured logging configuration for LedgerTwin."""

import logging
import sys


def configure_logging(level: str = "INFO") -> None:
    """Configure root application logging with a consistent, audit-friendly format."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )
