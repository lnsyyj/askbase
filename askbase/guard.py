"""SQL 守卫：第二层与第三层。

重要认知：这一层**不是安全边界**，而是降低误伤概率。
最终的兜底永远是第一层——用户配置的只读账号（只授 SELECT）。
LLM 生成的 SQL 一定会出现我们没预想到的写法，所以这里只做「挡住看起来像查询的写入」，
不承诺「绝对无法写入」。

- 第二层：单条 SELECT 白名单，禁 DDL / DML / 多语句 / 系统表。
- 第三层：行数上限（改写包裹 LIMIT）+ 库表白名单。
  超时由 db.py 在执行阶段施加。
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

# 系统表 / 元数据表前缀：AI 生成的查询不应访问它们（schema 提取走另外的路径）
SYSTEM_PREFIXES = (
    "information_schema",
    "pg_catalog",
    "pg_",
    "sqlite_",
    "mysql",
    "sys",
    "performance_schema",
)

# 这些节点一旦出现，直接拒绝——它们与「只读查询」无关
_BLOCKED_NAMES = (
    "Insert", "Update", "Delete", "Create", "Drop", "Alter", "TruncateTable",
    "Grant", "Revoke", "Command", "Attach", "Detach", "Copy", "Use",
    "Set", "Transaction", "Commit", "Rollback", "Call", "Kill", "LoadData",
    "Lock", "Unlock", "RenameTable", "Merge",
)
BLOCKED_NODES = tuple(getattr(exp, name) for name in _BLOCKED_NAMES if getattr(exp, name, None))

# 危险函数：即使包在 SELECT 里也可能读文件或执行副作用
DANGEROUS_FUNCTIONS = {
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "lo_import", "lo_export",
    "load_file", "into_outfile", "into_dumpfile", "extractvalue", "updatexml",
    "readfile", "writefile",
}

_SEMICOLON_COMMENT = re.compile(r"--[^\n]*$|#[^\n]*$", re.MULTILINE)


class SQLRejected(ValueError):
    """SQL 未通过守卫。"""


def _is_select_tree(tree: exp.Expression) -> bool:
    """顶层必须是 SELECT / 集合运算 / 以 SELECT 为主体的 WITH。"""
    if isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return True
    if isinstance(tree, exp.With):
        main = tree.expression
        return isinstance(main, (exp.Select, exp.Union, exp.Intersect, exp.Except))
    # sqlglot 不同版本可能把 WITH 包成 Subquery
    if isinstance(tree, exp.Subquery) and isinstance(tree.this, (exp.Select, exp.Union, exp.With)):
        return True
    return False


def _table_names(tree: exp.Expression) -> set[str]:
    # WITH cte AS (...) 里的 cte 是别名，不是真实表
    cte_aliases = {cte.alias.lower() for cte in tree.find_all(exp.CTE) if cte.alias}
    names: set[str] = set()
    for table in tree.find_all(exp.Table):
        if table.name and table.name.lower() not in cte_aliases:
            names.add(table.name.lower())
            if table.db:
                names.add(f"{table.db}.{table.name}".lower())
    return names


def validate_sql(sql: str, allowed_tables: set[str], dialect: str = "sqlite") -> str:
    """校验 SQL，通过则返回规范化后的单条 SELECT（无末尾分号）。

    allowed_tables 里的表名按小写比较。
    """
    if not sql or not sql.strip():
        raise SQLRejected("SQL 为空")

    # 先去掉行注释里的分号干扰，再判断是否多语句
    cleaned = _SEMICOLON_COMMENT.sub("", sql).strip()
    stripped = cleaned.rstrip().rstrip(";").rstrip()
    if ";" in stripped:
        raise SQLRejected("只允许执行单条 SQL，检测到多条语句")

    try:
        statements = sqlglot.parse(stripped, read=dialect)
    except Exception as exc:  # sqlglot 解析失败
        raise SQLRejected(f"SQL 解析失败：{exc}") from exc

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SQLRejected("只允许执行单条 SQL")

    tree = statements[0]
    if not _is_select_tree(tree):
        raise SQLRejected("只允许 SELECT 查询，拒绝写入 / DDL / 其它语句")

    for node in tree.walk():
        if isinstance(node, BLOCKED_NODES):
            raise SQLRejected(f"检测到不被允许的操作：{type(node).__name__}")

        if isinstance(node, exp.Func):
            # 普通函数 sql_name() 有值；Anonymous（如 pg_read_file）名字在 .name 上
            candidates = {(node.sql_name() or "").lower()}
            anon_name = getattr(node, "name", None)
            if isinstance(anon_name, str):
                candidates.add(anon_name.lower())
            hit = candidates & DANGEROUS_FUNCTIONS
            if hit:
                raise SQLRejected(f"检测到危险函数：{sorted(hit)[0]}")

        if isinstance(node, exp.Table):
            name = (node.name or "").lower()
            if any(name.startswith(p) for p in SYSTEM_PREFIXES):
                raise SQLRejected(f"不允许访问系统表：{node.name}")

    used = _table_names(tree)
    allowed = {t.lower() for t in allowed_tables}
    unknown = used - allowed
    if unknown:
        raise SQLRejected("查询包含不在白名单内的表：" + ", ".join(sorted(unknown)))

    return tree.sql(dialect=dialect).rstrip(";")


def with_row_limit(sql: str, max_rows: int) -> str:
    """第三层：用外层 LIMIT 硬性封顶返回行数。"""
    return f"SELECT * FROM ({sql}) AS _askbase_limited LIMIT {int(max_rows)}"
