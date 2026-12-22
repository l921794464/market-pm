from app.derived import compute_row, to_date_iso, to_number, year_of
from app.meta import get_sheet


def test_helper_parsers():
    assert to_number("1,234.5") == 1234.5
    assert to_number("12%") == 0.12
    assert to_number("—") is None
    assert to_date_iso("2024/03/05") == "2024-03-05"
    assert to_date_iso("2024-03-05 10:00:00") == "2024-03-05"
    assert year_of("2024-03-05") == 2024
    assert year_of(None) is None


def test_projects_pairs_migrated_to_ledger():
    # projects 的宽表开票/回款列已迁移到 project_ledger，不再解析 pair 列
    assert get_sheet("projects")["pairs"] == []
    assert len(get_sheet("fb")["pairs"]) == 8


def test_projects_sums_ledger_extra_rows():
    sheet = get_sheet("projects")
    values = {
        "c_a": "JDKC20240001", "c_d": "测试项目", "c_k": 100000,
        "c_t": 0.5, "c_s": "正常",
        "ledger_extra": [
            {"invoice_amount": 1000, "payment_amount": 500},
            {"invoice_amount": 2000, "payment_amount": 1000},
        ],
    }
    out = compute_row(sheet, values)
    assert out["c_n"] == 3000
    assert out["c_o"] == 1500
    assert out["c_p"] == 100000 - 1500
    assert out["c_r"] == 3000 - 1500
    assert out["c_u"] == 50000
    assert out["c_l"] == 2024
    assert out["c_i"].endswith("2024年项目资料\\20240001  测试项目")


def test_projects_sold_out_ignores_tail():
    sheet = get_sheet("projects")
    out = compute_row(sheet, {"c_a": "JDKC20240002", "c_d": "销项项目", "c_k": 1000, "c_s": "销项"})
    assert out["c_p"] == 0
    assert out["c_r"] == 0
    # 合同额为空时产值取预算 c_j，尾款比例为空
    out2 = compute_row(sheet, {"c_a": "JDKC20240003", "c_d": "未签", "c_j": 8000})
    assert out2["c_u"] == 8000
    assert out2["c_q"] is None


def test_fb_formulas():
    sheet = get_sheet("fb")
    values = {"c_a": "2024FB001", "c_i": 10000, "c_h": 9000, "c_t": "否"}
    for i, pair in enumerate(sheet["pairs"], start=1):
        values[pair["invoice_amount_field"]] = i * 100
        values[pair["payment_amount_field"]] = i * 50
    out = compute_row(sheet, values)
    assert out["c_j"] == sum(i * 100 for i in range(1, 9))
    assert out["c_k"] == sum(i * 50 for i in range(1, 9))
    assert out["c_l"] == out["c_j"] - out["c_k"]
    assert out["c_m"] == 10000 - out["c_k"]
    assert out["c_q"] == 2024
    assert out["c_r"] == 2024
    values["c_t"] = "是"
    assert compute_row(sheet, values)["c_r"] is None


def test_multi_formulas():
    sheet = get_sheet("multi")
    out = compute_row(sheet, {"c_a": "X2024001", "c_d": "子项", "c_h": 0})
    assert out["c_m"] is None
    out2 = compute_row(sheet, {"c_a": "X2024002", "c_d": "子项", "c_h": 1000})
    assert out2["c_l"] == 1000
    assert out2["c_m"] == 1.0
