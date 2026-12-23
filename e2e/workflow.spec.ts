import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { columnRow, newUserPage, signIn } from "./helpers";

const TABLE = "/tables/ecommerce_dev.inventory.stock_movement";

test("a Business User proposes a change, the DGO is notified and approves it, the definition changes (ADR-029)", async ({ page, browser }) => {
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

  // After sign-in the DGO is told that a request is waiting (ADR-039): a banner on the start page and a count in the
  // navigation. The E2E database loads no sample requests, so this one is the only one waiting.
  const dgo = await newUserPage(browser, USERS.governance, "/");
  await expect(dgo.getByText("1 change request is waiting for your review", { exact: false })).toBeVisible();
  const badge = dgo.getByLabel("1 change request waiting for your review");
  await expect(badge).toHaveText("1");
  await dgo.getByRole("link", { name: "Open review queue" }).click();
  await expect(dgo).toHaveURL(/\/requests\?scope=review$/);
  await dgo.getByRole("link", { name: `#${requestUrl.split("/").at(-1)}` }).click();
  await dgo.getByRole("button", { name: "Approve" }).click();
  await expect(dgo.getByText("Approved").first()).toBeVisible();
  await expect(dgo.getByLabel(/waiting for your review/)).toHaveCount(0);  // re-read right after the approval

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
