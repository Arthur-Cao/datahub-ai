import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { columnRow, newUserPage, signIn } from "./helpers";

const TABLE = "/tables/ecommerce_dev.inventory.stock_movement";

test("a Business User proposes a change, the HOD and then the DGO approve it, the definition changes (ADR-029, ADR-040)", async ({ page, browser }) => {
  const marker = `clarified by E2E ${Date.now()}`;
  await signIn(page, USERS.requester, TABLE);
  await page.getByRole("link", { name: "Propose change to product_id" }).click();
  const definition = page.getByLabel("Business definition");
  await definition.fill(`Product moved; references product_info (${marker}).`);
  await page.getByRole("button", { name: "Submit for approval" }).click();

  await expect(page).toHaveURL(/\/requests\/\d+$/);
  const requestUrl = new URL(page.url()).pathname;
  const requestLink = { name: `#${requestUrl.split("/").at(-1)}` };
  await expect(page.getByText("Pending HOD approval").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Approval stages" })).toContainText(USERS.hod);   // from the HR hierarchy
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);   // no self-review

  // Stage 1: the head of department is told after sign-in (ADR-039, ADR-040). The E2E database loads no sample
  // requests, so this one is the only one waiting.
  const hod = await newUserPage(browser, USERS.hod, "/");
  await expect(hod.getByText("1 change request is waiting for your approval as head of department", { exact: false })).toBeVisible();
  await expect(hod.getByLabel("1 change request waiting for your approval")).toHaveText("1");
  await hod.getByRole("link", { name: "Open my approvals" }).click();
  await expect(hod).toHaveURL(/\/requests\?scope=hod$/);
  await hod.getByRole("link", requestLink).click();
  await hod.getByRole("button", { name: "Approve" }).click();
  await expect(hod.getByText("Pending governance approval").first()).toBeVisible();
  await expect(hod.getByLabel(/waiting for your approval/)).toHaveCount(0);

  // Stage 2: only now does the request reach the Data Governance review queue.
  const dgo = await newUserPage(browser, USERS.governance, "/");
  await expect(dgo.getByText("1 change request is waiting for your review", { exact: false })).toBeVisible();
  const badge = dgo.getByLabel("1 change request waiting for your approval");
  await expect(badge).toHaveText("1");
  await dgo.getByRole("link", { name: "Open review queue" }).click();
  await expect(dgo).toHaveURL(/\/requests\?scope=review$/);
  await dgo.getByRole("link", requestLink).click();
  await dgo.getByRole("button", { name: "Approve" }).click();
  await expect(dgo.getByText("Approved").first()).toBeVisible();
  await expect(dgo.getByLabel(/waiting for your approval/)).toHaveCount(0);  // re-read right after the approval

  // The requester is told on the start page (ADR-042) until they dismiss it; dismissing survives a reload.
  await page.goto("/");
  const decided = page.getByRole("region", { name: "Decisions on your change requests" });
  await expect(decided).toContainText("Approved");
  await expect(decided).toContainText("by Data Governance");
  await expect(decided.getByRole("link", { name: `Request ${requestLink.name}` })).toHaveAttribute("href", requestUrl);
  await decided.getByRole("button", { name: "Dismiss" }).click();
  await expect(decided).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Find data you can trust" })).toBeVisible();
  await expect(decided).toHaveCount(0);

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
