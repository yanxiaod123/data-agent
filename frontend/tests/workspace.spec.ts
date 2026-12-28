import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
function fixture() {
  return JSON.parse(readFileSync("test-results/session.json", "utf8"));
}
async function connect(
  page: import("@playwright/test").Page,
  role = "analyst",
) {
  await page.goto(`/projects/${fixture().project_id}/analysis`);
  await page.getByLabel("开发会话凭据").fill(fixture().tokens[role]);
  await page.getByRole("button", { name: "连接工作空间 →" }).click();
  await expect(
    page.getByRole("button", { name: "退出", exact: true }),
  ).toBeVisible();
}
test("real project, submit, completion, history, deletion and memory-only credentials", async ({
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
  await expect(page.getByLabel("开发会话凭据")).toBeVisible();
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
  await page.getByRole("link", { name: "⚙ 运行环境" }).click();
  await page.getByLabel("修改原因").fill("前端验证配置");
  await page.getByRole("button", { name: "保存为新修订" }).click();
  await expect(page.getByText("配置已保存为新修订")).toBeVisible();
  await page.getByRole("link", { name: "◈ Agent 版本" }).click();
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "停用", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "启用", exact: true }),
  ).toBeVisible();
  await page.reload();
  await page.getByLabel("开发会话凭据").fill(fixture().tokens.admin);
  await page.getByRole("button", { name: "连接工作空间 →" }).click();
  await page.getByRole("link", { name: "◈ Agent 版本" }).click();
  await expect(
    page.getByRole("button", { name: "启用", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "启用", exact: true }).click();
  await page.getByRole("button", { name: "退出", exact: true }).click();
  await page.getByLabel("开发会话凭据").fill(fixture().tokens.auditor);
  await page.getByRole("button", { name: "连接工作空间 →" }).click();
  await page.getByRole("link", { name: "≡ 操作审计" }).click();
  await expect(page.getByRole("heading", { name: "操作审计" })).toBeVisible();
  await expect(page.getByRole("link", { name: "▦ 数据与知识" })).toHaveCount(0);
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
  await expect(
    page.getByText("当前没有可读取的来源，请联系项目管理员配置授权。"),
  ).toBeVisible();
  await expect(page.getByRole("cell", { name: "80", exact: true })).toHaveCount(
    0,
  );
  await page.goto(url);
  await page.getByLabel("开发会话凭据").fill(f.tokens.analyst);
  await page.getByRole("button", { name: "连接工作空间 →" }).click();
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
