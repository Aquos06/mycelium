import { expect, test } from "@playwright/test";

// Settings: what the gateway loaded, which keys are set, the app's own tab.

test.describe("settings", () => {
  test("/settings opens on models and shows the slots", async ({ page }) => {
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/settings\/models$/);
    const planner = page.getByRole("region", { name: "Planner" });
    await expect(planner.getByText("claude-sonnet-5-5")).toBeVisible();
    await expect(planner).toContainText("vllm (/model) shadows claude");
    await expect(page.getByLabel("Monthly budget")).toContainText("$4.37");
  });

  test("models: one dropdown per slot lists every provider's models, and a pick switches both", async ({ page }) => {
    await page.goto("/settings/models");
    await page.getByRole("button", { name: "Model for Consolidation" }).click();
    const list = page.getByRole("dialog", { name: "Models for Consolidation" });
    await expect(list.getByRole("group", { name: "claude models" }).getByRole("button")).toHaveCount(7);
    await list.getByRole("searchbox").fill("opus-5-5");
    await list.getByRole("button", { name: "claude-opus-5-5 on claude" }).click();
    const slot = page.getByRole("region", { name: "Consolidation" });
    await expect(page.getByRole("button", { name: "Model for Consolidation" })).toContainText("claude-opus-5-5");
    await expect(slot).toContainText("seed claude-haiku-5-5");
  });

  test("keys says which are set, never a value, and one can be set and removed here", async ({ page }) => {
    await page.goto("/settings/keys");
    await expect(page.locator("[data-key=ANTHROPIC_API_KEY]")).toContainText("set in .env");
    const openai = page.locator("[data-key=OPENAI_API_KEY]");
    await expect(openai).toContainText("not set");
    await openai.getByLabel("OPENAI_API_KEY key").fill("sk-test-123");
    await openai.getByRole("button", { name: "Save" }).click();
    await expect(openai).toContainText("set here");
    await expect(openai.getByLabel("OPENAI_API_KEY key")).toHaveValue("");
    await openai.getByRole("button", { name: "Remove OPENAI_API_KEY" }).click();
    await expect(openai).toContainText("not set");
  });

  test("the tabs navigate and this app's tab reads the gateway", async ({ page }) => {
    await page.goto("/settings/models");
    await page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /This app/ }).click();
    await expect(page).toHaveURL(/\/settings\/web$/);
    const main = page.getByRole("main");
    await expect(main.getByText("Hansen", { exact: true })).toBeVisible();
    await expect(main.getByText("open", { exact: true })).toBeVisible();
  });

  test("builder: choose the coder a build gets", async ({ page }) => {
    await page.goto("/settings/builder");
    const coders = page.getByRole("region", { name: "Coders" });
    await expect(coders.locator("[data-coder=mycelium]")).toContainText("default");
    await expect(coders.locator("[data-coder=claude_code]")).toContainText("set ANTHROPIC_API_KEY for the supervisor");
    await coders.getByRole("button", { name: "Use aider" }).click();
    await expect(coders.locator("[data-coder=aider]")).toContainText("default");
    await expect(coders.locator("[data-coder=mycelium]").getByRole("button", { name: "Use mycelium" })).toBeVisible();
  });

  test("an unknown tab is a 404", async ({ page }) => {
    const r = await page.goto("/settings/nope");
    expect(r?.status()).toBe(404);
  });
});
