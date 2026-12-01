"""
Read a workbook's CONTENT whatever its layout.

Every export now uses the house layout (services.excel_style): title on row 1,
a reading note on row 2, headings on row 3. Tests that check what a file
says, not where, read it through here so they keep reading headings as row 1;
test_export_layout.py checks the layout itself.
"""
import io

from openpyxl import load_workbook


def strip_titles(wb):
    for ws in wb.worksheets:
        a1 = ws.cell(row=1, column=1)
        if a1.font is not None and a1.font.sz == 12 and a1.font.b and ws.max_row >= 3:
            freeze = ws.freeze_panes
            ws.delete_rows(1, 2)
            if freeze:
                from openpyxl.utils.cell import coordinate_from_string
                col, row = coordinate_from_string(freeze)
                ws.freeze_panes = f"{col}{max(2, row - 2)}"
    return wb


def load_content(data: bytes):
    return strip_titles(load_workbook(io.BytesIO(data)))
