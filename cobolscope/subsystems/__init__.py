"""
cobolscope.subsystems
~~~~~~~~~~~~~~~~~~~~~

Deep semantic subsystem extractors for mainframe databases (DB2 and Adabas).
"""

from .adabas import extract_adabas_semantics
from .db2 import extract_db2_semantics

__all__ = [
    "extract_adabas_semantics",
    "extract_db2_semantics",
]
