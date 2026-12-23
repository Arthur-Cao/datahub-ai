import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { columnRow, newUserPage, signIn } from "./helpers";

const TABLE = "/tables/ecommerce_dev.inventory.stock_movement";

test("a Business User proposes a change, a DGO approves it, the definition changes (ADR-029)", async ({ page, browser }) => {
  const marker = `clarified by E2E ${Date.now()}`;
  await signIn(page, USERS.requester, TABLE);
  await page.getByRole("link", { name: "Propose change to product_id" }).click();
  const definition = page.getByLabel("Business definition");
  await definition.fill(`Product moved; references product_info (${marker}).`);
  await page.getByRole("button", { name: "Submit for approval" }).click();

  await expect(page).toHaveURL(/\/requests\/\d+$/);
  const requestUrl = new URL(page.url()).pathname;
  await expect(page.getByText("Pending approval").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);   // no self-review

  const dgo = await newUserPage(browser, USERS.governance, requestUrl);
  await dgo.getByRole("button", { name: "Approve" }).click();
  await expect(dgo.getByText("Approved").first()).toBeVisible();

  // The table page reads the search view, refreshed in the background after an approval (ADR-029: not inside the
  // approval transaction), so the change appears within moments, not instantly -- reload like a user would.
  await page.goto(TABLE);
  const row = columnRow(page, "product_id");
  await expect(async () => {
    await page.reload();
    await expect(row).toContainText(marker, { timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
  await expect(row).toContainText("Pending publish");                       // published later by the batch job
});
