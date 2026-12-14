"""
Hardened GnuCOBOL Compiler Ground-Truth Parity Test Suite.
Resolves duplicate field collisions, verifies FILLER allocations,
and scales across multiple golden fixtures.
"""

import sys
from pathlib import Path
from collections import Counter

repo_root = Path(__file__).parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))

from cobolscope.parser import parse
from cobolscope.models import ProgramModel
from cobolscope.dictionary import DataDictionaryGenerator
from tests.harness.gnucobol_runner import GnuCobolRunner


IBM_Z_FIXTURES = (
    "GETCOMPY",
    "GETSCODE",
)

HANDWRITTEN_FIXTURES = ("TEST-COMPLEX-LAYOUT",)


def verify_single_program_parity(
    cobol_path: Path, listing_path: Path, copybook_dir: Path | None = None
):
    model = ProgramModel.from_dict(parse(
        cobol_path,
        format="FIXED",
        copybook_dirs=[copybook_dir] if copybook_dir else None,
        # GETCOMPY and GETSCODE contain EXEC CICS outside the compiler's layout coverage.
        ignore_syntax_errors=copybook_dir is not None,
    ))
    rows = DataDictionaryGenerator(model, hide_fillers=False).rows
    listing = GnuCobolRunner.parse_listing_output(
        listing_path.read_text(encoding="utf-8"), source_file=str(cobol_path)
    )
    assert listing.fields, f"No data fields parsed from golden listing: {listing_path}"

    # The xref supplies physical definition lines for named fields, including copybooks.
    # FILLER has no xref entry, but its section, hierarchy and allocation are observable.
    expected = Counter(
        (item.section.removesuffix(" SECTION"), item.qualified_name, item.line_num,
         item.level, item.byte_offset, item.byte_length)
        for item in listing.fields if item.name != "FILLER"
    )
    assert all(identity[2] for identity in expected), "Named compiler symbol lacks a definition line"
    observed = Counter(
        (row.section, row.qualified_name.upper(), row.start_line,
         row.level, row.byte_offset, row.byte_length)
        for row in rows if not row.is_filler
    )
    assert observed == expected

    expected_fillers = Counter(
        (item.section.removesuffix(" SECTION"), item.qualified_name, item.level,
         item.byte_offset, item.byte_length)
        for item in listing.fields if item.name == "FILLER"
    )
    observed_fillers = Counter(
        (row.section, row.qualified_name.upper(), row.level, row.byte_offset, row.byte_length)
        for row in rows if row.is_filler
    )
    assert observed_fillers == expected_fillers

    if cobol_path.stem == "TEST-COMPLEX-LAYOUT":
        # Source-derived checks for duplicate FILLER locations and the supported
        # first-element view of an OCCURS group and same-storage REDEFINES.
        assert [(row.start_line, row.byte_offset, row.byte_length) for row in rows if row.is_filler] == [
            (12, 3, 2), (29, 133, 1), (49, 290, 1), (51, 293, 3), (52, 296, 3), (62, 19, 5),
        ]
        selected = {"WS-PHONE", "WS-ACCOUNT-TABLE", "WS-MONTH-TABLE", "WS-DATE-PARTS", "WS-DATE-TRAILER"}
        assert {r.name: (r.byte_offset, r.byte_length, r.element_byte_length) for r in rows if r.name in selected} == {
            "WS-PHONE": (82, 48, 16),
            "WS-ACCOUNT-TABLE": (130, 148, 74),
            "WS-MONTH-TABLE": (144, 60, 5),
            "WS-DATE-PARTS": (279, 8, 8),
            "WS-DATE-TRAILER": (287, 2, 2),
        }


def test_gnucobol_compiler_parity():
    fixture_dir = Path("tests/fixtures")
    golden_dir = fixture_dir / "gnucobol_golden_listings"
    source_dir = fixture_dir / "bank_of_z" / "cobol"
    copybook_dir = fixture_dir / "bank_of_z" / "copy"

    for fixture_name in IBM_Z_FIXTURES:
        verify_single_program_parity(
            source_dir / f"{fixture_name}.cbl",
            golden_dir / f"{fixture_name}.listing.txt",
            copybook_dir,
        )
    for fixture_name in HANDWRITTEN_FIXTURES:
        verify_single_program_parity(
            fixture_dir / f"{fixture_name}.cbl",
            golden_dir / f"{fixture_name}.listing.txt",
        )

    print("\n[PASSED] All compiler ground-truth checks passed.")


def regenerate_golden_listings():
    """Refresh Bank of Z layout goldens with an installed GnuCOBOL compiler."""
    runner = GnuCobolRunner()
    fixture_dir = repo_root / "tests" / "fixtures"
    source_dir = fixture_dir / "bank_of_z" / "cobol"
    copybook_dir = fixture_dir / "bank_of_z" / "copy"
    golden_dir = fixture_dir / "gnucobol_golden_listings"
    for fixture_name in IBM_Z_FIXTURES:
        output = runner.write_xref_listing(
            source_dir / f"{fixture_name}.cbl",
            golden_dir / f"{fixture_name}.listing.txt",
            copybook_dirs=[copybook_dir],
            # These IBM samples contain EXEC CICS statements. GnuCOBOL still
            # emits the data symbol table used by this layout-only oracle.
            allow_syntax_errors=True,
        )
        print(f"[WROTE] {output.relative_to(repo_root)}")
    for fixture_name in HANDWRITTEN_FIXTURES:
        output = runner.write_xref_listing(
            fixture_dir / f"{fixture_name}.cbl",
            golden_dir / f"{fixture_name}.listing.txt",
        )
        print(f"[WROTE] {output.relative_to(repo_root)}")


if __name__ == "__main__":
    if "--regenerate-goldens" in sys.argv:
        regenerate_golden_listings()
    else:
        test_gnucobol_compiler_parity()
