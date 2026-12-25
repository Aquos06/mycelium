import { expect, test } from "@playwright/test";

// Modules: the grown ones with their state, the core services, one module's page and its controls.

test.describe("modules", () => {
  test("lists grown and core, and the filter narrows", async ({ page }) => {
    await page.goto("/modules");
    const grown = page.getByRole("region", { name: "Grown" });
    await expect(grown.getByRole("link", { name: /hello/ })).toContainText("Running");
    await expect(grown.getByRole("link", { name: /budget/ })).toContainText("Growing");
    await expect(grown.getByRole("link", { name: /garden/ })).toContainText("Paused");
    await expect(page.getByRole("region", { name: "Core" }).getByRole("link", { name: /supervisor/ })).toContainText("Running");
    await page.getByRole("radio", { name: "Core" }).click();
    await expect(grown).toHaveCount(0);
  });

  test("a module's page: its data, wiring, ask it directly, logs, pause asks twice", async ({ page }) => {
    await page.goto("/modules/hello");
    await expect(page.getByRole("heading", { level: 1, name: "hello" })).toBeVisible();
    const data = page.getByRole("region", { name: "Data" });
    await expect(data.getByRole("figure", { name: "Messages" })).toContainText("412");
    // a view over a range follows the page's control: its title says the range
    await expect(data.getByRole("figure", { name: "Sent · this month" })).toBeVisible();
    await data.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "Year" }).click();
    await expect(data.getByRole("figure", { name: "Sent · this year" })).toBeVisible();
    await expect(data.getByRole("img", { name: /Last 7 days/ })).toBeVisible();
    await expect(page.getByLabel("Wiring")).toContainText("mod.hello.message.counted");
    await page.getByRole("button", { name: /Run/ }).click();
    await expect(page.getByTestId("ask-result")).toContainText('"counted": 3');
    await page.getByRole("button", { name: "Logs" }).click();
    await expect(page.getByRole("region", { name: "Logs" })).toContainText("subscribed sense.chat");
    await page.getByRole("button", { name: "Pause" }).click();
    await expect(page.getByRole("button", { name: "Pause" })).toContainText("Keep holding"); // a tap is not enough
  });

  test("a grown module is deleted through its dialog, and leaves the list", async ({ page }) => {
    await page.goto("/modules/garden");
    await page.getByRole("button", { name: "Delete", exact: true }).click(); // the rail has one per row too
    const dialog = page.getByRole("alertdialog", { name: "Delete garden?" });
    await expect(dialog).toContainText("its code stays in git, under the tag garden-v0.1.0-removed-…");
    await dialog.getByRole("button", { name: "Delete garden" }).click({ delay: 1600 }); // held down to confirm
    await expect(page).toHaveURL(/\/modules$/);
    const grown = page.getByRole("region", { name: "Grown" });
    await expect(grown.getByRole("link", { name: /hello/ })).toBeVisible();
    await expect(grown.getByRole("link", { name: /garden/ })).toHaveCount(0);
  });

  test("a core service has a page too", async ({ page }) => {
    await page.goto("/modules/gateway");
    await expect(page.getByRole("heading", { level: 1, name: "gateway" })).toBeVisible();
    await expect(page.getByLabel("Properties")).toContainText("rpc.llm.usage");
  });
});
