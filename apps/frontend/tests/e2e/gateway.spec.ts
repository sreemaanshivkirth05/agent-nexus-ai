import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";

test.beforeAll(async () => {
  const gateway = process.env.NEXUS_E2E_GATEWAY_URL ?? "http://127.0.0.1:8000";
  const info = await fetch(new URL("/api/v1/info", gateway), { signal: AbortSignal.timeout(5000) });
  expect(info.ok).toBe(true);
  expect(await info.json()).toMatchObject({ service: "gateway", database_mode: "postgresql" });
});

test.beforeAll(async () => {
  const gateway = process.env.NEXUS_E2E_GATEWAY_URL ?? "http://127.0.0.1:8000";
  const info = await fetch(new URL("/api/v1/info", gateway), { signal: AbortSignal.timeout(5000) });
  expect(info.ok).toBe(true);
  expect(await info.json()).toMatchObject({ service: "gateway", database_mode: "postgresql" });
});

function account() {
  const id = randomUUID().slice(0, 8);
  return { username: `browser-${id}`, password: `Fixture ${randomUUID()} passphrase` };
}

async function authenticate(page: Page, identity: ReturnType<typeof account>, register = true) {
  await page.goto(register ? "/register" : "/login");
  await page.getByLabel("Username").fill(identity.username);
  await page.getByLabel("Password", { exact: true }).fill(identity.password);
  await page
    .getByRole("button", { name: register ? "Create account" : "Sign in", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Organizations", exact: true })).toBeVisible();
}

async function createOrg(page: Page, name: string) {
  await page.goto("/organizations");
  await expect(page.getByRole("status", { name: "Loading organizations" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Organizations", exact: true })).toBeVisible();
  const create = page.getByRole("button", { name: "Create organization", exact: true });
  if (!(await page.getByRole("heading", { name: "Create your first organization" }).isVisible())) {
    await create.click();
  }
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Slug", { exact: true }).fill(`test-${randomUUID().slice(0, 12)}`);
  await page
    .locator("form")
    .getByRole("button", { name: "Create organization", exact: true })
    .click();
  await expect(page).toHaveURL(/organizations\/[a-f0-9-]+\/workspaces\?setup=1$/);
  return new URL(page.url()).pathname.replace(/\/workspaces$/, "");
}

async function createWorkspace(page: Page, name: string) {
  await expect(page.getByRole("heading", { name: "Create your first workspace" })).toBeVisible();
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Slug", { exact: true }).fill("operations");
  await page.getByRole("button", { name: "Create workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
}

async function capture(page: Page, name: string) {
  if (process.env.NEXUS_CAPTURE_SCREENSHOTS !== "1") return;
  const folder = resolve("../../docs/screenshots/batch-4");
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: resolve(folder, name), animations: "disabled" });
}

async function captureAgent(page: Page, name: string) {
  if (process.env.NEXUS_CAPTURE_AGENT_SCREENSHOTS !== "1") return;
  const folder = resolve("../../docs/screenshots/batch-5");
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: resolve(folder, name), animations: "disabled" });
}

test("Batch 5 executes real LangGraph tasks, persists history and fences other tenants", async ({
  page,
  browser,
}) => {
  await authenticate(page, account());
  await page.getByRole("link", { name: "Agent Registry", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Quality Reviewer" })).toBeVisible();
  await expect(page.getByText("Deterministic test mode", { exact: true })).toBeVisible();
  await captureAgent(page, "agent-registry.png");
  await createOrg(page, "Nexus Operations");
  await createWorkspace(page, "Synthetic Analysis");
  await page.getByRole("link", { name: /Synthetic Analysis/ }).click();
  const marketplace = page.getByRole("link", { name: "MCP Marketplace", exact: true });
  await expect(marketplace).toBeVisible();
  const workspaceUrl = page.url();
  await marketplace.click();
  await discoverMcp(page, "Business Analytics");
  await enableMcp(page, ["calculate_numeric_summary"]);
  await page.goto(workspaceUrl);
  await page.getByRole("link", { name: "Task Workspace", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Task Workspace" })).toBeVisible();
  await page.getByLabel("Task objective").fill("Summarize today’s synthetic shipment counts");
  await page.getByLabel("Numbers, comma separated").fill("12, 18, 24");
  await expect(page.getByRole("button", { name: "Submit execution" })).toBeEnabled();
  await captureAgent(page, "task-workspace.png");
  await page.getByRole("button", { name: "Submit execution" }).click();
  await expect(page.getByRole("heading", { name: "Execution Details" })).toBeVisible();
  await expect(page.getByText(/Total 54/)).toBeVisible({ timeout: 24000 });
  await expect(page.getByText("Quality Reviewer · pass")).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Execution events" }).getByText("finished", { exact: true }),
  ).toBeVisible();
  const execution = new URL(page.url()).pathname;
  await captureAgent(page, "execution-details.png");
  await page.getByRole("link", { name: "Execution history" }).click();
  await expect(page).toHaveURL(/\/executions\/history$/);
  await page.reload();
  await expect(page.getByRole("table", { name: "Workspace executions" })).toBeVisible();
  await expect(page.getByRole("link", { name: /synthetic shipment counts/ })).toBeVisible();
  await captureAgent(page, "execution-history.png");
  const outsider = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await authenticate(outsider, account());
    await outsider.goto(execution);
    await expect(outsider.getByRole("alert")).toBeVisible();
    await expect(outsider.getByText(/Total 54/)).toHaveCount(0);
  } finally {
    await outsider.close();
  }

  await page.getByRole("link", { name: "New task", exact: true }).click();
  await page.getByLabel("Task objective").fill("Request a calculation requiring clarification");
  await page.getByRole("button", { name: "Submit execution" }).click();
  await expect(page.getByText("Awaiting clarification", { exact: true })).toBeVisible();
  await page.getByLabel("Clarification", { exact: true }).fill("Use the numbers provided here.");
  await page.getByLabel("Additional numbers").fill("10, 20");
  await page.getByRole("button", { name: "Resume execution" }).click();
  await expect(page.getByText(/Total 30/)).toBeVisible();

  await page.getByRole("link", { name: "New task", exact: true }).click();
  await page.getByLabel("Task objective").fill("Cancel this task while waiting for inputs");
  await page.getByRole("button", { name: "Submit execution" }).click();
  await expect(page.getByText("Awaiting clarification", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Cancel execution", exact: true }).click();
  await page.getByRole("button", { name: "Confirm cancellation", exact: true }).click();
  await expect(page.getByText("cancelled", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

async function captureMcp(page: Page, name: string) {
  if (process.env.NEXUS_CAPTURE_MCP_SCREENSHOTS !== "1") return;
  await page.getByRole("heading", { level: 1 }).scrollIntoViewIfNeeded();
  const folder = resolve("../../docs/screenshots/batch-6");
  await mkdir(folder, { recursive: true });
  await page.screenshot({ path: resolve(folder, name), animations: "disabled" });
}

async function discoverMcp(page: Page, label: string) {
  const response = page.waitForResponse(
    (response) =>
      response.url().includes("/mcp/servers/") &&
      response.url().endsWith("/refresh") &&
      response.status() === 200,
  );
  await page.getByRole("button", { name: `Discover ${label}` }).click();
  expect(await (await response).json()).toMatchObject({ status: "available" });
  await expect(page.getByRole("button", { name: `Discover ${label}` })).toBeEnabled();
}

async function enableMcp(page: Page, tools: string[]) {
  await page.getByRole("link", { name: "Tool Registry", exact: true }).click();
  for (const tool of tools) {
    const button = page.getByRole("button", { name: `Enable ${tool}`, exact: true });
    await button.click();
    await expect(page.getByRole("button", { name: `Disable ${tool}`, exact: true })).toBeEnabled();
  }
}

test("Batch 6 discovers and invokes genuine MCP tools across workspace screens", async ({
  page,
  browser,
}) => {
  await authenticate(page, account());
  await createOrg(page, "MCP Rental Operations");
  await createWorkspace(page, "Synthetic Fleet");
  await page.getByRole("link", { name: /Synthetic Fleet/ }).click();
  await expect(page.getByRole("link", { name: "MCP Marketplace", exact: true })).toBeVisible();
  const parent = new URL(page.url()).pathname;
  await page.getByRole("link", { name: "MCP Marketplace", exact: true }).click();
  for (const server of [
    "Business Analytics",
    "Business Database",
    "Document Processing",
    "Workspace Files",
  ]) {
    await discoverMcp(page, server);
  }
  await expect(page.getByText(/3 discovered.*0 enabled/).first()).toBeVisible();
  await captureMcp(page, "mcp-marketplace.png");
  await enableMcp(page, [
    "calculate_numeric_summary",
    "preview_dataset",
    "get_revenue_by_period",
    "extract_document_text",
  ]);
  await captureMcp(page, "tool-registry.png");
  await page.getByRole("link", { name: "Tool Playground", exact: true }).click();
  await page
    .getByLabel("Tool", { exact: true })
    .selectOption("analytics/calculate_numeric_summary");
  await page.getByLabel("numbers", { exact: true }).fill("12, 18, 24");
  await page.getByRole("button", { name: "Run tool", exact: true }).click();
  await expect(page.getByRole("region", { name: "Tool result" })).toContainText(/"total": 54/);
  await captureMcp(page, "tool-playground.png");
  await page.getByRole("link", { name: "Business Data Explorer", exact: true }).click();
  await page.getByLabel("Synthetic dataset name").fill("October rental fixtures");
  await page.getByRole("button", { name: "Generate dataset" }).click();
  await expect(page.getByRole("option", { name: /October rental fixtures/ })).toBeAttached();
  await page.getByRole("button", { name: "Inspect rows" }).click();
  await expect(page.getByRole("region", { name: "Tool result" })).toContainText("generator");
  await page.getByRole("button", { name: "View revenue" }).click();
  await expect(page.getByRole("region", { name: "Tool result" })).toContainText("2000.00");
  await captureMcp(page, "business-data-explorer.png");
  await page.getByRole("link", { name: "Document Library", exact: true }).click();
  await page.getByLabel("Workspace file").setInputFiles({
    name: "synthetic-handover.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Synthetic equipment handover for lift A."),
  });
  await page.getByRole("button", { name: "Upload document" }).click();
  await page.getByRole("button", { name: "Preview synthetic-handover.txt" }).click();
  await expect(page.getByRole("region", { name: "Tool result" })).toContainText(
    "Synthetic equipment handover for lift A.",
  );
  await captureMcp(page, "document-library.png");
  await page.goto(parent + "/executions");
  await page
    .getByLabel("Task objective")
    .fill("Calculate the total of supplied synthetic equipment counts");
  await page.getByLabel("Numbers, comma separated").fill("12, 18, 24");
  await page.getByRole("button", { name: "Submit execution" }).click();
  await expect(page.getByText(/Total 54/)).toBeVisible({ timeout: 24000 });
  await expect(page.getByText(/MCP analytics · calculate_numeric_summary · /)).toBeVisible();
  await expect(page.getByRole("list", { name: "Execution events" })).toContainText(
    "Streamable HTTP",
  );
  await captureMcp(page, "mcp-execution-details.png");
  await page.goto(parent + "/mcp/history");
  await expect(page.getByRole("table", { name: "Tool invocations" })).toContainText(
    "calculate_numeric_summary",
  );
  await expect(page.getByRole("link", { name: "Execution", exact: true })).toBeVisible();
  await captureMcp(page, "tool-execution-history.png");
  const outsider = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await authenticate(outsider, account());
    await outsider.goto(parent + "/mcp/history");
    await expect(outsider.getByText(/unavailable or you do not have access/i)).toBeVisible();
    await expect(outsider.getByRole("table", { name: "Tool invocations" })).toHaveCount(0);
  } finally {
    await outsider.close();
  }
  await page.getByRole("link", { name: "Tool Registry", exact: true }).click();
  await page.getByRole("button", { name: "Disable calculate_numeric_summary" }).click();
  await expect(
    page.getByRole("button", { name: "Enable calculate_numeric_summary" }),
  ).toBeEnabled();
  await page.getByRole("link", { name: "Tool Playground", exact: true }).click();
  await page
    .getByLabel("Tool", { exact: true })
    .selectOption("analytics/calculate_numeric_summary");
  await expect(page.getByRole("button", { name: "Run tool", exact: true })).toBeDisabled();
  await page.goto(parent + "/mcp");
  await page.getByRole("button", { name: "Disable Business Analytics", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Enable Business Analytics", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Enable Business Analytics", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Disable Business Analytics", exact: true }),
  ).toBeEnabled();
});

test("onboards, switches tenants, edits a workspace, and reads real audit history", async ({
  page,
  context,
}) => {
  await authenticate(page, account());
  const first = await createOrg(page, "Platform Operations");
  await createWorkspace(page, "Gateway Reliability");
  await page.getByRole("link", { name: /Gateway Reliability/ }).click();
  await page.getByRole("button", { name: "Edit workspace" }).click();
  const edit = page.getByRole("dialog", { name: "Edit workspace" });
  await edit.getByLabel("Name", { exact: true }).fill("Reliability Console");
  await edit.getByRole("button", { name: "Save workspace" }).click();
  await expect(page.getByRole("heading", { name: "Reliability Console" })).toBeVisible();
  const second = await createOrg(page, "Delivery Engineering");
  await createWorkspace(page, "Delivery Workspace");
  await expect(page.getByRole("link", { name: /Reliability Console/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Switch organization" }).click();
  await page.getByRole("menuitem", { name: "Platform Operations" }).click();
  await expect(page).toHaveURL(new RegExp(`${first}$`));
  await expect(page.getByRole("link", { name: /Reliability Console/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Delivery Workspace/ })).toHaveCount(0);
  await expect(page.getByText("workspace.updated", { exact: true })).toBeVisible();
  const secondTab = await context.newPage();
  await Promise.all([page.reload(), secondTab.goto(second)]);
  await expect(page.getByRole("heading", { name: "Command Center" })).toBeVisible();
  await expect(secondTab.getByRole("heading", { name: "Delivery Engineering" })).toBeVisible();
  await secondTab.close();
  await expect(page.getByRole("link", { name: /Reliability Console/ })).toBeVisible();
  await capture(page, "command-center.png");
  await page.getByRole("link", { name: "Audit Logs", exact: true }).click();
  await expect(page.getByRole("table", { name: "Organization audit events" })).toBeVisible();
  await expect(page.getByText("workspace.updated", { exact: true })).toBeVisible();
  await page.getByText("View event", { exact: true }).first().click();
  await expect(page.getByRole("button", { name: "Copy audit request ID" })).toBeVisible();
  await capture(page, "audit-logs.png");
});

test("enforces unauthorized and viewer permissions with real invitations", async ({
  page,
  browser,
}) => {
  await authenticate(page, account());
  const org = await createOrg(page, "Access Review");
  await createWorkspace(page, "Review Board");
  const viewer = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await authenticate(viewer, account());
    await viewer.goto("/security");
    const uuid = await viewer
      .getByRole("button", { name: "Copy user UUID" })
      .locator("..")
      .locator("code")
      .textContent();
    expect(uuid).toBeTruthy();
    await viewer.goto(org);
    await expect(viewer.getByRole("heading", { name: "Organization unavailable" })).toBeVisible();
    await page.getByRole("link", { name: "Invitations", exact: true }).click();
    async function invite() {
      await page.getByRole("button", { name: "Create invitation" }).click();
      const modal = page.getByRole("dialog", { name: "Create invitation" });
      await modal.getByLabel("Recipient user UUID").fill(uuid!);
      await modal.getByLabel("Role", { exact: true }).selectOption("viewer");
      await modal.getByRole("button", { name: "Create invitation" }).click();
      await expect(modal.getByText("Local development delivery")).toBeVisible();
      const token = await modal.locator("code").textContent();
      expect(token).toBeTruthy();
      await modal.getByRole("button", { name: "Done" }).click();
      return token!;
    }
    const revoked = await invite();
    await page.getByRole("button", { name: "Revoke invitation", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Revoke invitation" })
      .getByRole("button", { name: "Revoke invitation" })
      .click();
    await expect(page.getByRole("cell", { name: "revoked", exact: true })).toBeVisible();
    const permitted = await invite();
    await viewer.goto("/accept-invitation");
    await viewer.getByLabel("Invitation token").fill(revoked);
    await viewer.getByRole("button", { name: "Accept invitation" }).click();
    await expect(viewer.getByRole("alert")).toBeVisible();
    await viewer.getByLabel("Invitation token").fill(permitted);
    await viewer.getByRole("button", { name: "Accept invitation" }).click();
    await viewer.getByRole("link", { name: /Access Review/ }).click();
    await expect(viewer.getByRole("heading", { name: "Command Center" })).toBeVisible();
    await expect(viewer.getByRole("link", { name: "Members", exact: true })).toHaveCount(0);
    await expect(viewer.getByText("Recent audit events")).toHaveCount(0);
    await viewer.goto(`${org}/members`);
    await expect(viewer.getByText("Access restricted")).toBeVisible();
    await viewer.goto(`${org}/workspaces`);
    await expect(viewer.getByRole("link", { name: "Review Board" })).toBeVisible();
    await expect(viewer.getByRole("button", { name: "Create workspace" })).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("cell", { name: "accepted", exact: true })).toBeVisible();
  } finally {
    await viewer.close();
  }
});

test("refreshes an aging session, revokes another session, changes password, and logs out", async ({
  page,
  browser,
}) => {
  const identity = account();
  await authenticate(page, identity);
  const other = await browser.newPage({ baseURL: new URL(page.url()).origin });
  try {
    await authenticate(other, identity, false);
    await page.goto("/security");
    await page.getByRole("tab", { name: "Sessions", exact: true }).click();
    await expect(page.getByRole("table", { name: "Active sessions" }).getByRole("row")).toHaveCount(
      3,
    );
    const refreshed = page.waitForResponse(
      (response) => response.url().endsWith("/auth/refresh") && response.status() === 200,
    );
    await page.clock.setFixedTime(Date.now() + 1000 * 60 * 10);
    await page.getByRole("button", { name: /^Revoke session / }).click();
    await page
      .getByRole("dialog", { name: "Revoke session" })
      .getByRole("button", { name: "Revoke session" })
      .click();
    await refreshed;
    await expect(page.getByText("Session revoked.")).toBeVisible();
    await other.reload();
    await expect(other).toHaveURL(/\/login$/);
    await page.getByRole("tab", { name: "Account", exact: true }).click();
    await page.getByRole("button", { name: "Change password", exact: true }).click();
    const popup = page.getByRole("dialog", { name: "Change password" });
    await popup.getByLabel("Current password").fill(identity.password);
    const replacement = `Fixture ${randomUUID()} replacement`;
    await popup.getByLabel("New password").fill(replacement);
    await popup.getByRole("button", { name: "Change password and sign out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await authenticate(page, { ...identity, password: replacement }, false);
    await page.getByRole("button", { name: "Account menu" }).click();
    await page.getByRole("menuitem", { name: "Sign out", exact: true }).click();
    await expect(page).toHaveURL(/\/login$/);
    await page.goto("/security");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "Profile & Security" })).toHaveCount(0);
  } finally {
    await other.close();
  }
});

test("renders responsive navigation and reports an unavailable connection", async ({
  page,
  context,
}) => {
  await authenticate(page, account());
  const org = await createOrg(page, "Service Operations");
  await createWorkspace(page, "Service Health");
  const viewports = [
    { width: 1440, height: 900 },
    { width: 1280, height: 800 },
    { width: 820, height: 1000 },
    { width: 390, height: 844 },
  ];
  async function verifyWidths() {
    for (const viewport of viewports) {
      await page.setViewportSize(viewport);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true);
    }
  }
  await verifyWidths();
  const navButton = page.getByRole("button", { name: "Open navigation" });
  await navButton.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch organization" })).toBeFocused();
  await capture(page, "mobile-navigation.png");
  await page.getByRole("link", { name: "System Health" }).click();
  await expect(page.getByRole("heading", { name: "System Health" })).toBeVisible();
  await expect(page.getByText("PostgreSQL mode", { exact: true })).toBeVisible();
  for (const theme of ["dark", "light"]) {
    if (theme === "light") await page.getByRole("button", { name: "Toggle theme" }).click();
    const accessibility = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
      .analyze();
    expect(accessibility.violations.map((violation) => violation.id)).toEqual([]);
  }
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await context.setOffline(true);
  try {
    await page.getByRole("button", { name: "Check now" }).click();
    await expect(page.getByText("Unavailable", { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/Browser offline/)).toBeVisible();
    await expect(page.getByText(/Browser offline/)).toBeVisible();
  } finally {
    await context.setOffline(false);
  }
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("Healthy", { exact: true }).first()).toBeVisible();
  for (const [route, heading] of [
    [org + "/workspaces", "Workspaces"],
    [org + "/members", "Members"],
    [org + "/invitations", "Invitations"],
    [org + "/audit", "Audit Logs"],
    [org + "/settings", "Organization settings"],
    ["/security", "Profile & Security"],
  ]) {
    await page.goto(route);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    await verifyWidths();
  }
});
