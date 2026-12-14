"""调用 OpenAI 兼容的 Chat Completions 接口，只发送 schema，不发送数据。"""
from __future__ import annotations

import json
import re

import httpx

SYSTEM_PROMPT = """你是 askbase 的只读 SQL 生成器。用户会给你一份数据库 schema（表名、字段、类型、注释、枚举，可能还有脱敏样本），以及一句自然语言问题。

硬性规则：
1. 只生成 **一条** SELECT 语句（允许 WITH ... SELECT）。绝不生成 INSERT/UPDATE/DELETE/DDL/多语句。
2. 只能引用 schema 中出现的表与字段，不要臆造表或列。
3. 不要访问系统表（information_schema、pg_catalog、sqlite_* 等）。
4. 不要写 LIMIT —— 系统会在外层强制加行数上限。
5. 输出严格为 JSON，格式：{"sql": "SELECT ...", "note": "一句话说明你查了什么、依据是什么"}
6. note 用中文，简短；不要输出 JSON 以外的任何文字。

你的价值是让用户能核对"查的是不是我要的那张表"，所以 SQL 要直白、可读。"""

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I | re.M)


async def generate_sql(
    schema_text: str,
    question: str,
    base_url: str,
    api_key: str,
    model: str,
    timeout_seconds: int = 30,
) -> tuple[str, str]:
    """返回 (sql, note)。仅发送 schema + 问题，不发送任何真实数据行。"""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"【数据库 schema】\n{schema_text}\n\n【用户问题】\n{question}",
            },
        ],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(f"{base_url}/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    content = data["choices"][0]["message"]["content"]
    content = _FENCE.sub("", content).strip()
    parsed = json.loads(content)
    sql = str(parsed.get("sql", "")).strip()
    note = str(parsed.get("note", "")).strip()
    if not sql:
        raise ValueError("AI 未返回 SQL")
    return sql, note
