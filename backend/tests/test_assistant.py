from datetime import date

from app import assistant
from app.models import business_tables


def _insert_project(db, **values):
    table = business_tables()["projects"]
    values.setdefault("c_a", "JDKC20260001")
    values.setdefault("c_d", "测试项目")
    db.execute(table.insert().values(**values))
    db.commit()


def test_validate_plan_accepts_chinese_labels():
    plan = {
        "sheet": "projects",
        "intent": "group",
        "metrics": ["合同额"],
        "group_by": ["项目地点"],
        "filters": [{"field": "发包单位", "op": "eq", "value": "某单位"}],
        "time": {"year": 2026},
        "agg": "avg",
    }
    validated, error = assistant._validate_plan(plan)
    assert error is None
    assert validated["metrics"] == ["c_k"]
    assert validated["group_by"] == ["c_by"]
    assert validated["filters"][0]["field"] == "c_e"
    assert validated["agg"] == "avg"


def test_validate_plan_rejects_any_unknown_filter_field():
    plan = {
        "sheet": "projects",
        "intent": "count",
        "filters": [
            {"field": "c_l", "op": "eq", "value": 2026},
            {"field": "不存在的字段", "op": "eq", "value": "x"},
        ],
    }
    validated, error = assistant._validate_plan(plan)
    assert validated is None
    assert error and "不存在的字段" in error


def test_validate_plan_avg_requires_metric():
    plan = {"sheet": "projects", "intent": "sum", "metrics": [], "agg": "avg"}
    validated, error = assistant._validate_plan(plan)
    assert validated is None
    assert error and "指标为空" in error


def test_entity_resolver_prefers_employer_field(temp_db):
    _insert_project(temp_db, c_a="JDKC20260001", c_e="滁州市琅琊区水利局",
                    c_by="云南省", c_l="2026", c_k=1000)
    resolved = assistant._resolve_entities(
        "今年一共承揽了滁州市琅琊区水利局多少个项目", "projects")
    assert resolved == [{"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"}]


def test_merge_entity_filters_replaces_wrong_dimension():
    plan = {
        "sheet": "projects",
        "intent": "count",
        "filters": [{"field": "c_by", "op": "eq", "value": "滁州市琅琊区水利局"}],
    }
    assistant._merge_entity_filters(
        plan, [{"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"}])
    assert plan["filters"] == [
        {"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"}]


def test_followup_patch_inherits_metric_time_and_filters():
    prev = {
        "sheet": "projects", "intent": "count", "metrics": [], "group_by": [],
        "filters": [
            {"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"},
            {"field": "c_l", "op": "eq", "value": 2026},
        ],
        "time": {"year": 2026, "quarter": None, "month": None},
        "agg": "count",
    }
    plan = {
        "sheet": "projects", "intent": "group", "metrics": ["c_n"],
        "group_by": ["c_e"], "agg": "sum",
        "filters": [{"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"}],
    }
    out = assistant._apply_followup_patch(
        plan, prev, "分组依据不是项目地点，按照滁州市琅琊区水利局是发包单位，重新汇总")
    assert out["metrics"] == []
    assert out["agg"] == "count"
    assert out["time"] == prev["time"]
    assert {f["field"] for f in out["filters"]} == {"c_e", "c_l"}

    validated, error = assistant._validate_plan(out)
    assert error is None
    # 发包单位已被 eq 固定，分组是冗余的，应退化为标量统计
    validated = assistant._drop_pinned_groups(validated)
    assert validated["group_by"] == []
    assert validated["intent"] == "count"


def test_followup_time_change_replaces_previous_year():
    prev = {
        "sheet": "projects", "intent": "sum", "metrics": ["c_k"], "group_by": [],
        "filters": [
            {"field": "c_e", "op": "eq", "value": "滁州市琅琊区水利局"},
            {"field": "c_l", "op": "eq", "value": 2026},
        ],
        "time": {"year": 2026, "quarter": None, "month": None},
        "agg": "avg",
    }
    plan = {
        "sheet": "projects", "intent": "sum", "metrics": ["c_k"], "group_by": [],
        "time": {"year": 2025}, "filters": [], "agg": "avg",
    }
    out = assistant._apply_followup_patch(plan, prev, "那去年呢")
    assert out["time"]["year"] == 2025
    # 上一轮的年份条件不能被继承，否则会变成 2026 AND 2025 → 0 条
    assert not any(f["field"] == "c_l" for f in out["filters"])
    assert any(f["field"] == "c_e" for f in out["filters"])


def test_entity_resolver_ignores_year_fields(temp_db):
    _insert_project(temp_db, c_a="JDKC20260001", c_e="其他单位",
                    c_l="2026", c_k=1000)
    assert assistant._resolve_entities("2026年项目合同额", "projects") == []


def test_execute_avg_counts_all_rows(temp_db):
    _insert_project(temp_db, c_a="JDKC20260001", c_l="2026", c_k=100)
    _insert_project(temp_db, c_a="JDKC20260002", c_l="2026", c_k=None)
    validated, error = assistant._validate_plan({
        "sheet": "projects", "intent": "sum", "metrics": ["c_k"],
        "agg": "avg", "time": {"year": 2026},
    })
    assert error is None
    result = assistant._execute(temp_db, "projects", validated)
    row = result["rows"][0]
    assert row["count"] == 2
    assert row["c_k"] == 50.0


def test_execute_entity_filter_narrows_result(temp_db):
    _insert_project(temp_db, c_a="JDKC20260001", c_e="滁州市琅琊区水利局",
                    c_l="2026", c_k=1000)
    _insert_project(temp_db, c_a="JDKC20260002", c_e="其他单位",
                    c_l="2026", c_k=2000)
    _insert_project(temp_db, c_a="JDKC20250003", c_e="滁州市琅琊区水利局",
                    c_l="2025", c_k=3000)
    rule = assistant._rule_plan(
        "今年一共承揽了滁州市琅琊区水利局多少个项目", date(2026, 1, 1))
    assistant._merge_entity_filters(
        rule, assistant._resolve_entities(
            "今年一共承揽了滁州市琅琊区水利局多少个项目", "projects"))
    validated, error = assistant._validate_plan(rule)
    assert error is None
    result = assistant._execute(temp_db, "projects", validated)
    assert result["rows"][0]["count"] == 1


def test_rule_plan_prefers_count_when_asking_how_many():
    # “多少个合同”是在问数量，不能因为出现“合同”就汇总合同额
    plan = assistant._rule_plan("今年签了多少个合同", date(2026, 1, 1))
    assert plan["intent"] == "count"
    assert plan["metrics"] == []
    assert plan["agg"] == "count"


def test_rule_fast_plan_handles_entity_count(temp_db):
    _insert_project(temp_db, c_a="JDKC20260001", c_e="滁州市琅琊区水利局",
                    c_l="2026", c_k=1000)
    _insert_project(temp_db, c_a="JDKC20260002", c_e="其他单位",
                    c_l="2026", c_k=2000)
    _insert_project(temp_db, c_a="JDKC20250003", c_e="滁州市琅琊区水利局",
                    c_l="2025", c_k=3000)
    plan = assistant._rule_fast_plan(
        "今年承揽滁州市琅琊区水利局多少个项目？", date(2026, 1, 1))
    assert plan is not None
    assert plan["intent"] == "count"
    assert plan["agg"] == "count"
    assert any(f["field"] == "c_e" and f["value"] == "滁州市琅琊区水利局"
               for f in plan["filters"])
    result = assistant._execute(temp_db, "projects", plan)
    assert result["rows"][0]["count"] == 1


def test_rule_fast_plan_handles_average():
    plan = assistant._rule_fast_plan("今年项目平均合同额", date(2026, 1, 1))
    assert plan is not None
    assert plan["metrics"] == ["c_k"]
    assert plan["agg"] == "avg"
    assert any(f["field"] == "c_l" and str(f["value"]) == "2026"
               for f in plan["filters"])


def test_rule_fast_plan_leaves_complex_questions_to_model():
    # 分组/对比/分析/追问必须有模型参与
    assert assistant._rule_fast_plan("按部门统计今年项目数", date(2026, 1, 1)) is None
    assert assistant._rule_fast_plan("去年和今年合同额对比", date(2026, 1, 1)) is None
    assert assistant._rule_fast_plan("今年项目数为什么下降", date(2026, 1, 1)) is None
    assert assistant._rule_fast_plan(
        "今年项目平均合同额", date(2026, 1, 1), is_followup=True) is None

