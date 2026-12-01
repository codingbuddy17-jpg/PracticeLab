"""
One look for every workbook this application produces.

Seven writers grew independently and three header colours came with them:
#4F46E5 on the assessment and auditor exports, #1E3A5F on two more, and
#1F3864 on the answer-key templates — the last two being near-identical navies
that differ by a digit, which is drift rather than choice. One export had no
formatting at all.

The palette here is the one the Word handover documents use, so a workbook and
a document from this application look like they came from the same place.

Use `header_row` on the row that holds the column names and `fit_columns`
before saving. Both are safe to call twice.
"""
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# The house palette. NAVY and ACCENT are lifted from docs/_spec_docx_build.js
# so the two families of deliverable match.
NAVY = "1F3864"
ACCENT = "2E75B6"
GREY = "595959"
INPUT_YELLOW = "FFFDE7"

HEADER_FILL = PatternFill("solid", fgColor=NAVY)
SECTION_FILL = PatternFill("solid", fgColor=ACCENT)
INPUT_FILL = PatternFill("solid", fgColor=INPUT_YELLOW)

WHITE_FONT = Font(color="FFFFFF", bold=True, size=10)
DARK_FONT = Font(bold=True, size=10)

THIN = Side(style="thin", color="D9D9D9")
CELL_BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

# Semantic cell fills. These are NOT drift — a passing row and a failing row
# should not look alike — so they stay distinct from the header palette.
PASS_FILL = PatternFill("solid", fgColor="ECFDF5")
FAIL_FILL = PatternFill("solid", fgColor="FFF1F2")
PASS_FONT = Font(color="166534", bold=True, size=10)
FAIL_FONT = Font(color="991B1B", bold=True, size=10)
# A review line that is neither right nor wrong: coded but not in the key, or
# present on both sides with a detail that differs (POA, modifier, a count).
# Distinct from FAIL on purpose — an extra code and a missed one are different
# coaching conversations. INFO reuses the palette's existing blue.
EXTRA_FILL = PatternFill("solid", fgColor="FFF7ED")
EXTRA_FONT = Font(color="9A3412", bold=True, size=10)
DIFFER_FILL = PatternFill("solid", fgColor="FFFBEB")
DIFFER_FONT = Font(color="92400E", bold=True, size=10)
INFO_FILL = PatternFill("solid", fgColor="DBEAFE")
INFO_FONT = Font(color="1E40AF", bold=True, size=10)


def header_row(ws, row: int = 1, *, fill=None, freeze: bool = True,
               autofilter: bool = True) -> None:
    """
    Style one row as the column headings, and make it behave like one.

    Freezing matters more than the colour: a heading that scrolls away leaves a
    reader counting columns to work out what they are looking at, and every
    export here is long enough for that to happen. The filter is what makes a
    workbook usable rather than merely readable.
    """
    fill = fill or HEADER_FILL
    last_col = ws.max_column
    if not last_col:
        return
    for col in range(1, last_col + 1):
        c = ws.cell(row=row, column=col)
        c.fill = fill
        c.font = WHITE_FONT
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)
    ws.row_dimensions[row].height = 26
    if freeze:
        ws.freeze_panes = ws.cell(row=row + 1, column=1)
    if autofilter and ws.max_row > row:
        ws.auto_filter.ref = "A%d:%s%d" % (
            row, get_column_letter(last_col), ws.max_row)


def fit_columns(ws, *, minimum: int = 10, maximum: int = 52) -> None:
    """
    Width from the content, bounded at both ends.

    Unbounded, one long rationale or a pasted note makes a column wider than
    the screen and pushes everything else out of view — which is how a
    perfectly correct export becomes unreadable.
    """
    for col in range(1, ws.max_column + 1):
        longest = 0
        for cell in ws[get_column_letter(col)]:
            v = cell.value
            if v is None:
                continue
            longest = max(longest, max(len(s) for s in str(v).split("\n")))
        ws.column_dimensions[get_column_letter(col)].width = max(
            minimum, min(maximum, longest + 2))


def finish(ws, *, header: int = 1, **kw) -> None:
    """Both, in the order they need to happen. The usual call."""
    fit_columns(ws)
    header_row(ws, header, **kw)


# ── The standard sheet ────────────────────────────────────────────────────────
#
# One layout for every sheet that holds rows (2026-12 standardisation, after a
# side-by-side of all 18 exports): a title on row 1, one line on how to read it
# on row 2, the column headings on row 3 — frozen and filtered — and data from
# row 4. The auditor exports already worked this way and were the clearer for
# it: the note is where "NA means nothing of that kind existed" and "points out
# of the configured weight" get said, inside the file that needs saying it.
# Sheet names use spaces, never underscores; column names are plain words.

TITLE_FONT = Font(bold=True, size=12, color=NAVY)
NOTE_FONT = Font(italic=True, size=9, color=GREY)


def na(value):
    """None means the thing never existed: say NA, never imply a zero."""
    return "NA" if value is None else value


def standard_sheet(wb, name: str, title: str, note: str, headers: list, rows: list):
    """Build one sheet in the house layout and return it."""
    ws = wb.create_sheet(name[:31])
    ws.cell(row=1, column=1, value=title).font = TITLE_FONT
    if note:
        ws.cell(row=2, column=1, value=note).font = NOTE_FONT
    for c, h in enumerate(headers, start=1):
        ws.cell(row=3, column=c, value=h)
    for r, row in enumerate(rows, start=4):
        for c, v in enumerate(row, start=1):
            ws.cell(row=r, column=c, value=v).border = CELL_BORDER
    fit_columns(ws)
    # The title and note are long single cells; they must not widen column A.
    longest_a = max([len(str(h)) for h in headers[:1]] +
                    [len(str(row[0])) for row in rows if row] + [10])
    ws.column_dimensions["A"].width = min(52, longest_a + 2)
    header_row(ws, 3)
    return ws


def retitle(wb, titles: dict) -> None:
    """
    Bring an already-built workbook into the standard layout: insert a title
    and a note above each sheet's row-1 headings, then move the frozen pane and
    the filter down with them, and add a filter where a row sheet had none.

    For the exports built cell by cell (grids with their own colouring), where
    rebuilding each through standard_sheet would risk the colouring. `titles`
    maps sheet name -> (title, note); sheets not named are left as they are.
    """
    from openpyxl.utils.cell import coordinate_from_string, range_boundaries
    for ws in wb.worksheets:
        if ws.title not in titles:
            continue
        title, note = titles[ws.title]
        freeze = ws.freeze_panes
        filt = ws.auto_filter.ref
        ws.insert_rows(1, 2)
        ws.cell(row=1, column=1, value=title).font = TITLE_FONT
        if note:
            ws.cell(row=2, column=1, value=note).font = NOTE_FONT
        if freeze:
            col, row = coordinate_from_string(freeze)
            ws.freeze_panes = f"{col}{row + 2}"
        else:
            ws.freeze_panes = "A4"
        last = get_column_letter(ws.max_column)
        if filt:
            c1, r1, c2, r2 = range_boundaries(filt)
            ws.auto_filter.ref = f"{get_column_letter(c1)}{r1 + 2}:{get_column_letter(c2)}{max(r2 + 2, ws.max_row)}"
        elif ws.max_row > 3:
            ws.auto_filter.ref = f"A3:{last}{ws.max_row}"


def append_workbook(target, data: bytes, rename=None) -> list:
    """
    Copy every sheet of an .xlsx (as bytes) into `target`, cell by cell with
    its styling, widths, frozen pane, filter and merged ranges.

    Lets one "Export all" workbook be assembled from the exports each tab
    already produces, so the sheet in the combined file and the file a tab
    exports on its own cannot drift. Returns the sheet names added.
    """
    import io
    from copy import copy
    from openpyxl import load_workbook
    src = load_workbook(io.BytesIO(data))
    added = []
    for ws in src.worksheets:
        name = (rename(ws.title) if rename else ws.title)[:31]
        base, n = name, 2
        while name in target.sheetnames:
            name = f"{base[:28]} {n}"
            n += 1
        out = target.create_sheet(name)
        for row in ws.iter_rows():
            for c in row:
                if c.value is None and not c.has_style:
                    continue
                d = out.cell(row=c.row, column=c.column, value=c.value)
                if c.has_style:
                    d.font, d.fill, d.border = copy(c.font), copy(c.fill), copy(c.border)
                    d.alignment, d.number_format = copy(c.alignment), c.number_format
        for key, dim in ws.column_dimensions.items():
            out.column_dimensions[key].width = dim.width
        for key, dim in ws.row_dimensions.items():
            out.row_dimensions[key].height = dim.height
        for rng in ws.merged_cells.ranges:
            out.merge_cells(str(rng))
        out.freeze_panes = ws.freeze_panes
        out.auto_filter.ref = ws.auto_filter.ref
        added.append(name)
    return added
