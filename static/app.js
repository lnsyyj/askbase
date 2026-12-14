const $ = (id) => document.getElementById(id);

const state = {
  connectionId: null,
  config: null,
  tableCount: 0,
  demoPath: null,
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function show(view) {
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === view));
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function setLoading(btn, loading) {
  if (loading) {
    if (btn.dataset.origin === undefined) btn.dataset.origin = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = "请稍候…";
  } else {
    btn.disabled = false;
    btn.innerHTML = btn.dataset.origin || "确定";
  }
}

/* ---------- 初始化 ---------- */
fetch("/api/health")
  .then((r) => r.json())
  .then((d) => { state.demoPath = d.demo_db; })
  .catch(() => {});

$("dialect").addEventListener("change", (e) => {
  const v = e.target.value;
  $("host-row").classList.toggle("hidden", v === "sqlite");
  $("port").placeholder = v === "mysql" ? "3306" : "5432";
  $("database").placeholder = v === "sqlite" ? "./data/demo.db" : "your_database";
  $("database-label").textContent = v === "sqlite" ? "数据库文件 / 库名" : "库名";
});

$("use-demo").addEventListener("click", () => {
  $("dialect").value = "sqlite";
  $("dialect").dispatchEvent(new Event("change"));
  $("database").value = state.demoPath || "./data/demo.db";
  $("username").value = "readonly_demo";
  $("ai_api_key").value = "";
  $("connect-error").textContent = "";
  $("database").focus();
});

/* ---------- 屏 1：测试连接 ---------- */
$("connect-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("test-btn");
  const err = $("connect-error");
  err.textContent = "";
  $("connect-result").classList.add("hidden");

  const config = {
    dialect: $("dialect").value,
    host: $("host").value.trim(),
    port: $("port").value ? Number($("port").value) : null,
    database: $("database").value.trim(),
    username: $("username").value.trim(),
    password: $("password").value,
    ai_base_url: $("ai_base_url").value.trim(),
    ai_api_key: $("ai_api_key").value.trim(),
    ai_model: $("ai_model").value.trim(),
    sample_rows: Number($("sample_rows").value || 0),
    max_rows: Number($("max_rows").value || 200),
    timeout_seconds: Number($("timeout_seconds").value || 10),
  };

  setLoading(btn, true);
  try {
    const resp = await fetch("/api/connections", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      err.textContent = data.error || "连接失败";
      return;
    }
    state.connectionId = data.connection_id;
    state.config = data.config;
    state.tableCount = data.table_count;

    $("table-count").textContent = data.table_count;
    $("connect-reminder").textContent = data.reminder;
    $("table-chips").innerHTML = data.tables
      .map((t) => `<span class="chip">${esc(t.name)} <small>${t.column_count} 列</small></span>`)
      .join("");
    $("schema-preview").textContent = data.schema_preview || "（无表）";
    $("connect-result").classList.remove("hidden");
  } catch (ex) {
    err.textContent = "无法连接服务：" + ex.message;
  } finally {
    setLoading(btn, false);
  }
});

$("go-ask").addEventListener("click", () => {
  const c = state.config || {};
  $("ask-sub").textContent = `答案永远带三样东西：生成的 SQL、查询结果、用到的表。`;
  const rows = [
    ["数据库", `${c.dialect} · ${c.database}`],
    ["主机", c.host ? `${c.host}${c.port ? ":" + c.port : ""}` : "本地文件"],
    ["账号", c.username || "（未填写）"],
    ["已识别表", String(state.tableCount)],
    ["AI 模型", c.ai_model || "—"],
    ["样本行", String(c.sample_rows ?? 0) + "（0 = 不发送数据行）"],
  ];
  $("conn-summary").innerHTML = rows
    .map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`)
    .join("");
  $("answer").classList.add("hidden");
  $("ask-error").classList.add("hidden");
  show("view-ask");
});

$("switch-db").addEventListener("click", () => show("view-connect"));

/* ---------- 屏 2：提问 ---------- */
async function ask(question) {
  const btn = $("ask-btn");
  const errBox = $("ask-error");
  errBox.classList.add("hidden");
  $("answer").classList.add("hidden");
  if (!question.trim()) return;

  setLoading(btn, true);
  try {
    const resp = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ connection_id: state.connectionId, question }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      errBox.innerHTML = `<strong>${esc(data.stage ? "[" + data.stage + "] " : "")}${esc(data.error || data.detail || "请求失败")}</strong>` +
        (data.generated_sql ? `<pre class="sql-block" style="margin-top:12px">${esc(data.generated_sql)}</pre>` : "");
      errBox.classList.remove("hidden");
      return;
    }

    $("answer-note").textContent =
      (data.demo_mode ? "演示模式：" : "") + (data.note || "已生成只读查询。") +
      "　SQL 可见可复制，请核对它查的是不是你要的表。";

    $("generated-sql").textContent = data.generated_sql;
    $("row-info").textContent = `${data.row_count} 行${data.truncated ? `（已达上限 ${state.config?.max_rows ?? ""}）` : ""}`;

    const columns = data.columns || [];
    const head = columns.map((c) => `<th>${esc(c)}</th>`).join("");
    const body = (data.rows || [])
      .map((row) => `<tr>${columns.map((c) => `<td>${esc(row[c])}</td>`).join("")}</tr>`)
      .join("");
    $("result-table").innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body || `<tr><td colspan="${Math.max(columns.length, 1)}">（无结果）</td></tr>`}</tbody>`;

    $("tables-used").innerHTML = (data.tables_used || [])
      .map((t) => `<span class="chip chip-accent">${esc(t)}</span>`)
      .join("") || `<span class="muted">未识别到表</span>`;

    $("schema-sent").textContent = data.schema_sent || "";
    $("answer").classList.remove("hidden");
  } catch (ex) {
    errBox.textContent = "请求失败：" + ex.message;
    errBox.classList.remove("hidden");
  } finally {
    setLoading(btn, false);
  }
}

$("ask-form").addEventListener("submit", (e) => {
  e.preventDefault();
  ask($("question").value);
});

$("question").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    ask($("question").value);
  }
});

document.querySelectorAll(".example").forEach((btn) => {
  btn.addEventListener("click", () => {
    $("question").value = btn.textContent.trim();
    $("question").focus();
  });
});

$("copy-sql").addEventListener("click", async () => {
  const text = $("generated-sql").textContent;
  try {
    await navigator.clipboard.writeText(text);
    $("copy-sql").textContent = "已复制 ✓";
  } catch {
    $("copy-sql").textContent = "复制失败";
  }
  setTimeout(() => { $("copy-sql").textContent = "复制 SQL"; }, 1600);
});
