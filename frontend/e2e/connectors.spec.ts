import { expect, test } from "@playwright/test";

// Connectors: outside services Main can use. Added from the chat or from Settings; a token goes into a field, never
// into the chat.

test("a connector asked for in chat is connected from the form under the reply, and is then in Settings", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "one viewport is enough for the flow");
  await page.goto("/chat/web");
  const box = page.getByRole("textbox").first();
  await box.fill("connect my GitHub");
  await box.press("Enter");
  const card = page.getByRole("region", { name: "Connect github" });
  await expect(card).toContainText("api.githubcopilot.com");
  const token = card.getByLabel("github token");
  await expect(token).toHaveAttribute("type", "password");
  await token.fill("ghp_exampleexampleexample");
  await card.getByRole("button", { name: "Connect" }).click();
  await expect(card).toContainText("Connected · 3 tools");
  await expect(token).toHaveValue("");

  await card.getByRole("link", { name: /All connectors/ }).click();
  await expect(page).toHaveURL(/\/settings\/connectors$/);
  const row = page.locator("[data-connector-row=github]");
  await expect(row).toContainText("Connected");
  await row.getByRole("button", { name: /^github/ }).click();
  await row.getByRole("checkbox", { name: "Let Main run create_issue" }).click(); // ticked once the gateway says so, not before
  await expect(row.getByRole("checkbox", { name: "Let Main run create_issue" })).toBeChecked();
});

test("Settings lists the connectors, and one that signs in is added from there", async ({ page }) => {
  await page.goto("/settings/connectors");
  await expect(page.locator("[data-connector-row=calendar]")).toContainText("3 tools");
  await expect(page.locator("[data-connector-row=notes]")).toContainText("Not answering");
  const form = page.getByRole("form", { name: "Add a connector" });
  await form.getByLabel("Name").fill("notion");
  await form.getByLabel("Address").fill("https://mcp.notion.com/mcp");
  await form.getByRole("button", { name: "Next" }).click();
  const popup = page.waitForEvent("popup");
  await page.getByRole("button", { name: "Sign in at mcp.notion.com" }).click();
  await (await popup).waitForEvent("close"); // the mock has nowhere to send it
  await expect(page.locator("[data-connector-row=notion]")).toContainText("Connected", { timeout: 8000 });
});
