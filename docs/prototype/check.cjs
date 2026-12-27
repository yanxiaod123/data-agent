/* Optional prototype verification, kept separate from backend test dependencies.
   NODE_PATH=/tmp/dataagent-prototype-tools/node_modules node docs/prototype/check.cjs */
const { chromium } = require("playwright");
const path = require("path");
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath:
      process.env.CHROME_EXECUTABLE ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: true,
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      deviceScaleFactor: 1,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const base = "file://" + path.join(__dirname, "index.html");
    async function visit(hash) {
      const query = new URLSearchParams({
        page: "workspace",
        role: "user",
        state: "success",
        mode: "target",
        tab: "result",
      });
      for (const [key, value] of new URLSearchParams(hash))
        query.set(key, value);
      await page.goto(base + "#" + query);
      await page.reload();
      await page.waitForSelector(".page h1");
    }
    async function capture(name) {
      await page.screenshot({
        path: path.join(__dirname, "screens", name + ".png"),
        fullPage: true,
      });
    }
    await visit("page=workspace&role=user&state=success&mode=target");
    await capture("01-analysis");
    await page.getByRole("tab", { name: "依据", exact: true }).click();
    assert(await page.locator(".quote").isVisible());
    await page.getByRole("tab", { name: "查询详情", exact: true }).click();
    assert(
      await page
        .getByText("该账号未授予 SQL 查看权。", { exact: false })
        .isVisible(),
    );
    await page.getByRole("tab", { name: "结果", exact: true }).click();
    await page.getByRole("button", { name: "↓ 下载 CSV", exact: true }).click();
    assert(
      (await page.locator("#toast").textContent()).includes("没有导出权限"),
    );
    await visit("page=workspace&role=user&state=empty&mode=target");
    await capture("02-new-analysis");
    await page.locator(".scopebar button").first().click();
    for (const checkbox of await page
      .locator("#modal input[type=checkbox]")
      .all())
      await checkbox.uncheck();
    await page
      .getByRole("button", { name: "以此范围新建", exact: true })
      .click();
    assert(await page.locator("#modal").isVisible());
    await page.locator("#modal input[type=checkbox]").first().check();
    await page
      .getByRole("button", { name: "以此范围新建", exact: true })
      .click();
    await page
      .getByRole("textbox", { name: "分析问题" })
      .fill("<script>window.bad=true</script> 分析问题");
    await page.getByRole("button", { name: "发送分析" }).click();
    assert.equal(
      await page.locator(".user-message").textContent(),
      "<script>window.bad=true</script> 分析问题",
    );
    assert.equal(await page.evaluate(() => window.bad), undefined);
    await page.selectOption("#scenario", "running");
    await capture("03-running");
    await page.getByRole("button", { name: "取消任务", exact: true }).click();
    assert.equal(await page.locator("#scenario").inputValue(), "cancelling");
    await page
      .getByRole("button", { name: "模拟任务完成", exact: true })
      .click();
    assert.equal(await page.locator("#scenario").inputValue(), "cancelled");
    await visit("page=history&role=user");
    await capture("04-history");
    await page.getByRole("button", { name: "删除", exact: true }).click();
    assert(await page.getByRole("dialog").isVisible());
    await page.getByRole("button", { name: "取消", exact: true }).click();
    await visit("page=resources&role=admin");
    await capture("05-resources");
    assert.equal(
      await page.getByRole("button", { name: "会话历史", exact: true }).count(),
      0,
    );
    await page
      .getByRole("button", { name: "管理授权", exact: true })
      .first()
      .click();
    await capture("06-grants");
    await page.getByRole("button", { name: "取消", exact: true }).click();
    await visit("page=environment&role=admin");
    await capture("07-environment");
    await page.getByRole("button", { name: "暂停环境", exact: true }).click();
    await page.locator("#modal input").fill("例行维护");
    await page
      .getByRole("button", { name: "暂停环境", exact: true })
      .last()
      .click();
    assert(
      await page
        .getByRole("button", { name: "恢复环境", exact: true })
        .isVisible(),
    );
    await visit("page=members&role=admin");
    await capture("12-members");
    await visit("page=agents&role=admin");
    await capture("13-agent-versions");
    await page.getByRole("button", { name: "停用", exact: true }).click();
    assert(
      await page.getByRole("button", { name: "启用", exact: true }).isVisible(),
    );
    await visit("page=audit&role=auditor");
    await capture("08-audit");
    assert.equal(
      await page
        .getByRole("button", { name: "数据与知识", exact: true })
        .count(),
      0,
    );
    await visit("page=workspace&role=user&mode=current&state=success");
    await capture("09-current-mock");
    assert.equal(await page.locator(".evidence").count(), 0);
    await visit("page=workspace&role=user&state=revoked");
    await capture("10-scope-changed");
    assert.equal(await page.locator(".metrics").count(), 0);
    assert(await page.getByRole("textbox", { name: "分析问题" }).isDisabled());
    await page.selectOption("#project", "产品运营");
    assert.equal(await page.locator(".user-message").count(), 0);
    await visit("page=workspace&role=user&state=success");
    await page.setViewportSize({ width: 390, height: 844 });
    await capture("11-mobile");
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    console.log(
      "Prototype interactions, role boundaries, XSS escaping, mobile layout and 13 screenshots verified.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
