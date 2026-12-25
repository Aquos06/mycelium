import { expect, test } from "@playwright/test";

// The views kept in chat: asked for, drawn with a card, kept by a tap, listed like the modules, taken away by a hold.

test("a pie asked for in chat is kept with a tap, listed under Views, and deleted by holding", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "one viewport is enough for the flow");
  await page.goto("/chat/web");
  const box = page.getByRole("textbox").first();
  await box.fill("save a pie of my messages by channel");
  await box.press("Enter");
  await expect(page.getByRole("img", { name: /Messages by channel by Channel: web 214 \(52%\)/ })).toBeVisible();
  await page.getByRole("button", { name: "Save it" }).click();
  await expect(page.getByText(/Saved "Messages pie"/)).toBeVisible();

  await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Views" }).click();
  await expect(page).toHaveURL(/\/views$/);
  const row = page.getByRole("button", { name: /Messages pie/ });
  await expect(row).toContainText("Live");
  await row.click();
  await expect(page.getByRole("img", { name: /Messages by channel/ })).toBeVisible();

  const del = page.getByRole("button", { name: "Delete the view Messages pie" });
  await del.hover();
  await page.mouse.down();
  await expect(row).toHaveCount(0, { timeout: 5000 });
  await page.mouse.up();
  await expect(page.getByRole("button", { name: /By channel/ })).toBeVisible(); // the others stay
});

test("a kept comparison opens to both periods, and a view that cannot be shown says why", async ({ page }) => {
  await page.goto("/views");
  await page.getByRole("button", { name: /By channel/ }).click();
  const bars = page.getByRole("list", { name: "By channel · this month vs last month" });
  await expect(bars.getByRole("listitem").first()).toContainText("+30%");
  await page.getByRole("button", { name: /Beds watered/ }).click();
  await expect(page.getByText("garden is not running: there is no one to ask")).toBeVisible();
});
