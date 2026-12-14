"""askbase / 问数 — FastAPI 入口。

启动： uvicorn app:app --reload --port 8000
"""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from askbase.config import ConnectionConfig
from askbase.db import create_engine_for, extract_schema, run_query, sqlglot_tables
from askbase.demo import DEMO_DB_PATH, demo_generate_sql, ensure_demo_db
from askbase.guard import SQLRejected, validate_sql
from askbase.llm import generate_sql

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_demo_db()
    yield


app = FastAPI(title="askbase / 问数", version="0.1.0", lifespan=lifespan)


@dataclass
class ConnectionState:
    config: ConnectionConfig
    tables: list[dict]
    schema_text: str
    allowed_tables: set[str]
    engine: object


CONNECTIONS: dict[str, ConnectionState] = {}


class ConnectionRequest(BaseModel):
    config: ConnectionConfig


class AskRequest(BaseModel):
    connection_id: str
    question: str


@app.get("/api/health")
def health():
    return {"ok": True, "demo_db": DEMO_DB_PATH}


@app.post("/api/connections")
def create_connection(req: ConnectionRequest):
    """测试连接 + 提取 schema。密码与 AI Key 只留在服务端。"""
    cfg = req.config
    try:
        engine = create_engine_for(cfg)
        tables, schema_text = extract_schema(engine, cfg)
    except Exception as exc:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": f"连接失败：{exc}"},
        )

    connection_id = uuid.uuid4().hex
    CONNECTIONS[connection_id] = ConnectionState(
        config=cfg,
        tables=tables,
        schema_text=schema_text,
        allowed_tables={t["name"] for t in tables},
        engine=engine,
    )

    is_demo = os.path.abspath(cfg.database) == os.path.abspath(DEMO_DB_PATH) and cfg.dialect == "sqlite"
    return {
        "ok": True,
        "connection_id": connection_id,
        "table_count": len(tables),
        "tables": [{"name": t["name"], "column_count": len(t["columns"])} for t in tables],
        "schema_preview": schema_text[:1200],
        "demo_mode_available": is_demo and not cfg.ai_api_key,
        "config": cfg.public_dict(),
        "reminder": "请确认这个账号只有 SELECT 权限——那是唯一真正的保险。",
    }


@app.post("/api/ask")
async def ask(req: AskRequest):
    state = CONNECTIONS.get(req.connection_id)
    if state is None:
        raise HTTPException(status_code=404, detail="连接不存在或已过期，请重新测试连接")

    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="问题不能为空")

    cfg = state.config
    is_demo = os.path.abspath(cfg.database) == os.path.abspath(DEMO_DB_PATH) and cfg.dialect == "sqlite"
    demo_mode = not cfg.ai_api_key and is_demo
    if not cfg.ai_api_key and not demo_mode:
        raise HTTPException(status_code=400, detail="请先填写 AI Key（或使用演示库体验演示模式）")

    try:
        if demo_mode:
            sql, note = demo_generate_sql(question, state.tables)
        else:
            sql, note = await generate_sql(
                schema_text=state.schema_text,
                question=question,
                base_url=cfg.ai_base_url,
                api_key=cfg.ai_api_key,
                model=cfg.ai_model,
                timeout_seconds=cfg.timeout_seconds,
            )
    except Exception as exc:
        return JSONResponse(
            status_code=502,
            content={"ok": False, "stage": "generate", "error": f"生成 SQL 失败：{exc}"},
        )

    try:
        validated = validate_sql(sql, state.allowed_tables, dialect=cfg.sqlglot_dialect)
    except SQLRejected as exc:
        return JSONResponse(
            status_code=422,
            content={
                "ok": False,
                "stage": "guard",
                "error": f"SQL 未通过只读守卫：{exc}",
                "generated_sql": sql,
                "note": note,
            },
        )

    try:
        result = run_query(state.engine, cfg, validated)
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={
                "ok": False,
                "stage": "execute",
                "error": f"查询执行失败：{exc}",
                "generated_sql": validated,
                "note": note,
            },
        )

    used_tables = sorted(sqlglot_tables(validated, cfg.sqlglot_dialect))
    return {
        "ok": True,
        "question": question,
        "generated_sql": validated,
        "note": note,
        "columns": result["columns"],
        "rows": result["rows"],
        "row_count": len(result["rows"]),
        "truncated": result["truncated"],
        "tables_used": used_tables,
        "demo_mode": demo_mode,
        "schema_sent": state.schema_text,
    }


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
