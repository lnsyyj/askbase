# askbase · 问数

> **让人用大白话问自己的数据库，AI 只读、不改，答案带出处。**

买家画像很清楚：一个不想写 SQL 的业务同事，加一个不想被叫去写 SQL 的开发者。

英文 `askbase` 用于 README、仓库与官网；面向国内用户的界面用「问数」。

---

## 这个骨架只做两屏

| 屏 | 内容 |
|---|---|
| **连接页** | 数据库地址 + 只读账号 + AI Key，点「测试连接」，显示「已识别 12 张表」 |
| **问答页** | 一个输入框；回答里永远带 **生成的 SQL / 查询结果 / 用到的表** |

第二屏里的「生成的 SQL」必须可见、可复制。它不是调试信息，是产品的信任凭证：用户能自己核对"它查的是不是我要的那张表"。

---

## 只读是三层，缺一层都不算只读

| 层 | 做法 | 作用 |
|---|---|---|
| 1 | 用户配置**只读账号**（只授 `SELECT`） | 唯一真正的保险，模型怎么绕都绕不过去 |
| 2 | SQL 解析白名单：单条 `SELECT`，禁 DDL / DML / 多语句 / 系统表 | 挡住"看起来是查询"的写入 |
| 3 | 超时 + 行数上限 + 库表白名单 | 挡住 `SELECT * FROM 十亿行表` |

**第二层不是保险，是降低误伤概率。** LLM 生成的 SQL 一定会出现没预想到的写法，最终兜底的永远是第一层。所以第一屏不是聊天框，是"请填只读账号"的表单。

## 发给 AI 的只有 schema，不是数据

默认只发送：表名、字段、类型、注释、枚举值，加最多 20 行脱敏样本（默认关闭）。界面上明说：

> 离开你机器的，只有表结构，不是你的数据。

API Key 与数据库密码只保存在服务端内存，不回传前端、不落盘。

---

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --reload --port 8000
```

打开 <http://localhost:8000>。

**零配置体验**：连接页点「用演示库试一下（无需配置）」→「测试连接」→「开始提问」→ 输入「每个城市的订单数和销售额」。此时没有调用任何大模型，用的是内置规则生成器，界面会标注「演示模式」。

接真实库时：选择 PostgreSQL / MySQL，填地址、库名、**只读账号**，再填任意 OpenAI 兼容的 `base_url` / Key / model（DeepSeek、通义、Moonshot 等兼容接口都可用）。

---

## 结构

```
app.py                 FastAPI 入口与 API
askbase/
  config.py            连接配置（凭据不回传）
  db.py                schema 提取、脱敏样本、受控执行
  guard.py             SQL 白名单 + 库表/行数限制
  llm.py               OpenAI 兼容接口，只发 schema
  demo.py              演示库 + 演示模式规则
static/                两屏前端
data/demo.db           首次启动自动生成（gitignore）
```

## API

- `POST /api/connections` — 测试连接、提取 schema，返回 `connection_id`（连接状态存服务端内存）
- `POST /api/ask` — `{connection_id, question}` → `generated_sql` / `rows` / `tables_used` / `schema_sent`

守卫拒绝时返回 `stage: "guard"` 与原始生成 SQL，便于核对模型哪里写错了。

---

## 定名前后要检查的三件事

花不超过一小时：npm 包名、GitHub org、`askbase.dev` 域名。名字可以改一次，但越早定越省事。

**已查（2026-12-14）**：

| 项 | 结果 |
|---|---|
| npm 包名 `askbase` | 未被占用（registry 404） |
| GitHub org `askbase` | 未被占用（404）；但**用户** `askbase` 已存在（2020 年注册，1 个公开仓库，基本闲置） |
| `askbase.dev` | **已被占用**，Cloudflare Access 私有站点；备选可看 `askbase.app` / `askbase.io` / `askbase.ai` |

取舍原则：三年后要做品牌，选 `spyglass`；三个月后要让别人装上去用，选 `askbase`。当前阶段是后者。

---

## 还没做（刻意不做）

- 用户账户、多连接持久化、连接加密
- 真正按 DB 用户权限做运行时降级（目前靠配置提示）
- 查询结果图表、自然语言追问上下文
- 任何写操作——这个产品的边界就是不写
