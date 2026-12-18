"""Parser tests for zpaqfranz output (no binary required)."""

from __future__ import annotations

from datetime import datetime

from zpaqr.zpaqfranz import has_error, has_warning, parse_entries, parse_versions

# Captured from zpaqfranz v66.5f (`i arch.zpaq`).
I_OUTPUT = """zpaqfranz v66.5f-NOJIT8,SFTP-L4,(2026-12-15)

<<arch.zpaq>>: 
2 versions, 6 files, 5.084 bytes (4.96 KB)
--------------------------------------------------------------------------
<  Ver  > <  date  > < time >  < added > <removed>    <    bytes added   >
--------------------------------------------------------------------------
V00000001 2026-12-18 14:38:11  +00000003 -00000000 ->                2.480
V00000002 2026-12-18 14:38:12  +00000003 -00000000 ->                2.572
--------------------------------------------------------------------------
               5.084                                                 5.052 [5.084]
0.036s (00:00:00,16.00MB,OS REPORT 19.83MB) (all OK)
"""

# Captured from zpaqfranz v66.5f (`l arch.zpaq`).
L_OUTPUT = """zpaqfranz v66.5f-NOJIT8,SFTP-L4,(2026-12-15)

<<arch.zpaq>>: 
2 versions, 6 files, 5.084 bytes (4.96 KB)
Fast list by -lfast (-nolfast to read everything)

   Date      Time    Size Ratio Name
---------- -------- ----- ----- -----
2026-12-18 14:38:12 [  39   dir # src/
2026-12-18 14:38:12    21 >999% # src/a.txt
2026-12-18 14:38:11    12 >999% + src/b.txt
2026-12-18 14:38:12     6 >999% + src/c.txt

                   39 (39.00  B) of 39 (39.00  B) in 4 files shown
                5.084 compressed  Ratio 130.359 <<arch.zpaq>>
0.036s (00:00:00,16.00MB,OS REPORT 19.88MB) (all OK)
"""

WRONG_KEY_OUTPUT = """
<<arch.zpaq>>: 
zpaqfranz error:password incorrect
zpaqfranz error: password incorrect
0.032s (00:00:00,19.41MB) (with errors)
"""

SFTP_UNSUPPORTED_OUTPUT = (
    "Error listing directory: Unsupported protocol (Protocol \"sftp\" not supported)\n"
    "58641! No file found on remote path\n"
)


def test_parse_versions_count_and_fields() -> None:
    versions = parse_versions(I_OUTPUT)
    assert len(versions) == 2
    first = versions[0]
    assert first.number == 1
    assert first.timestamp == datetime(2026, 12, 18, 14, 38, 11)
    assert first.added == 3
    assert first.removed == 0
    assert first.bytes_added == 2480  # dots are thousands separators


def test_parse_entries_marks_directories() -> None:
    entries = parse_entries(L_OUTPUT)
    names = [e.name for e in entries]
    assert names == ["src/", "src/a.txt", "src/b.txt", "src/c.txt"]
    assert entries[0].is_dir
    assert not entries[1].is_dir
    assert entries[1].size == 21
    assert entries[1].flag == "#"
    assert entries[2].flag == "+"


def test_error_and_warning_markers() -> None:
    assert has_error(WRONG_KEY_OUTPUT)
    assert not has_error(L_OUTPUT)
    assert has_warning(SFTP_UNSUPPORTED_OUTPUT)
