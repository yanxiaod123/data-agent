"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const labels = {
  workspace: "分析工作台",
  history: "会话历史",
  assets: "我的产物",
  resources: "数据与知识",
  members: "成员与权限",
  environment: "运行环境",
  agents: "Agent 版本",
  audit: "操作审计",
};
const statuses = {
  success: "分析完成",
  empty: "新建分析",
  queued: "排队中",
  running: "执行中",
  cancelling: "取消中",
  cancelled: "已取消",
  failed: "执行失败",
  expired: "已超时",
  revoked: "来源权限已变更",
  noaccess: "无可用来源",
  budget: "额度不足",
};
const S = {
  page: "workspace",
  role: "user",
  project: "经营分析",
  state: "success",
  tab: "result",
  mode: "target",
  question:
    "2026 年华东区 4 月净销售额比 3 月下降了多少？按渠道拆开，并引用退款口径。",
  sources: ["销售月报", "财务制度库"],
  envPaused: false,
  agentEnabled: true,
  deleted: false,
  resourceEnabled: true,
};
const params = new URLSearchParams(location.hash.slice(1));
for (const k of ["page", "role", "state", "tab", "mode"])
  if (params.has(k)) S[k] = params.get(k);
if (!labels[S.page]) S.page = "workspace";
if (!["user", "admin", "auditor"].includes(S.role)) S.role = "user";
if (!statuses[S.state]) S.state = "success";
if (!["result", "evidence", "query"].includes(S.tab)) S.tab = "result";
let timer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").style.display = "block";
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").style.display = "none"), 3000);
}
function badge(text, style = "") {
  return `<span class="badge ${style}">${text}</span>`;
}
function button(text, action, style = "") {
  return `<button class="button ${style}" data-action="${action}">${text}</button>`;
}
function target() {
  return S.mode === "target";
}
function banner() {
  return `<div class="banner">${target() ? "目标体验预览 · 图表、文档证据与产物为设计示例，待 M4–M7 接入。" : "M1 / M2 对接视图 · 结果以模拟 worker 的返回为准，示例不执行真实查询。"}</div>`;
}
function scopebar() {
  return `<div class="scopebar"><span class="label">本次分析</span><button class="chip" data-action="scope">◈　${target() ? "业务分析助手" : "模拟分析助手"} <small>v1　⌄</small></button>${S.sources.map((x) => `<button class="chip" data-action="scope">${x.includes("制度") ? "▤" : "▦"}　${x}</button>`).join("")}<span class="scope">⊙　可见范围 · 华东</span></div>`;
}
function head(title, desc, actions = "") {
  return `<div class="pagehead"><div><div class="eyebrow">WORKSPACE / ${S.role === "user" ? "ANALYTICS" : "MANAGEMENT"}</div><h1>${title}</h1><p class="subtitle">${desc}</p></div>${actions}</div>`;
}
function composer() {
  let locked = [
    "queued",
    "running",
    "cancelling",
    "revoked",
    "noaccess",
  ].includes(S.state);
  return `<form id="composer" class="composer"><textarea aria-label="分析问题" placeholder="${locked ? "当前状态暂不可继续提问" : "继续追问，或描述你想完成的分析…"}" ${locked ? "disabled" : ""}></textarea><div class="composer-foot"><small>◈　${S.sources.length} 个来源　 ·　${["empty", "noaccess"].includes(S.state) ? "发送前可调整范围" : "当前会话范围已固定"}</small><button class="send" aria-label="发送分析" ${locked ? "disabled" : ""}>↑</button></div></form><div class="footnote">结论可通过数据与来源核验 · 当前均为原型示例</div>`;
}
function chart() {
  return `<div class="chart"><div class="row between"><h3>净销售额 · 渠道对比</h3><div class="legend"><span><i class="swatch" style="background:#d1dcc8"></i>3 月</span><span><i class="swatch" style="background:#397459"></i>4 月</span></div></div><svg viewBox="0 0 520 160" role="img" aria-label="直营由60降至45万元，经销由40降至35万元"><g stroke="#e9ede6" stroke-dasharray="3 4"><path d="M35 25H500M35 75H500M35 125H500"/></g><g fill="#8a9588" font-size="10"><text x="6" y="29">60</text><text x="6" y="79">30</text><text x="12" y="129">0</text></g><g fill="#d1dcc8"><rect x="100" y="25" width="48" height="100" rx="3"/><rect x="320" y="58.3" width="48" height="66.7" rx="3"/></g><g fill="#397459"><rect x="155" y="50" width="48" height="75" rx="3"/><rect x="375" y="66.7" width="48" height="58.3" rx="3"/></g><g fill="#4a6250" font-size="11" text-anchor="middle"><text x="124" y="18">60</text><text x="179" y="43">45</text><text x="344" y="51">40</text><text x="399" y="59">35</text><text x="151" y="150">直营</text><text x="371" y="150">经销</text></g></svg><div class="chartfoot"><span>2026 年 3–4 月 · 单位 万元</span><button data-action="tab:result">查看原始结果 ↗</button></div></div>`;
}
function answer() {
  return `<div class="assistant-head"><span class="assistant-logo">✳</span>DataAgent ${badge("已完成")}<time>今天 10:24</time></div><div class="answer"><h2>4 月净销售额环比下降 20%，<br>直营渠道贡献了 75% 的降幅。</h2><p>按已发布的净销售额口径，4 月华东区净销售额为 <b>80 万元</b>，较 3 月减少 20 万元。直营减少 15 万元，是本次变化的主要来源。<button class="cite" data-action="tab:result">Q1 ↗</button></p><div class="metrics"><div class="metric"><div class="label">4 月净销售额</div><div class="number">80 <small>万元</small></div><div class="delta">较上月减少 20 万元</div></div><div class="metric"><div class="label">环比变化</div><div class="number">−20<small>%</small></div><div class="delta">3 月基数 100 万元</div></div><div class="metric"><div class="label">直营下降贡献</div><div class="number">75<small>%</small></div><div class="delta">减少 15 万元</div></div></div>${chart()}<div class="insight">净销售额按当期已支付金额扣减当期已退款金额。<button class="cite" data-action="tab:evidence">D1 · 第 6 页 ↗</button><br>当前分解说明变化来自哪个渠道。退款是否造成销售下降，还需要更多证据。</div><div class="followups"><button data-action="prompt:只看直营渠道的变化">只看直营渠道 ↗</button><button data-action="prompt:继续核对退款相关数据">进一步核对退款 ↗</button></div></div>`;
}
function resultPanel() {
  return `<div class="paneltitle"><b>渠道销售对比</b>${badge("Q1")}</div><p>来源　销售月报 · 华东<br>净销售额 v3 / 2026-03 至 2026-04</p><div class="tablewrap" style="margin-top:17px"><table><thead><tr><th>渠道</th><th class="num">3 月</th><th class="num">4 月</th><th class="num">变化</th></tr></thead><tbody><tr><td>直营</td><td class="num">60</td><td class="num">45</td><td class="num">−15</td></tr><tr><td>经销</td><td class="num">40</td><td class="num">35</td><td class="num">−5</td></tr><tr class="total"><td>合计</td><td class="num">100</td><td class="num">80</td><td class="num">−20</td></tr></tbody></table></div><div class="detail-list"><div><span>金额单位</span>万元 · 人民币</div><div><span>数据截至</span>2026-05-01 00:00</div><div><span>时区</span>Asia/Shanghai</div><div><span>结果行数</span>3 行 · 完整结果</div></div><div style="margin-top:20px">${button("↓ 下载 CSV", "export", "small")}${badge("需单独导出权限", "neutral")}</div>`;
}
function evidencePanel() {
  return `<div class="paneltitle"><b>业务口径依据</b>${badge("D1")}</div><div class="document"><small>▤ 财务制度库 / 已发布版本</small><h3>销售收入与退款核算制度</h3><p>版本 refund-v2 · 第 6 页</p><div class="quote">净销售额以当期已支付金额扣减当期已退款金额计算，按渠道归属进行汇总。</div></div><p>引用固定到本次使用的文档版本。来源权限变化后，需要重新选择可用资料。</p><div class="detail-list"><div><span>计算指标</span>sales.net_amount</div><div><span>口径来源</span>财务制度 / 第 6 页</div></div>${button("定位引用页面 ↗", "document", "small")}`;
}
function queryPanel() {
  return `<div class="paneltitle"><b>查询与计算过程</b>${badge("Q1")}</div><p>示例查询 · 仅展示用户有权查看的内容</p><div class="detail-list"><div><span>地区限制</span>region = 华东</div><div><span>时间范围</span>[2026-03-01, 2026-05-01)</div><div><span>指标版本</span>net-v3</div></div><pre class="query">环比变化\n(80 − 100) / 100 = −20%\n\n直营下降贡献\n(60 − 45) / (100 − 80) = 75%</pre><p>该账号未授予 SQL 查看权。过滤条件与计算依据仍可核对。</p>`;
}
function panel() {
  return `<aside class="evidence"><div class="tabrow" role="tablist" aria-label="分析详情">${[
    ["result", "结果"],
    ["evidence", "依据"],
    ["query", "查询详情"],
  ]
    .map(
      ([k, v]) =>
        `<button role="tab" aria-selected="${S.tab === k}" class="${S.tab === k ? "active" : ""}" data-action="tab:${k}">${v}</button>`,
    )
    .join(
      "",
    )}</div><div class="panelbody" role="tabpanel">${S.tab === "evidence" ? evidencePanel() : S.tab === "query" ? queryPanel() : resultPanel()}</div></aside>`;
}
function statusContent() {
  const code = S.state;
  if (code === "running" || code === "queued" || code === "cancelling")
    return `<div class="assistant-head"><span class="assistant-logo">✳</span>DataAgent ${badge(statuses[code], "amber")}</div><div class="flow">${(target() ? ["核对制度口径", "查询授权数据", "对比渠道变化", "整理结论与依据"] : ["等待执行器领取", "读取授权测试数据", "保存模拟结果"]).map((x, i) => `<div class="step ${i > 1 ? "wait" : ""}"><span class="dot">${code === "queued" ? "·" : i === 0 ? "✓" : i === 1 ? "◌" : "·"}</span>${x}<small>${code === "queued" ? "等待中" : i === 0 ? "已完成" : i === 1 ? "执行中" : "待执行"}</small></div>`).join("")}</div><p class="subtitle">${code === "queued" ? "任务已保存，等待空闲执行器。" : code === "cancelling" ? "正在停止任务，确认结束前暂不能提交追问。" : "离开页面不会取消任务，可在会话历史中继续查看。"}</p><div style="margin-top:15px">${button(code === "cancelling" ? "等待停止确认" : "取消任务", "cancel", "small")} ${button("模拟任务完成", "finish", "small")}</div>`;
  const messages = {
    failed: [
      "查询暂未完成",
      "本次查询超时，尚未生成分析结论。可以缩小时间范围后重新提交。",
    ],
    expired: [
      "任务已超过执行时限",
      "已保留可用的成功历史，本次未完成的结果不会进入下一轮。",
    ],
    cancelled: [
      "任务已取消",
      "本次输入与未完成结果不会加入成功历史。可以继续提交新的问题。",
    ],
    revoked: [
      "当前会话的数据范围已变化",
      "原有答案、结果和引用已隐藏。请选择当前有权使用的来源，新建分析。",
    ],
    budget: [
      "当前可执行额度不足",
      "你已有 2 个活跃任务。可等待其中一个完成，或先取消不再需要的任务。",
    ],
  };
  const m = messages[code] || messages.failed;
  return `<div class="notice ${code === "revoked" ? "red" : ""}"><h3>${m[0]}</h3><p>${m[1]}</p><div style="margin-top:16px">${button(code === "revoked" ? "重新选择来源" : "新建一次分析", "scope", "small")}</div></div>`;
}
function emptyContent() {
  return `<div class="empty"><div class="emblem">✳</div><div class="eyebrow">FROM QUESTION TO EVIDENCE</div><h2>${S.state === "noaccess" ? "项目中还没有可用来源" : "今天，想弄清楚什么？"}</h2><p>${S.state === "noaccess" ? "当前账号尚未获授数据或知识读取权限。请联系项目管理员配置来源。" : "用一个问题开始，连接业务数据与知识。<br>每个数字，都能回到它的计算与依据。"}</p>${S.state !== "noaccess" ? `<div class="prompts"><button class="prompt" data-action="prompt:分析2026年4月华东净销售额的变化">↗　月度经营分析<small>比较本月与上月，找到变化来源</small></button><button class="prompt" data-action="prompt:查阅净销售额的退款核算口径">▤　核对业务口径<small>结合制度与文档理解指标定义</small></button></div>` : button("查看当前权限说明", "access", "small")}</div>`;
}
function workspace() {
  let full = S.state === "success" && target();
  return `${head(
    "把问题，变成有依据的结论。",
    "用业务语言提问，在统一口径下分析数据。",
    `<div class="preview"><label for="mode">设计视图</label><select id="mode"><option value="target" ${target() ? "selected" : ""}>完整目标体验</option><option value="current" ${!target() ? "selected" : ""}>当前 M1 / M2</option></select><select id="scenario" aria-label="任务状态">${Object.entries(
      statuses,
    )
      .map(
        ([k, v]) =>
          `<option value="${k}" ${S.state === k ? "selected" : ""}>${v}</option>`,
      )
      .join("")}</select></div>`,
  )}${banner()}${S.state === "revoked" || S.state === "noaccess" ? "" : scopebar()}<div class="${full ? "workspace" : ""}"><div class="thread">${["empty", "noaccess"].includes(S.state) ? emptyContent() : S.state === "revoked" ? statusContent() : `<div class="user-message">${esc(S.question)}</div>${S.state === "success" ? (target() ? answer() : `<div class="assistant-head"><span class="assistant-logo">✳</span>模拟分析助手 ${badge("已完成")}</div><div class="notice"><h3>模拟任务已完成，结果仅用于联调。</h3><p>本轮读取了授权测试数据。M2 返回 mock、text 和 sources，前端按返回字段展示，不生成真实业务结论。</p></div><div class="section-card"><table><thead><tr><th>region</th><th>amount</th></tr></thead><tbody><tr><td>华东</td><td>80</td></tr></tbody></table></div>`) : statusContent()}`}${composer()}</div>${full ? panel() : ""}</div>`;
}
function table(headers, rows) {
  return `<div class="tablewrap"><table><thead><tr>${headers.map((x) => `<th>${x}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((x) => `<td>${x}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function historyPage() {
  return `${head("会话历史", "回到上一次分析，保留每个问题的来源与上下文。", button("＋ 新建分析", "new", "primary"))}<div class="toolbar"><input class="search" id="search" placeholder="筛选当前页会话" aria-label="筛选会话"><span class="muted">当前项目 · 仅本人会话</span></div><div class="section-card">${table(
    ["会话", "状态", "Agent / 范围", "最近活动", "操作"],
    S.deleted
      ? []
      : [
          [
            "<b>2026 年 4 月渠道销售分析</b><br><small>目标示例标题 · 当前接口仅提供会话 ID</small>",
            badge("已完成"),
            "分析助手 v1<br><small>华东 · 2 个来源</small>",
            "今天 10:24",
            button("打开", "open", "small") +
              button("删除", "delete", "small danger"),
          ],
          [
            "本月经营数据核对",
            badge("执行中", "amber"),
            "模拟助手 v1<br><small>华东 · 销售月报</small>",
            "今天 09:56",
            button("查看进度", "open-running", "small"),
          ],
          [
            "受限会话",
            badge("范围已变化", "red"),
            "—",
            "—",
            button("重新选择来源", "scope", "small"),
          ],
        ],
  )}</div><p class="subtitle">当前接口没有会话标题和全文搜索。第一阶段使用中性会话编号与本地筛选，目标标题需后续扩展。</p>`;
}
function assets() {
  return `${head("我的产物", "从分析中沉淀的表格、图表与报告。")}${banner()}<div class="section-card">${table(
    ["产物", "所属分析", "生成时间", "访问状态", "操作"],
    [
      [
        "▦ 渠道销售对比.csv",
        "2026 年 4 月渠道销售分析",
        "今天 10:24",
        badge("仅本人"),
        button("预览", "asset-preview", "small") +
          button("下载", "export", "small"),
      ],
      [
        "▤ 经营分析摘要.pdf",
        "月度经营回顾",
        "2026-04-20",
        badge("文件已过期", "amber"),
        button("重新计算", "rerun", "small"),
      ],
    ],
  )}</div><p class="subtitle">产物管理由 M4 接入。查询权限和导出权限分别校验，历史数据不会自动刷新。</p>`;
}
function resources() {
  return `${head("数据与知识", "为项目配置可用来源，并按成员授予访问范围。", button("＋ 登记来源", "resource", "primary"))}<div class="statrow"><div class="stat"><span>已登记来源</span><strong>2</strong></div><div class="stat"><span>来源类型</span><strong>数据 + 知识</strong></div><div class="stat"><span>数据授权方式</span><strong>按动作授权</strong></div></div><div class="section-card"><div class="sectionhead"><h3>项目资源目录</h3>${badge("M1 可对接")}</div>${table(
    ["资源名称", "类型 / 版本", "状态", "更新时间", "操作"],
    [
      [
        "▦ 销售月报",
        "数据集 · sales-v1",
        badge(
          S.resourceEnabled ? "目录启用" : "已禁用",
          S.resourceEnabled ? "" : "neutral",
        ),
        "2026-04-28",
        button("管理授权", "grants", "small") +
          button(
            S.resourceEnabled ? "禁用" : "启用",
            "resource-toggle",
            "small",
          ),
      ],
      [
        "▤ 财务制度库",
        "知识库 · refund-v2",
        badge("目录启用"),
        "2026-04-25",
        button("管理授权", "grants-docs", "small"),
      ],
    ],
  )}</div><div class="banner" style="margin-top:20px">目录启用表示来源可进入授权目录。企业数据连接、只读执行和检索能力由后续连接器提供。</div>`;
}
function members() {
  return `${head("成员与权限", "配置管理、查数和审计分别授予。", button("＋ 添加已有用户", "member", "primary"))}<div class="section-card">${table(
    ["成员", "项目角色", "成员状态", "说明", "操作"],
    [
      [
        "林晓 / u-001",
        "分析师",
        badge("有效"),
        "数据访问由来源授权决定",
        button("编辑成员", "member", "small"),
      ],
      [
        "周明 / u-002",
        "项目管理员",
        badge("有效"),
        "可管理配置，无默认查数权",
        button("查看角色说明", "access", "small"),
      ],
      [
        "陈青 / u-003",
        "审计员",
        badge("有效"),
        "可查看操作元数据",
        button("编辑成员", "member", "small"),
      ],
    ],
  )}</div><p class="subtitle">添加成员需要本租户已存在的用户 ID。当前由受信任 CLI 创建身份，没有公开邀请与注册接口。</p>`;
}
function environment() {
  return `${head("运行环境", "管理项目执行限额、配置版本与资源生命周期。", `<div class="row">${badge(S.envPaused ? "已暂停" : "运行中", S.envPaused ? "amber" : "")}${badge("修订 r12", "neutral")}</div>`)}<div class="settings"><div class="section-card" style="margin-top:0"><div class="sectionhead"><h3>执行与存储配置</h3>${badge("M1 可对接")}</div><form id="environment-form"><div class="formgroup"><label for="run-time">单次任务执行上限 / 秒</label><input id="run-time" type="number" min="1" max="86400" value="300" required><small>包含排队时间，提交 Run 时固定。</small></div><div class="formgroup"><label for="query-time">单次查询上限 / 秒</label><input id="query-time" type="number" min="1" max="3600" value="30" required></div><div class="formgroup"><label for="storage">存储配置引用</label><input id="storage" value="private-default" required><small>使用服务端登记的引用标识。</small></div><div class="formgroup"><label for="change-reason">修改原因</label><input id="change-reason" placeholder="说明本次配置变更" required></div><div class="formgroup">${button("保存为新修订", "save-environment", "primary")}</div></form></div><div><div class="section-card" style="margin-top:0"><div class="statuscard"><h3>环境状态</h3><p>暂停后会拒绝新任务与受保护读取。已有任务由执行器扫描终结。</p><div style="margin-top:20px">${button(S.envPaused ? "恢复环境" : "暂停环境", "pause", S.envPaused ? "primary" : "danger")}</div></div></div><div class="section-card"><div class="sectionhead"><h3>配置历史</h3>${button("查看修订", "revisions", "small")}</div><div class="statuscard"><p>r12 · 调整查询时间上限<br>r11 · 更新模型使用策略<br>r10 · 初始化存储引用</p></div></div></div></div>`;
}
function agents() {
  return `${head("Agent 版本", "为项目启用团队共享的能力版本。", button("发布模拟版本", "publish", "primary"))}<div class="banner">当前 M2 仅发布固定 mock-v1 构建。真实 Agent 装配由 M3 接入，已发布版本不覆盖更新。</div><div class="section-card">${table(["名称", "版本", "构建", "项目状态", "操作"], [["模拟分析助手", "v1", '<span class="mono">mock-v1</span>', badge(S.agentEnabled ? "已启用" : "已停用", S.agentEnabled ? "" : "neutral"), button(S.agentEnabled ? "停用" : "启用", "agent-toggle", "small")]])}</div>`;
}
function audit() {
  return `${head("操作审计", "查看项目操作元数据，记录访问允许、拒绝和配置变更。")}<div class="row">${badge("审计员视图")}${badge("不包含问题正文、结果或凭证", "neutral")}</div><div class="section-card">${table(
    ["时间", "操作者", "操作", "对象", "结果"],
    [
      ["10:26:14", "林晓", "export", "artifact-a1", badge("动作被拒绝", "red")],
      ["10:24:02", "林晓", "run.succeeded", "run-r1", badge("允许")],
      ["10:23:20", "林晓", "scope.resolve", "project-p1", badge("允许")],
      [
        "09:10:35",
        "周明",
        "environment.write",
        "environment-e1",
        badge("允许"),
      ],
    ],
  )}</div>`;
}
function render() {
  const nav =
    S.role === "admin"
      ? ["resources", "members", "environment", "agents"]
      : S.role === "auditor"
        ? ["audit"]
        : ["workspace", "history", "assets"];
  if (!nav.includes(S.page)) S.page = nav[0];
  const icons = {
    workspace: "◫",
    history: "◷",
    assets: "▧",
    resources: "▦",
    members: "♧",
    environment: "⚙",
    agents: "◈",
    audit: "≡",
  };
  $("#app").innerHTML =
    `<div class="shell"><aside class="sidebar"><div class="brand"><span class="brandmark">✳</span><div>DataAgent<small>INSIGHT WITH EVIDENCE</small></div></div><div class="project"><span>▣</span><select id="project" aria-label="项目"><option ${S.project === "经营分析" ? "selected" : ""}>经营分析</option><option ${S.project === "产品运营" ? "selected" : ""}>产品运营</option></select></div>${S.role === "user" ? '<button class="new" data-action="new">＋　新建分析</button>' : '<div class="side-label">项目管理</div>'}<nav>${nav.map((k) => `<button data-action="nav:${k}" class="navbutton ${S.page === k ? "active" : ""}"><span class="icon">${icons[k]}</span>${labels[k]}${k === "assets" ? '<span class="counter">规划中</span>' : ""}</button>`).join("")}</nav>${S.role === "user" ? '<div class="side-label">最近分析</div><button class="recent" data-action="open">4 月渠道销售分析<br><small>今天 · 已完成</small></button><button class="recent" data-action="open-running">本月经营数据核对<br><small>今天 · 执行中</small></button>' : ""}<div class="sidebottom"><span class="secure">◉　项目空间已隔离</span><br>数据按当前成员权限访问<br>个人会话仅本人可见</div></aside><main class="main"><header class="topbar"><div class="breadcrumb"><select class="mobile-menu" id="mobile-nav" aria-label="页面导航">${nav.map((k) => `<option value="${k}" ${S.page === k ? "selected" : ""}>${labels[k]}</option>`).join("")}</select> 工作空间　/　${S.project}　/　<b>${labels[S.page]}</b></div><div class="topright"><span class="prototype">交互原型 · 示例数据</span><select id="role" aria-label="角色预览"><option value="user" ${S.role === "user" ? "selected" : ""}>业务用户</option><option value="admin" ${S.role === "admin" ? "selected" : ""}>项目管理员</option><option value="auditor" ${S.role === "auditor" ? "selected" : ""}>审计员</option></select><span class="avatar">${S.role === "admin" ? "周" : "林"}</span></div></header><div class="page">${S.project === "产品运营" && S.page !== "workspace" ? head(labels[S.page], "当前项目尚未配置资源。") + '<div class="empty"><h2>项目内容为空</h2><p>切换回经营分析可继续预览示例流程。</p></div>' : { workspace, history: historyPage, assets, resources, members, environment, agents, audit }[S.page]()}</div></main></div>`;
  historyHash();
}
function historyHash() {
  const p = new URLSearchParams();
  ["page", "role", "state", "tab", "mode"].forEach((k) => p.set(k, S[k]));
  window.history.replaceState(null, "", "#" + p);
}
function dialog(title, description, body, action, cta = "确认") {
  const d = $("#modal");
  d.setAttribute("aria-label", title);
  d.innerHTML = `<h2>${title}</h2><p class="subtitle">${description}</p><form id="dialog-form" data-confirm="${action}">${body}<footer>${button("取消", "close")}${button(cta, "confirm", "primary")}</footer></form>`;
  d.showModal();
}
function sourceDialog() {
  dialog(
    "选择分析范围",
    "变更 Agent 或来源将创建新会话，保留原会话。",
    `<label class="field" for="agent">Agent 版本</label><select id="agent"><option>分析助手 v1</option></select>${["销售月报", "财务制度库"].map((v, i) => `<label class="check"><input type="checkbox" name="source" value="${v}" ${S.sources.includes(v) ? "checked" : ""}><span>${i ? "▤" : "▦"}　${v}<small style="display:block;margin-top:6px">${i ? "可读取核算制度与页码引用" : "仅华东 · 已授权汇总字段"}</small></span></label>`).join("")}`,
    "scope",
    "以此范围新建",
  );
}
function action(a) {
  if (a.startsWith("nav:")) {
    S.page = a.slice(4);
    render();
    return;
  }
  if (a.startsWith("tab:")) {
    S.tab = a.slice(4);
    render();
    return;
  }
  if (a.startsWith("prompt:")) {
    const input = $("#composer textarea");
    input.value = a.slice(7);
    input.focus();
    return;
  }
  const actions = {
    new() {
      S.state = "empty";
      S.page = "workspace";
      render();
    },
    open() {
      S.page = "workspace";
      S.state = "success";
      render();
    },
    "open-running"() {
      S.page = "workspace";
      S.state = "running";
      render();
    },
    scope: sourceDialog,
    close() {
      $("#modal").close();
    },
    cancel() {
      S.state = S.state === "queued" ? "cancelled" : "cancelling";
      render();
      toast("取消请求已提交，等待执行器确认");
    },
    finish() {
      S.state = S.state === "cancelling" ? "cancelled" : "success";
      render();
    },
    export() {
      toast("当前用户没有导出权限。原型未生成下载文件。");
    },
    document() {
      dialog(
        "制度原文 · 第 6 页",
        "目标体验 · 固定到 refund-v2 版本",
        `<div class="quote">净销售额以当期已支付金额扣减当期已退款金额计算，按渠道归属进行汇总。</div><p class="subtitle">完整文档预览接口待 M6 接入。</p>`,
        "ack",
        "关闭",
      );
    },
    access() {
      toast("配置管理、数据访问和审计权限分别授予。");
    },
    delete() {
      dialog(
        "删除这段会话？",
        "删除后立即不可访问，执行器将清理相关内容。",
        '<p class="subtitle">本操作只影响此原型中的示例会话。</p>',
        "delete",
        "删除会话",
      );
    },
    "asset-preview"() {
      S.page = "workspace";
      S.state = "success";
      S.tab = "result";
      S.mode = "target";
      render();
    },
    rerun() {
      S.page = "workspace";
      S.state = "queued";
      render();
      toast("已按当前权限创建新的 Run");
    },
    resource() {
      dialog(
        "登记项目来源",
        "先登记引用，再启用目录并配置授权。",
        `<label class="field">名称</label><input name="name" required placeholder="如 销售月报"><label class="field">来源类型</label><select name="kind"><option>数据集</option><option>知识库</option></select><label class="field">来源版本</label><input name="version" required value="v1"><label class="field">连接器引用</label><input name="connector" required placeholder="connectors/sales"><label class="field">密钥引用</label><input name="secret" placeholder="secrets/sales">`,
        "resource",
        "登记来源",
      );
    },
    grants() {
      dialog(
        "销售月报 · 来源授权",
        "每次设置一个主体和一个动作，多个授权取约束交集。",
        `<label class="field">授权主体</label><select name="subject"><option>林晓 · 分析师</option><option>analyst · 项目角色</option></select><label class="field">动作</label><select name="action"><option>query · 查询</option><option>discover · 发现</option><option>export · 导出</option><option>view_sql · 查看 SQL</option></select><label class="field">效果</label><select><option>allow · 允许</option><option>deny · 显式拒绝</option></select><label class="field">region 行范围</label><input value="华东"><label class="field">允许列</label><input value="region, amount">`,
        "grant",
        "保存授权",
      );
    },
    "grants-docs"() {
      dialog(
        "财务制度库 · 来源授权",
        "知识来源使用 discover 与 read 动作。",
        '<label class="field">动作</label><select><option>read · 读取</option><option>discover · 发现</option></select>',
        "grant",
        "保存授权",
      );
    },
    "resource-toggle"() {
      S.resourceEnabled = !S.resourceEnabled;
      render();
      toast("目录状态已在原型中更新");
    },
    member() {
      dialog(
        "添加或编辑项目成员",
        "需要租户中已存在的用户 ID。",
        '<label class="field">用户 ID</label><input required placeholder="粘贴已有用户 UUID"><label class="field">角色</label><select><option>analyst · 分析师</option><option>admin · 配置管理员</option><option>auditor · 审计员</option><option>member · 成员</option></select><label class="field">成员状态</label><select><option>active · 有效</option><option>revoked · 撤销</option></select>',
        "member",
        "保存成员",
      );
    },
    pause() {
      dialog(
        S.envPaused ? "恢复运行环境？" : "暂停运行环境？",
        "状态变更会生成新的配置修订。",
        '<label class="field">修改原因</label><input required placeholder="说明变更原因">',
        "pause",
        S.envPaused ? "恢复环境" : "暂停环境",
      );
    },
    revisions() {
      dialog(
        "运行环境 · 配置修订",
        "每次修改保留操作者、状态、原因与配置。",
        table(
          ["修订", "说明"],
          [
            ["r12", "调整查询上限 · 周明"],
            ["r11", "更新模型策略 · 周明"],
            ["r10", "初始化配置 · 周明"],
          ],
        ),
        "ack",
        "关闭",
      );
    },
    publish() {
      dialog(
        "发布模拟 Agent 版本",
        "当前构建固定为 mock-v1。发布后不可覆盖。",
        '<label class="field">名称</label><input value="模拟分析助手" required><label class="field">版本</label><input value="v2" required>',
        "publish",
        "发布版本",
      );
    },
    "agent-toggle"() {
      S.agentEnabled = !S.agentEnabled;
      render();
      toast("版本状态已更新，现有会话不会自动切换版本");
    },
  };
  if (actions[a]) actions[a]();
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-action]");
  if (!b) return;
  e.preventDefault();
  if (b.dataset.action === "confirm") {
    const form = $("#dialog-form");
    if (form.reportValidity()) confirmDialog(form.dataset.confirm);
    return;
  }
  if (b.dataset.action === "save-environment") {
    const form = $("#environment-form");
    if (form.reportValidity())
      toast("原型校验通过。正式保存需提交 expected_revision 和修改原因。");
    return;
  }
  action(b.dataset.action);
});
function confirmDialog(a) {
  if (a === "scope") {
    const selected = [
      ...document.querySelectorAll("[name=source]:checked"),
    ].map((x) => x.value);
    if (!selected.length) {
      toast("至少选择一个已授权来源");
      return;
    }
    S.sources = selected;
    S.state = "empty";
    S.page = "workspace";
  }
  if (a === "delete") S.deleted = true;
  if (a === "pause") S.envPaused = !S.envPaused;
  $("#modal").close();
  render();
  if (!["scope", "ack"].includes(a)) toast("原型操作已确认 · 尚未向服务端保存");
}
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id === "composer") {
    const v = e.target.querySelector("textarea").value.trim();
    if (!v) {
      toast("请先输入问题");
      return;
    }
    S.question = v;
    S.state = "queued";
    render();
    toast("已模拟提交任务。可切换状态预览执行过程。");
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "role") {
    S.role = e.target.value;
    S.page =
      S.role === "user"
        ? "workspace"
        : S.role === "admin"
          ? "resources"
          : "audit";
    render();
  }
  if (e.target.id === "project") {
    S.project = e.target.value;
    S.question = "";
    S.sources = ["销售月报", "财务制度库"];
    S.tab = "result";
    S.state = S.project === "产品运营" ? "noaccess" : "empty";
    S.page =
      S.role === "user"
        ? "workspace"
        : S.role === "admin"
          ? "resources"
          : "audit";
    render();
    toast("已切换项目，当前分析上下文已清空");
  }
  if (e.target.id === "mode") {
    S.mode = e.target.value;
    render();
  }
  if (e.target.id === "scenario") {
    S.state = e.target.value;
    render();
  }
  if (e.target.id === "mobile-nav") {
    S.page = e.target.value;
    render();
  }
});
document.addEventListener("input", (e) => {
  if (e.target.id === "search")
    document
      .querySelectorAll("tbody tr")
      .forEach(
        (row) => (row.hidden = !row.textContent.includes(e.target.value)),
      );
});
render();
window.addEventListener("hashchange", () => {
  const p = new URLSearchParams(location.hash.slice(1));
  for (const k of ["page", "role", "state", "tab", "mode"])
    if (p.has(k)) S[k] = p.get(k);
  if (!labels[S.page]) S.page = "workspace";
  if (!["user", "admin", "auditor"].includes(S.role)) S.role = "user";
  if (!statuses[S.state]) S.state = "success";
  if (!["result", "evidence", "query"].includes(S.tab)) S.tab = "result";
  render();
});
