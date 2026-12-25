import { expect, test } from "@playwright/test";

// Memory: the notes by kind, one note and the notes it names, a day, a search the way Main recalls, and putting a
// note right by hand: a fact fixed, two notes merged, a note deleted.

test.describe("memory", () => {
  test("from the nav to a note, along a link to another, and back", async ({ page, isMobile }) => {
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Main" }).filter({ visible: true });
    await nav.getByRole("link", { name: "Memory" }).click();
    await expect(page).toHaveURL(/\/memory$/);
    const people = page.getByRole("region", { name: "People" });
    await people.getByRole("link", { name: /mei/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "mei" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Facts" })).toContainText("from message 48213");
    await page.getByRole("region", { name: "Facts" }).getByRole("link", { name: "ramen-place-xinyi" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "ramen-place-xinyi" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Named by" }).getByRole("link", { name: /jason/ })).toBeVisible();
    if (!isMobile) {
      await page.getByRole("link", { name: "Memory", exact: true }).first().click();
      await expect(page).toHaveURL(/\/memory$/);
    }
  });

  test("the filter, a day, and a search", async ({ page }) => {
    await page.goto("/memory");
    await page.getByRole("textbox", { name: "Filter notes" }).fill("bouldering");
    await expect(page.getByRole("region", { name: "Routines" })).toContainText("climbing");
    await expect(page.getByRole("region", { name: "People" })).toHaveCount(0);

    await page.getByRole("radio", { name: "Days" }).click();
    await page.getByRole("list", { name: "days summaries" }).getByRole("link").first().click();
    await expect(page.getByRole("region", { name: "What the notes got" })).toContainText("dinner with mei");
    await page.goBack();

    await page.getByRole("radio", { name: "Search" }).click();
    await page.getByRole("textbox", { name: "Search memory" }).fill("lunch with jason");
    await page.getByRole("button", { name: /Search/ }).click();
    await expect(page.getByLabel("Recalled")).toContainText("jason is named");
  });

  test("a fact fixed, a note merged into another, a note deleted", async ({ page }) => {
    await page.goto("/memory/notes/mei");
    const facts = page.getByRole("region", { name: "Facts" });
    await facts.getByRole("listitem").first().hover();
    await facts.getByRole("button", { name: "Edit fact" }).first().click();
    await facts.getByRole("textbox", { name: "What it says" }).fill("dinner at [[ramen-place-xinyi]], she is moving to Tainan in January");
    await facts.getByRole("button", { name: "Save" }).click();
    await expect(facts).toContainText("moving to Tainan in January");
    await expect(facts).toContainText("told by you");

    await page.goto("/memory/notes/jason");
    await page.getByRole("button", { name: "Merge into another note…" }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByRole("combobox", { name: "Merge into" }).selectOption("mei");
    await dialog.getByRole("button", { name: "Merge into mei" }).click();
    await expect(page).toHaveURL(/\/memory\/notes\/mei$/);
    await expect(page.getByText(/also 小美, jason/)).toBeVisible();
    await expect(page.getByRole("region", { name: "Facts" })).toContainText("lunch together at");

    await page.getByRole("button", { name: "Delete note…" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete mei" }).click({ delay: 1600 }); // held down to confirm
    await expect(page).toHaveURL(/\/memory$/);
    await expect(page.getByRole("region", { name: "Places" })).toBeVisible();
    await expect(page.getByRole("region", { name: "People" })).toHaveCount(0);
  });
});
