/* Verify the persistent, running experience environment without logging credentials. */
const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
(async () => {
  const dir = path.resolve(__dirname, "../../data/demo");
  const manifest = JSON.parse(
    fs.readFileSync(path.join(dir, "manifest.json"), "utf8"),
  );
  const accounts = JSON.parse(
    fs.readFileSync(path.join(dir, "logins.json"), "utf8"),
  );
  const verification = JSON.parse(
    fs.readFileSync(path.join(dir, "verification.json"), "utf8"),
  );
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      process.env.CHROME_EXECUTABLE ||
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  try {
    async function signIn(role, suffix) {
      const page = await browser.newPage({
        viewport: { width: 1440, height: 1000 },
      });
      await page.goto(
        `http://127.0.0.1:5173/projects/${manifest.project_id}/${suffix}`,
      );
      await page
        .getByLabel("账号", { exact: true })
        .fill(accounts[role].username);
      await page
        .getByLabel("密码", { exact: true })
        .fill(accounts[role].password);
      await page.getByRole("button", { name: "登录", exact: true }).click();
      return page;
    }
    const east = await signIn(
      "east",
      `conversations/${verification.east.conversation_id}`,
    );
    await east
      .getByRole("cell", { name: "***", exact: true })
      .first()
      .waitFor();
    assert.equal(
      await east.getByRole("cell", { name: "华北", exact: true }).count(),
      0,
    );
    await east.screenshot({
      path: path.join(dir, "east-workspace.png"),
      fullPage: true,
    });
    const national = await signIn(
      "national",
      `conversations/${verification.national.conversation_id}`,
    );
    await national
      .getByRole("cell", { name: "华北", exact: true })
      .first()
      .waitFor();
    await national.screenshot({
      path: path.join(dir, "national-workspace.png"),
      fullPage: true,
    });
    const admin = await signIn("admin", "settings/resources");
    await admin.getByRole("button", { name: "管理授权", exact: true }).click();
    await admin.getByRole("dialog").waitFor();
    await admin
      .getByRole("button", { name: "编辑", exact: true })
      .first()
      .waitFor();
    await admin.screenshot({
      path: path.join(dir, "permission-management.png"),
      fullPage: true,
    });
    const auditor = await signIn("auditor", "audit");
    await auditor
      .getByRole("heading", { name: "操作审计", exact: true })
      .waitFor();
    await auditor.locator("tbody tr").first().waitFor();
    assert.equal(
      await auditor.getByRole("link", { name: "▦ 数据与知识" }).count(),
      0,
    );
    console.log(
      "Live frontend verified for four roles: regional rows, field masking, nationwide rows, authorization editor and audit.",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
