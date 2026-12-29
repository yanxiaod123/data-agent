import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
function fixture() {
  return JSON.parse(readFileSync("test-results/session.json", "utf8"));
}
async function connect(
  page: import("@playwright/test").Page,
  role = "analyst",
) {
  await page.goto(`/projects/${fixture().project_id}/analysis/new`);
  await page
    .getByLabel("账号", { exact: true })
    .fill(fixture().accounts[role].username);
  await page
    .getByLabel("密码", { exact: true })
    .fill(fixture().accounts[role].password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "退出", exact: true }),
  ).toBeVisible();
}
test("real project, submit, completion, history, deletion and HttpOnly session", async ({
  page,
}) => {
  await connect(page);
  await page.getByLabel("Agent 版本").selectOption(fixture().agent_id);
  await page.getByLabel("▦ 销售月报").check();
  await page
    .getByRole("textbox", { name: "分析问题" })
    .fill("核对当前华东数据");
  await page.getByRole("button", { name: "发送分析 ↑" }).click();
  await expect(page).toHaveURL(/conversations\//);
  await expect(
    page.getByText("模拟任务已完成，结果仅用于联调。").first(),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", { name: "123456", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("cell", { name: "hidden", exact: true }),
  ).toHaveCount(0);
  await page.screenshot({ path: "test-results/workspace.png", fullPage: true });
  await page.getByRole("link", { name: "◷ 会话历史" }).click();
  await page.getByRole("button", { name: "刷新列表" }).click();
  await expect(page.getByRole("link", { name: "打开会话" })).toBeVisible();
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "删除", exact: true }).click();
  await expect(page.getByRole("link", { name: "打开会话" })).toHaveCount(0);
  await page.reload();
  await expect(
    page.getByRole("button", { name: "退出", exact: true }),
  ).toBeVisible();
  const cookies = await page.context().cookies();
  expect(cookies.find((c) => c.name === "data_agent_session")?.httpOnly).toBe(
    true,
  );
  expect(
    await page.evaluate(() => [localStorage.length, sessionStorage.length]),
  ).toEqual([0, 0]);
});
test("admin forms, persisted disabled versions, and member/audit boundaries", async ({
  page,
}) => {
  await connect(page, "admin");
  await page.getByRole("link", { name: "▦ 数据与知识" }).click();
  await page.getByRole("button", { name: "编辑", exact: true }).click();
  await expect(page.getByLabel("连接器引用")).toHaveValue("fixtures/sales");
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  await page.getByRole("link", { name: "⚙ 项目运行配置" }).click();
  await page.getByLabel("修改原因").fill("前端验证配置");
  await page.getByRole("button", { name: "保存为新修订" }).click();
  await expect(page.getByText("配置已保存为新修订")).toBeVisible();
  await page.getByRole("link", { name: "◈ 模拟 Agent 版本" }).click();
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "停用", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "启用", exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "退出", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "◈ 模拟 Agent 版本" }).click();
  await expect(
    page.getByRole("button", { name: "启用", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "启用", exact: true }).click();
  await page.getByRole("button", { name: "退出", exact: true }).click();
  await page
    .getByLabel("账号", { exact: true })
    .fill(fixture().accounts.auditor.username);
  await page
    .getByLabel("密码", { exact: true })
    .fill(fixture().accounts.auditor.password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("link", { name: "≡ 操作审计" }).click();
  await expect(page.getByRole("heading", { name: "操作审计" })).toBeVisible();
  await expect(page.getByRole("link", { name: "▦ 数据与知识" })).toHaveCount(0);
  await expect(page.locator(".sidebar nav a")).toHaveCount(1);
  await expect(page.locator(".sidebar .new")).toHaveCount(0);
  await page.goto(`/projects/${fixture().project_id}/analysis/new`);
  await expect(page).toHaveURL(/\/audit$/);
  await expect(page.getByRole("heading", { name: "操作审计" })).toBeVisible();
  await page.goto(`/projects/${fixture().project_id}/conversations`);
  await expect(
    page.getByText("当前页面不可用，或你没有访问此操作的权限。"),
  ).toBeVisible();
});

test("project changes clear results and a live permission change hides completed content", async ({
  page,
  request,
}) => {
  const f = fixture();
  await connect(page);
  await page.getByLabel("Agent 版本").selectOption(f.agent_id);
  await page.getByLabel("▦ 销售月报").check();
  await page.getByRole("textbox", { name: "分析问题" }).fill("权限变更测试");
  await page.getByRole("button", { name: "发送分析 ↑" }).click();
  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  const url = page.url();
  await page
    .getByLabel("项目", { exact: true })
    .selectOption(f.other_project_id);
  await expect(page.getByRole("heading", { name: "分析工作台" })).toBeVisible();
  await page.locator(".sidebar .new").click();
  await expect(
    page.getByText("当前没有可读取的来源，请联系项目管理员配置授权。"),
  ).toBeVisible();
  await expect(page.getByRole("cell", { name: "80", exact: true })).toHaveCount(
    0,
  );
  await page.goto(url);

  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  const grant = {
    subject_kind: "user",
    subject_id: f.user_id,
    action: "query",
    effect: "deny",
  };
  try {
    const result = await request.put(
      `http://127.0.0.1:18000/v1/projects/${f.project_id}/resources/${f.resource_id}/grants`,
      { headers: { Authorization: `Bearer ${f.tokens.control}` }, data: grant },
    );
    expect(result.ok()).toBeTruthy();
    await expect(
      page.getByRole("heading", { name: "此会话当前不可访问" }),
    ).toBeVisible({ timeout: 10000 });
    await expect(
      page.getByRole("cell", { name: "80", exact: true }),
    ).toHaveCount(0);
  } finally {
    await request.put(
      `http://127.0.0.1:18000/v1/projects/${f.project_id}/resources/${f.resource_id}/grants`,
      {
        headers: { Authorization: `Bearer ${f.tokens.control}` },
        data: {
          ...grant,
          effect: "allow",
          constraints: {
            rows: [{ field: "region", values: ["华东"] }],
            columns: ["region", "amount"],
            masked_columns: [],
          },
        },
      },
    );
  }
});

test("an accepted submission with a lost response retries the original idempotency key", async ({
  page,
}) => {
  await connect(page);
  const f = fixture();
  const keys: string[] = [];
  let first = true;
  await page.route("**/v1/conversations/*/runs", async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    keys.push(route.request().headers()["idempotency-key"]);
    if (first) {
      first = false;
      await route.fetch();
      await route.abort("failed");
    } else await route.continue();
  });
  await page.getByLabel("Agent 版本").selectOption(f.agent_id);
  await page.getByLabel("▦ 销售月报").check();
  await page
    .getByRole("textbox", { name: "分析问题" })
    .fill("原请求网络恢复测试");
  await page.getByRole("button", { name: "发送分析 ↑" }).click();
  await expect(
    page.getByRole("button", { name: "使用原请求重试" }),
  ).toBeVisible();
  await expect(page.getByRole("textbox", { name: "分析问题" })).toHaveAttribute(
    "readonly",
    "",
  );
  await page.getByRole("button", { name: "使用原请求重试" }).click();
  await expect(page).toHaveURL(/conversations\/.+\?run=/);
  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  expect(keys).toHaveLength(2);
  expect(keys[0]).toEqual(keys[1]);
  const box = await page.locator(".composer").boundingBox();
  const result = await page
    .getByRole("cell", { name: "80", exact: true })
    .boundingBox();
  expect(box!.y).toBeGreaterThan(result!.y + result!.height);
});

test("workbench resumes the existing analysis while New opens a blank composer", async ({
  page,
}) => {
  await connect(page);
  await page.getByLabel("Agent 版本").selectOption(fixture().agent_id);
  await page.getByLabel("▦ 销售月报").check();
  await page
    .getByRole("textbox", { name: "分析问题" })
    .fill("区分工作台和新建入口");
  await page.getByRole("button", { name: "发送分析 ↑" }).click();
  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  const conversationUrl = page.url().split("?")[0];
  let creations = 0;
  page.on("request", (req) => {
    if (
      req.method() === "POST" &&
      /\/projects\/[^/]+\/conversations$/.test(req.url())
    )
      creations++;
  });
  await page.getByRole("link", { name: "◫ 分析工作台" }).click();
  await expect(page.getByRole("heading", { name: "分析工作台" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "分析问题" })).toHaveCount(0);
  await page.getByRole("link", { name: "继续当前分析 →" }).click();
  await expect(page).toHaveURL(conversationUrl);
  await expect(
    page.getByRole("cell", { name: "80", exact: true }),
  ).toBeVisible();
  await page.locator(".sidebar .new").click();
  await expect(page).toHaveURL(/\/analysis\/new$/);
  await expect(page.getByRole("textbox", { name: "分析问题" })).toHaveValue("");
  await expect(page.getByRole("cell", { name: "80", exact: true })).toHaveCount(
    0,
  );
  expect(creations).toBe(0);
});

test("bad passwords are rejected, password change invalidates other sessions, logout persists", async ({
  page,
  browser,
}) => {
  const f = fixture();
  await page.goto(`/projects/${f.project_id}/audit`);
  await page
    .getByLabel("账号", { exact: true })
    .fill(f.accounts.auditor.username);
  await page.getByLabel("密码", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(
    page.getByText("账号或密码不正确，或登录暂不可用。多次失败后请稍后重试。"),
  ).toBeVisible();
  await page
    .getByLabel("密码", { exact: true })
    .fill(f.accounts.auditor.password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await expect(page.getByRole("heading", { name: "操作审计" })).toBeVisible();
  const other = await browser.newContext();
  const second = await other.newPage();
  try {
    await connect(second, "auditor");
    await page.getByRole("button", { name: "修改密码", exact: true }).click();
    await page
      .getByLabel("当前密码", { exact: true })
      .fill(f.accounts.auditor.password);
    const updated = f.accounts.auditor.password + "-updated";
    await page.getByLabel("新密码", { exact: true }).fill(updated);
    await page.getByLabel("确认新密码").fill(updated + "mismatch");
    await page.getByRole("button", { name: "保存新密码" }).click();
    await expect(page.getByText("两次新密码不一致。")).toBeVisible();
    await page.getByLabel("确认新密码").fill(updated);
    await page.getByRole("button", { name: "保存新密码" }).click();
    await expect(
      page.getByRole("heading", { name: "登录工作空间" }),
    ).toBeVisible();
    await second.reload();
    await expect(
      second.getByRole("heading", { name: "登录工作空间" }),
    ).toBeVisible();
    await page
      .getByLabel("账号", { exact: true })
      .fill(f.accounts.auditor.username);
    await page
      .getByLabel("密码", { exact: true })
      .fill(f.accounts.auditor.password);
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(
      page.getByText(
        "账号或密码不正确，或登录暂不可用。多次失败后请稍后重试。",
      ),
    ).toBeVisible();
    await page.getByLabel("密码", { exact: true }).fill(updated);
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(page.getByRole("heading", { name: "操作审计" })).toBeVisible();
    await page.getByRole("button", { name: "退出", exact: true }).click();
    await page.reload();
    await expect(
      page.getByRole("heading", { name: "登录工作空间" }),
    ).toBeVisible();
  } finally {
    await other.close();
  }
});
