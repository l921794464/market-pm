"""轻量 AI 数据检索助手接口。

模型只做意图解析，不接触 SQL、不产出数字；查询与结论均由后端基于真实数据生成。
"""
import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from datetime import datetime

from .. import assistant
from ..audit import record
from ..db import get_session
from ..models import ai_query_logs
from ..schemas import AssistantAskIn, AssistantChatStreamIn, AssistantReportIn
from ..security import require_user
from sqlalchemy import insert

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.get("/status")
def status(user=Depends(require_user)):
    return assistant.ollama_status()


@router.post("/ask")
def ask(body: AssistantAskIn, request: Request, db=Depends(get_session),
        user=Depends(require_user)):
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(400, "请输入要查询的问题")
    if len(question) > 300:
        raise HTTPException(400, "问题过长，请精简到 300 字以内")
    try:
        result = assistant.ask(question, use_llm=body.use_llm, narrate=body.narrate,
                               history=body.history, prev_plan=body.prev_plan)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        result = {
            "ok": False,
            "answer": f"系统内部错误：{exc}。请稍后重试或换一种问法。",
            "source": "error",
            "degraded": False,
            "took_ms": 0,
        }
    record(db, user, "assistant_ask", "assistant", None,
           {"question": question, "ok": result.get("ok"),
            "sheet": (result.get("meta") or {}).get("sheet"),
            "source": result.get("source")},
           request=request)
    # 写入 ai_query_logs（记录系统理解与执行详情，便于排障与评测）
    try:
        meta = result.get("meta") or {}
        tbl = result.get("table") or {}
        db.execute(insert(ai_query_logs).values(
            user_id=user.get("id") if isinstance(user, dict) else None,
            question=question,
            plan_json=__import__("json").dumps(result.get("plan"), ensure_ascii=False) if result.get("plan") else None,
            sheet=meta.get("sheet"),
            source=result.get("source") or "unknown",
            ok=1 if result.get("ok") else 0,
            degraded=1 if result.get("degraded") else 0,
            error=result.get("answer") if not result.get("ok") else None,
            rows=len(tbl.get("rows") or []),
            took_ms=result.get("took_ms", 0),
            model=meta.get("model"),
            created_at=datetime.now().isoformat(timespec="seconds"),
        ))
        db.commit()
    except Exception:
        db.rollback()  # 日志写入失败不影响主流程
    return result


@router.post("/chat-stream")
def chat_stream(body: AssistantChatStreamIn, request: Request,
                user=Depends(require_user)):
    """流式自由对话（SSE）：实时推送推理过程(thinking)与回答增量(content)。

    支持多轮上下文：history 为 [{role, content}, ...]。
    事件格式（text/event-stream）：
      event: thinking   data: {"delta": "..."}
      event: content    data: {"delta": "..."}
      event: done       data: {"model": "..."}
      event: error      data: {"message": "..."}
    """
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(400, "请输入要查询的问题")

    status = assistant.ollama_status()
    resolved_model = status.get("resolved_model") or status.get("model") or ""
    ollama_url = status.get("url") or "http://127.0.0.1:11434"

    # 关键：先走真实查询引擎（规则 + LLM 解析计划），拿到数据库真实结果，
    # 避免模型脱离数据自由编造。在请求上下文内执行（DB 会话有效）。
    history = (body.history or [])[-20:]
    try:
        ask_result = assistant.ask(question, use_llm=True, narrate=False,
                                   history=history)
    except Exception as exc:
        ask_result = {"ok": False, "answer": f"查询出错：{exc}", "table": None, "source": "error"}

    table = ask_result.get("table") or {}
    rows = table.get("rows") or []
    columns = table.get("columns") or []
    source = ask_result.get("source") or ""

    # columns 可能是 [{"title","dataIndex"}] 或字符串列表，统一抽取 dataIndex/key
    def _col_key(c):
        if isinstance(c, dict):
            return c.get("dataIndex") or c.get("key") or c.get("title")
        return c
    def _col_title(c):
        if isinstance(c, dict):
            return c.get("title") or c.get("dataIndex") or ""
        return str(c)
    col_keys = [_col_key(c) for c in columns]
    col_titles = [_col_title(c) for c in columns]

    # 若查询引擎已经查出真实数据 → 把真实数据喂给模型做流式总结（严禁编造）
    # 若为自由对话（llm_chat，无 table）→ 让模型直接流式回答概念问题
    has_real_data = bool(rows) and source not in ("llm_chat", "error")

    if has_real_data:
        # 构造真实数据摘要（列名 + 前 20 行），供模型基于真实数据作答
        def _fmt_cell(v):
            if v is None: return ""
            return str(v)
        header_line = " | ".join(str(t) for t in col_titles)
        body_lines = []
        for r in rows[:20]:
            body_lines.append(" | ".join(_fmt_cell(r.get(k)) for k in col_keys))
        data_block = "列：" + header_line + "\n" + "\n".join(body_lines)
        sys_content = (
            "你是市场部项目管理系统的智能助手。系统已经替你查询了真实数据库，\n"
            "下面是【真实查询结果】（不是编造的），请严格基于这些数据用中文回答用户问题，\n"
            "可以归纳、计算、对比，但数字必须与给出的数据一致，禁止编造任何数字。\n"
            "若数据不足以下结论，就如实说明缺什么数据。请先简短推理（不超过3句），再给出结论。\n"
            f"用户问题：{question}\n\n【真实查询结果】\n{data_block}\n"
            f"共 {len(rows)} 行（最多展示前20行）。当前模型：{resolved_model}。"
        )
        chat_messages = [{"role": "system", "content": sys_content}]
        for h in history[-10:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                chat_messages.append({"role": h["role"], "content": h["content"]})
        chat_messages.append({"role": "user", "content": question})
    else:
        # 自由对话（概念问题 / 系统判断无需查库）
        sys_content = (
            "你是市场部项目管理系统的智能助手。\n"
            "当问题与业务数据（项目、合同、金额、开票、回款等）有关时，系统已在后台查询真实数据库；\n"
            "如果本次未返回数据表，说明这是一个概念性/常识性问题，请直接用中文回答，不要声称能查询数据库。\n"
            "不要解释你是谁、不要列举能力清单。请先简短推理（不超过3句），再给出最终结论。\n"
            f"当前模型：{resolved_model}。"
        )
        chat_messages = [{"role": "system", "content": sys_content}]
        for h in history[-10:]:
            if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                chat_messages.append({"role": h["role"], "content": h["content"]})
        chat_messages.append({"role": "user", "content": question})

    def gen():
        try:
            # 先推送一个"数据来源"事件，让前端知道这是真实数据查询结果
            if has_real_data:
                yield f"event: meta\ndata: {json.dumps({'rows': len(rows), 'columns': col_titles, 'source': source}, ensure_ascii=False)}\n\n"
            for kind, delta in assistant._chat_text_stream(chat_messages, ollama_url, resolved_model, temperature=0.7, num_predict=4096):
                if kind == "thinking":
                    yield f"event: thinking\ndata: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                elif kind == "content":
                    yield f"event: content\ndata: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                elif kind == "done":
                    yield f"event: done\ndata: {json.dumps({'model': delta}, ensure_ascii=False)}\n\n"
                elif kind == "error":
                    yield f"event: error\ndata: {json.dumps({'message': delta}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/report")
def report(body: AssistantReportIn, request: Request, db=Depends(get_session),
           user=Depends(require_user)):
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(400, "缺少查询问题")
    result = assistant.ask(question, use_llm=body.use_llm, narrate=body.narrate)
    if not result.get("ok"):
        raise HTTPException(400, result.get("answer") or "无法生成报告")
    content = assistant.build_report_bytes(question, result)
    record(db, user, "assistant_report", "assistant", None,
           {"question": question, "sheet": (result.get("meta") or {}).get("sheet")},
           request=request)
    filename = f"report_{datetime.now():%Y%m%d_%H%M%S}.docx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
