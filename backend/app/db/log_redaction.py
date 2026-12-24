"""Database library logging: SQLAlchemy and psycopg never write their own text to the log.

Their messages, arguments and tracebacks can carry result rows, server diagnostics, SQL values
and connection details, from more loggers and call sites than can be listed. One filter therefore
covers every logger under both libraries: records below WARNING are dropped, and the rest keep
only the logger name, the level and the exception class.
"""

import logging
import sys
import warnings

from sqlalchemy.exc import SAWarning

_LIBRARIES = frozenset({"sqlalchemy", "psycopg"})
MESSAGE = "Database library message withheld (exception: %s)"
# SQLAlchemy also raises this one as a Python warning, with the connection in the text.
_UNRETURNED = "garbage collector is trying to clean up non-checked-in connection"


class _WithholdDatabaseText(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.WARNING:
            return False
        args = record.args if isinstance(record.args, tuple) else ()
        exc = (
            (record.exc_info[1] if record.exc_info else None)
            or next((a for a in args if isinstance(a, BaseException)), None)
            or sys.exc_info()[1]
        )
        record.msg = MESSAGE
        record.args = ("none" if exc is None else type(exc).__name__,)
        record.exc_info = record.exc_text = record.stack_info = None
        return True


_filter = _WithholdDatabaseText()


def _cover(logger: logging.Logger) -> None:
    if logger.name.split(".", 1)[0] in _LIBRARIES:
        logger.addFilter(_filter)  # adding the same filter again is a no-op


def install() -> None:
    """Cover the existing loggers, and each one created later (filters are not inherited)."""
    base = logging.getLoggerClass()

    class _CoveredLogger(base):  # type: ignore[misc, valid-type]
        def __init__(self, name: str, level: int = logging.NOTSET) -> None:
            super().__init__(name, level)
            _cover(self)

    logging.setLoggerClass(_CoveredLogger)
    for logger in list(logging.root.manager.loggerDict.values()):
        if isinstance(logger, logging.Logger):
            _cover(logger)
    warnings.filterwarnings("ignore", message=f".*{_UNRETURNED}", category=SAWarning)


install()
