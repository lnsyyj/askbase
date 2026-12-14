"""演示库：让用户零配置就能走通两屏流程。

AI Key 为空时走 rule-based 降级生成器，界面会明确标注「演示模式」。
"""
from __future__ import annotations

import os
import random
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DEMO_DB_PATH = os.path.join(DATA_DIR, "demo.db")


def ensure_demo_db() -> str:
    """不存在则创建演示 SQLite 库，返回路径。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(DEMO_DB_PATH):
        return DEMO_DB_PATH

    engine = create_engine(f"sqlite:///{DEMO_DB_PATH}")
    ddl = [
        """CREATE TABLE customers (
             id INTEGER PRIMARY KEY,
             name TEXT NOT NULL,
             city TEXT,
             level TEXT,
             created_at TEXT
           )""",
        """CREATE TABLE products (
             id INTEGER PRIMARY KEY,
             name TEXT NOT NULL,
             category TEXT,
             price REAL,
             stock INTEGER
           )""",
        """CREATE TABLE orders (
             id INTEGER PRIMARY KEY,
             customer_id INTEGER,
             status TEXT,
             amount REAL,
             created_at TEXT
           )""",
        """CREATE TABLE order_items (
             id INTEGER PRIMARY KEY,
             order_id INTEGER,
             product_id INTEGER,
             qty INTEGER,
             price REAL
           )""",
    ]
    with engine.begin() as conn:
        for stmt in ddl:
            conn.execute(text(stmt))

        random.seed(20261214)
        cities = ["北京", "上海", "深圳", "杭州", "成都", "广州"]
        levels = ["普通", "银卡", "金卡"]
        customers = [
            (i, f"客户{i:03d}", random.choice(cities), random.choice(levels),
             (datetime(2025, 1, 1) + timedelta(days=random.randint(0, 300))).strftime("%Y-%m-%d"))
            for i in range(1, 51)
        ]
        conn.execute(
            text("INSERT INTO customers VALUES (:id,:name,:city,:level,:created_at)"),
            [dict(zip(("id", "name", "city", "level", "created_at"), row)) for row in customers],
        )

        categories = ["硬件", "软件", "配件", "服务"]
        products = [
            (i, f"产品{i:03d}", random.choice(categories),
             round(random.uniform(20, 2000), 2), random.randint(0, 500))
            for i in range(1, 31)
        ]
        conn.execute(
            text("INSERT INTO products VALUES (:id,:name,:category,:price,:stock)"),
            [dict(zip(("id", "name", "category", "price", "stock"), row)) for row in products],
        )

        statuses = ["已完成", "已付款", "待付款", "已取消"]
        orders = []
        for i in range(1, 201):
            amount = round(random.uniform(50, 5000), 2)
            orders.append((
                i, random.randint(1, 50), random.choice(statuses), amount,
                (datetime(2025, 6, 1) + timedelta(days=random.randint(0, 180))).strftime("%Y-%m-%d"),
            ))
        conn.execute(
            text("INSERT INTO orders VALUES (:id,:customer_id,:status,:amount,:created_at)"),
            [dict(zip(("id", "customer_id", "status", "amount", "created_at"), row)) for row in orders],
        )

        items = []
        iid = 1
        for order in orders:
            for _ in range(random.randint(1, 4)):
                items.append((
                    iid, order[0], random.randint(1, 30),
                    random.randint(1, 5), round(random.uniform(20, 2000), 2),
                ))
                iid += 1
        conn.execute(
            text("INSERT INTO order_items VALUES (:id,:order_id,:product_id,:qty,:price)"),
            [dict(zip(("id", "order_id", "product_id", "qty", "price"), row)) for row in items],
        )
    return DEMO_DB_PATH


def demo_generate_sql(question: str, tables: list[dict]) -> tuple[str, str]:
    """无 AI Key 时的降级生成器，仅用于演示流程；只产出白名单内的 SELECT。"""
    q = question.strip()
    names = {t["name"].lower() for t in tables}

    if any(k in q for k in ("城市", "地区", "分布")) and "orders" in names and "customers" in names:
        return (
            "SELECT c.city, COUNT(o.id) AS order_count, ROUND(SUM(o.amount),2) AS total_amount "
            "FROM orders o JOIN customers c ON c.id = o.customer_id "
            "GROUP BY c.city ORDER BY total_amount DESC",
            "演示模式：按城市统计订单与金额（内置规则）。",
        )
    if any(k in q for k in ("销售额", "营收", "总额", "多少钱", "金额")) and "orders" in names:
        return (
            "SELECT status, COUNT(*) AS order_count, ROUND(SUM(amount),2) AS total_amount "
            "FROM orders GROUP BY status ORDER BY total_amount DESC",
            "演示模式：按订单状态汇总金额（内置规则）。",
        )
    if any(k in q for k in ("订单", "单子")) and "orders" in names:
        return (
            "SELECT o.id, c.name AS customer, o.status, o.amount, o.created_at "
            "FROM orders o JOIN customers c ON c.id = o.customer_id "
            "ORDER BY o.created_at DESC LIMIT 20",
            "演示模式：最近 20 笔订单（内置规则）。",
        )
    if any(k in q for k in ("客户", "用户")) and "customers" in names:
        return (
            "SELECT id, name, city, level, created_at FROM customers ORDER BY id LIMIT 20",
            "演示模式：客户列表（内置规则）。",
        )
    if any(k in q for k in ("产品", "商品", "库存")) and "products" in names:
        return (
            "SELECT category, COUNT(*) AS sku_count, SUM(stock) AS total_stock "
            "FROM products GROUP BY category ORDER BY total_stock DESC",
            "演示模式：按品类统计库存（内置规则）。",
        )

    first = "orders" if "orders" in names else (sorted(names)[0] if names else None)
    if not first:
        raise ValueError("演示库中没有可用表")
    return f"SELECT * FROM {first} LIMIT 20", "演示模式：默认取前 20 行（内置规则）。"
