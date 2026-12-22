import time
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.formatting.formatting import ConditionalFormattingList
from openpyxl.utils import get_column_letter

from .config import EXPORT_TEMPLATE, SOURCE_TEMPLATE
from .meta import get_meta


def build_export_template(force: bool = False) -> Path:
    if EXPORT_TEMPLATE.exists() and not force and EXPORT_TEMPLATE.stat().st_mtime >= SOURCE_TEMPLATE.stat().st_mtime:
        return EXPORT_TEMPLATE
    meta = get_meta()
    wb = load_workbook(SOURCE_TEMPLATE, data_only=False)
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        ws = wb[sheet["excel_name"]]
        max_row = ws.max_row
        max_col = ws.max_column
        if max_row > 2:
            ws.delete_rows(3, max_row - 2)
        for r in (1, 2):
            for c in range(1, max_col + 1):
                cell = ws.cell(row=r, column=c)
                if r == 2:
                    cell.value = None
                if cell.comment is not None:
                    cell.comment = None
        try:
            ws._comments = []
        except Exception:
            pass
        for name in list(ws.tables.keys()):
            try:
                del ws.tables[name]
            except Exception:
                pass
        ws.conditional_formatting = ConditionalFormattingList()
        ws.data_validations.dataValidation = []
        last = get_column_letter(max_col)
        ws.auto_filter.ref = f"A1:{last}2"
        ws.freeze_panes = "A2" if sheet["key"] != "projects" else "C2"
    wb.calculation.fullCalcOnLoad = True
    wb.save(EXPORT_TEMPLATE)
    return EXPORT_TEMPLATE


def ensure_export_template() -> Path:
    if not EXPORT_TEMPLATE.exists():
        return build_export_template(force=True)
    return EXPORT_TEMPLATE


if __name__ == "__main__":
    t0 = time.time()
    p = build_export_template(force=True)
    print(f"built {p} in {time.time() - t0:.1f}s")
