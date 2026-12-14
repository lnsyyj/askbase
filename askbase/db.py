"""数据库连接、schema 提取、受控查询执行。"""
from __future__ import annotations

import threading
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from .config import ConnectionConfig
from .guard import with_row_limit

_SENSITIVE_HINTS = ("password", "secret", "token", "api_key", "pwd", "密码", "密钥", "身份证", "id_card", "phone", "手机", "email", "邮箱")


def create_engine_for(cfg: ConnectionConfig) -> Engine:
    return create_engine(cfg.dsn(), pool_pre_ping=True, future=True)


def _mask_value(value, column_name: str):
    """脱敏样本值。默认只保留形态，不保留真实内容。"""
    if value is None:
        return None
    if isinstance(value, (int, float, bool, Decimal)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    text_value = str(value)
    lowered = column_name.lower()
    if any(h in lowered for h in _SENSITIVE_HINTS):
        return "***" if text_value else text_value
    if "@" in text_value:
        _, _, domain = text_value.partition("@")
        return f"***@{domain}"
    if len(text_value) <= 2:
        return "*" * len(text_value)
    return text_value[:2] + "***"


def extract_schema(engine: Engine, cfg: ConnectionConfig) -> tuple[list[dict], str]:
    """提取表结构（含类型、注释、枚举）+ 可选脱敏样本。

    返回 (tables, schema_text)。schema_text 是**唯一**会发给 AI 的数据描述。
    """
    inspector = inspect(engine)
    tables: list[dict] = []

    for table_name in inspector.get_table_names():
        columns = []
        for col in inspector.get_columns(table_name):
            col_type = col.get("type")
            enums = getattr(col_type, "enums", None)
            columns.append({
                "name": str(col.get("name", "")),
                "type": str(col_type) if col_type is not None else "UNKNOWN",
                "nullable": bool(col.get("nullable", True)),
                "comment": str(col.get("comment") or ""),
                "enum": [str(e) for e in enums] if enums else None,
            })
        pk_info = inspector.get_pk_constraint(table_name) or {}
        primary_key = [str(c) for c in (pk_info.get("constrained_columns") or [])]

        samples = []
        if cfg.sample_rows > 0:
            quoted = table_name.replace('"', '""')
            with engine.connect() as conn:
                rows = conn.execute(text(f'SELECT * FROM "{quoted}" LIMIT {cfg.sample_rows}')).mappings().all()
            for row in rows:
                row_dict = dict(row)
                samples.append({
                    key: _mask_value(val, key) for key, val in row_dict.items()
                })

        tables.append({
            "name": table_name,
            "columns": columns,
            "primary_key": primary_key,
            "samples": samples,
        })

    lines: list[str] = []
    for table in tables:
        col_parts = []
        for c in table["columns"]:
            piece = f"{c['name']} {c['type']}"
            if c["enum"]:
                piece += " [" + ", ".join(c["enum"]) + "]"
            if c["comment"]:
                piece += f" -- {c['comment']}"
            col_parts.append(piece)
        header = f"表 {table['name']}({', '.join(col_parts)})"
        if table["primary_key"]:
            header += f"  主键: {', '.join(table['primary_key'])}"
        lines.append(header)
        if table["samples"]:
            lines.append("  脱敏样本: " + str(table["samples"]))

    schema_text = "\n".join(lines)
    return tables, schema_text


def _json_safe(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def run_query(engine: Engine, cfg: ConnectionConfig, validated_sql: str) -> dict:
    """执行已通过守卫的 SELECT，施加行数上限与超时。"""
    limited = with_row_limit(validated_sql, cfg.max_rows)
    timer = None

    with engine.connect() as conn:
        try:
            if cfg.dialect == "sqlite":
                raw = conn.connection.driver_connection
                timer = threading.Timer(cfg.timeout_seconds, raw.interrupt)
                timer.start()
            elif cfg.dialect == "postgresql":
                conn.execute(text(f"SET statement_timeout = {cfg.timeout_seconds * 1000}"))
            elif cfg.dialect == "mysql":
                conn.execute(text(f"SET SESSION MAX_EXECUTION_TIME = {cfg.timeout_seconds * 1000}"))

            result = conn.execute(text(limited))
            columns = [str(k) for k in result.keys()]
            raw_rows = result.mappings().all()
            rows = [{k: _json_safe(v) for k, v in dict(row).items()} for row in raw_rows]
            return {"columns": columns, "rows": rows, "truncated": len(rows) >= cfg.max_rows}
        finally:
            if timer is not None:
                timer.cancel()


def sqlglot_tables(validated_sql: str, dialect: str) -> set[str]:
    """从已校验 SQL 中再取一次表名，作为「用到的表」展示。"""
    import sqlglot
    from sqlglot import exp
    try:
        tree = sqlglot.parse_one(validated_sql, read=dialect)
    except Exception:
        return set()
    return {t.name for t in tree.find_all(exp.Table) if t.name}
