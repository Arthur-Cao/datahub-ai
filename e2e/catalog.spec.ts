import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { columnRow, signIn } from "./helpers";

test.describe("browse the catalog", () => {
  test("search, filter, open a table, reload the deep link", async ({ page }) => {
    await signIn(page, USERS.business);
    await page.getByPlaceholder(/^Search/).fill("order line");
    await page.getByLabel("Type").selectOption("TABLE");
    await expect(page).toHaveURL(/type=TABLE/);                    // filter state lives in the URL
    await page.getByRole("link", { name: "Order Line Details" }).first().click();

    await expect(page).toHaveURL(/\/tables\/ecommerce_dev\.sales\.order_details$/);
    await expect(page.getByRole("heading", { level: 1, name: "Order Line Details" })).toBeVisible();
    const quantity = columnRow(page, "quantity");
    await expect(quantity).toContainText("Number of units of the product ordered on the line.");

    await page.reload();                                           // served by the SPA fallback, still signed in
    await expect(page.getByRole("heading", { level: 1, name: "Order Line Details" })).toBeVisible();
  });

  test("a viewed table appears under Recently viewed", async ({ page }) => {
    await signIn(page, USERS.business, "/tables/ecommerce_dev.inventory.stock_movement");
    await expect(page.getByRole("heading", { level: 1, name: "Stock Movement" })).toBeVisible();
    await page.getByRole("link", { name: "Catalog", exact: true }).first().click();
    const recent = page.getByRole("region", { name: "Recently viewed tables" });
    await expect(recent.getByRole("link", { name: /Stock Movement/ })).toBeVisible();
  });
});
