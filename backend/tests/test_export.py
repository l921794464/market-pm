from app.derived import compute_row as compute_row_projects, folder_path_value
from app.excel_export import build_formula
from app.meta import get_sheet


def _column(sheet, field):
    return next(c for c in sheet["columns"] if c["field"] == field)


def test_projects_invoice_formula_without_pairs_is_zero():
    # projects 已迁移到 project_ledger，没有固定 pair 列时公式应为 0
    sheet = get_sheet("projects")
    formula = build_formula(sheet, _column(sheet, "c_n"), 2, {})
    assert formula == "=0"


def test_projects_invoice_formula_includes_extra_letters():
    # 超出模板固定列数的明细（动态 ledger 列）应追加到公式中
    sheet = get_sheet("projects")
    formula = build_formula(sheet, _column(sheet, "c_n"), 2, {}, {"invoice": ["CM", "CN"]})
    assert formula == "=CM2+CN2"


def test_fb_formula_covers_all_pairs():
    sheet = get_sheet("fb")
    formula = build_formula(sheet, _column(sheet, "c_j"), 3, {})
    assert formula.count("+") == len(sheet["pairs"]) - 1


def test_folder_path_uses_configured_root():
    path = folder_path_value("JDKC20240001", "测试项目", {"unc_root": r"\\server\share"})
    assert path == r"\\server\share\2024年项目资料\20240001  测试项目"
    assert "  测试项目" in path


def test_folder_path_prefers_manual_value():
    sheet = get_sheet("projects")
    values = {"c_a": "JDKC20240001", "c_d": "测试项目", "c_i": r"\\server\custom\path"}
    out = compute_row_projects(sheet, values)
    assert out["c_i"] == r"\\server\custom\path"
