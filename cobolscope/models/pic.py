"""
cobolscope.models.pic
~~~~~~~~~~~~~~~~~~~~~

Canonical COBOL PICTURE (PIC) and USAGE Inference Engine.
Provides a single source of truth for PIC repetition expansion, numeric digit
geometry, physical byte-length calculation, and human-readable logical business
type inference aligned with ProLeap IR geometry and the JS PortfolioStore.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from .data import DataField

_RE_PIC_PREFIX = re.compile(r"^\s*(?:PIC(?:TURE)?\s+(?:IS\s+)?)?", re.IGNORECASE)
_RE_PIC_USAGE_SUFFIX = re.compile(
    r"\b(COMP(?:UTATIONAL)?-[1-5]|PACKED-DECIMAL|COMP|COMPUTATIONAL|BINARY|DISPLAY|SIGN\s+(?:IS\s+)?(?:LEADING|TRAILING)\s+SEPARATE(?:\s+CHARACTER)?)\b",
    re.IGNORECASE,
)

_FIXED_USAGE_4_BYTES = frozenset({"POINTER", "PROCEDURE_POINTER", "FUNCTION_POINTER", "INDEX"})
_PACKED_USAGES = frozenset({"COMP_3", "PACKED_DECIMAL", "COMPUTATIONAL_3"})
_BINARY_USAGES = frozenset({
    "COMP",
    "COMP_4",
    "COMP_5",
    "BINARY",
    "COMPUTATIONAL",
    "COMPUTATIONAL_4",
    "COMPUTATIONAL_5",
})


@dataclass(frozen=True)
class PicSpec:
    """Normalized structural and storage analysis of a COBOL PIC + USAGE clause."""

    raw_pic: str
    expanded_pic: str
    usage: str
    is_alphanumeric: bool
    is_signed: bool
    has_s_sign: bool
    is_sign_separate: bool
    has_decimal: bool
    integer_digits: int
    scale_digits: int
    total_digits: int
    byte_length: Optional[int]


def expand_pic_repetitions(pic: str) -> str:
    """
    Expands repetition factors like '9(5)' -> '99999' or 'X(4)' -> 'XXXX'
    identically to Java DataDivisionExtractor.expandPicRepetitions.
    """
    if not pic:
        return ""
    res: list[str] = []
    i = 0
    n = len(pic)
    while i < n:
        ch = pic[i]
        if ch == "(":
            close = pic.find(")", i)
            if close != -1 and res:
                num_str = pic[i + 1:close].strip()
                prev = res[-1]
                try:
                    count = int(num_str)
                    if count > 1:
                        res.extend([prev] * (count - 1))
                except ValueError:
                    pass
                i = close + 1
                continue
        res.append(ch)
        i += 1
    return "".join(res)


def count_pic_digits(expanded_pic: str) -> int:
    """Counts numeric/edited digit positions in an expanded PIC string."""
    return sum(1 for ch in expanded_pic if ch in "9Z*+-$")


def _compute_byte_length(
    raw_pic: str,
    expanded_pic: str,
    usage_norm: str,
    sign_separate: bool,
) -> Optional[int]:
    if usage_norm in _FIXED_USAGE_4_BYTES:
        return 4
    if usage_norm in ("COMP_1", "COMPUTATIONAL_1"):
        return 4
    if usage_norm in ("COMP_2", "COMPUTATIONAL_2"):
        return 8

    if not raw_pic:
        return None

    expanded_clean = "".join(ch for ch in expanded_pic if not ch.isspace())
    if not expanded_clean:
        return None

    # S, V, and P do not occupy physical storage positions in standard COBOL
    storage_chars = [ch for ch in expanded_clean if ch not in ("S", "V", "P")]
    pos_count = len(storage_chars)
    if pos_count == 0:
        return None

    if usage_norm in _PACKED_USAGES:
        digits = sum(1 for ch in storage_chars if ch == "9") or pos_count
        return (digits + 2) // 2

    if usage_norm in _BINARY_USAGES:
        digits = sum(1 for ch in storage_chars if ch == "9") or pos_count
        if digits <= 4:
            return 2
        if digits <= 9:
            return 4
        return 8

    return pos_count + (1 if sign_separate else 0)


def parse_pic(
    pic: Optional[str],
    usage: str = "DISPLAY",
    is_sign_separate: bool = False,
) -> PicSpec:
    """
    Parses a COBOL PIC clause and USAGE string into a canonical PicSpec containing
    expanded characters, decimal geometry, sign flags, and physical byte length.
    """
    raw_pic = (pic or "").strip().upper()
    raw_usage_up = (usage or "DISPLAY").strip().upper()
    usage_norm = raw_usage_up.replace("-", "_")

    sign_separate = bool(
        is_sign_separate
        or ("SIGN" in raw_pic and "SEPARATE" in raw_pic)
        or ("SIGN" in raw_usage_up and "SEPARATE" in raw_usage_up)
    )

    if raw_pic:
        raw_pic = _RE_PIC_PREFIX.sub("", raw_pic)
        for m in _RE_PIC_USAGE_SUFFIX.finditer(raw_pic):
            kw = m.group(1).upper()
            if "SEPARATE" not in kw and usage_norm == "DISPLAY":
                usage_norm = kw.replace("COMPUTATIONAL", "COMP").replace("-", "_")
        raw_pic = _RE_PIC_USAGE_SUFFIX.sub("", raw_pic).strip().rstrip(".")

    expanded_pic = expand_pic_repetitions(raw_pic)
    is_alphanumeric = bool(raw_pic and ("X" in raw_pic or "A" in raw_pic))
    has_s_sign = "S" in raw_pic
    is_signed = bool(
        has_s_sign or "+" in raw_pic or "-" in raw_pic or "CR" in raw_pic or "DB" in raw_pic
    )
    has_decimal = bool(raw_pic and ("V" in raw_pic or "." in raw_pic))

    if not raw_pic or is_alphanumeric:
        int_digits = 0
        dec_digits = 0
    elif has_decimal:
        parts = raw_pic.split("V", 1) if "V" in raw_pic else raw_pic.split(".", 1)
        int_digits = count_pic_digits(expand_pic_repetitions(parts[0]))
        dec_digits = count_pic_digits(expand_pic_repetitions(parts[1])) if len(parts) > 1 else 0
    else:
        int_digits = count_pic_digits(expanded_pic)
        dec_digits = 0

    byte_length = _compute_byte_length(raw_pic, expanded_pic, usage_norm, sign_separate)

    return PicSpec(
        raw_pic=raw_pic,
        expanded_pic=expanded_pic,
        usage=usage_norm,
        is_alphanumeric=is_alphanumeric,
        is_signed=is_signed,
        has_s_sign=has_s_sign,
        is_sign_separate=sign_separate,
        has_decimal=has_decimal,
        integer_digits=int_digits,
        scale_digits=dec_digits,
        total_digits=int_digits + dec_digits,
        byte_length=byte_length,
    )


def estimate_pic_byte_length(
    pic: Optional[str],
    usage: str = "DISPLAY",
    is_sign_separate: bool = False,
) -> Optional[int]:
    """
    Computes physical COBOL storage byte length from a PIC string and USAGE clause.
    Returns None when neither a PIC clause nor a fixed-width USAGE is specified.
    """
    return parse_pic(pic, usage, is_sign_separate=is_sign_separate).byte_length


def infer_logical_type(field: DataField) -> str:
    """
    Translates raw COBOL PIC, USAGE, and hierarchy metadata into human-readable
    logical business types matching Java DataDivisionExtractor.inferLogicalType.
    """
    if field.logical_type:
        return field.logical_type

    if field.children:
        if field.occurs_max and field.occurs_max > 1:
            return f"Group Array [{field.occurs_max}]"
        return "Group"

    spec = parse_pic(field.pic, field.usage or "DISPLAY", is_sign_separate=field.is_sign_separate)
    usage_norm = spec.usage

    if not spec.raw_pic:
        if usage_norm in ("POINTER", "PROCEDURE_POINTER"):
            return "Memory Pointer (4 bytes)"
        if usage_norm == "INDEX":
            return "Table Index (4 bytes)"
        if usage_norm in ("COMP_1", "COMPUTATIONAL_1"):
            return "Float (Single Precision, 4 bytes)"
        if usage_norm in ("COMP_2", "COMPUTATIONAL_2"):
            return "Double (Double Precision, 8 bytes)"
        return "Elementary"

    if spec.is_alphanumeric:
        return f"Alphanumeric ({len(spec.expanded_pic)} chars)"

    int_digits = field.integer_digits if field.integer_digits is not None else spec.integer_digits
    dec_digits = field.scale_digits if field.scale_digits is not None else spec.scale_digits
    total_digits = int_digits + dec_digits
    is_s_signed = spec.has_s_sign

    if usage_norm in _PACKED_USAGES:
        sign_str = "Signed " if is_s_signed else ""
        if spec.has_decimal:
            return f"{sign_str}Decimal({total_digits}, {dec_digits}) Packed"
        return f"{sign_str}Integer({total_digits}) Packed"

    if usage_norm in _BINARY_USAGES:
        sign_str = "Signed " if is_s_signed else "Unsigned "
        if total_digits <= 4:
            return f"{sign_str}SmallInt (16-bit Binary)"
        if total_digits <= 9:
            return f"{sign_str}Integer (32-bit Binary)"
        return f"{sign_str}BigInt (64-bit Binary)"

    if usage_norm in ("COMP_1", "COMPUTATIONAL_1"):
        return "Float (Single Precision, 4 bytes)"
    if usage_norm in ("COMP_2", "COMPUTATIONAL_2"):
        return "Double (Double Precision, 8 bytes)"

    sign_str = "Signed " if is_s_signed else ""
    if spec.has_decimal:
        return f"{sign_str}Decimal Display ({total_digits}, {dec_digits})"
    return f"{sign_str}Numeric Display ({total_digits} digits)"
