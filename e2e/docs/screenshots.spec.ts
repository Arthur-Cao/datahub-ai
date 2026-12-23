/**
 * README screenshots (Phase 9d): `npm run docs:screenshots` -> docs/images/*.png.
 * Runs against the E2E stack (synthetic data only, database datahub_e2e); not part of `npm run test:e2e`.
 */
import { expect, type Page, test } from "@playwright/test";
import { resolve } from "node:path";
import { USERS } from "../constants";
import { REPO_ROOT } from "../env";
import { columnRow, newUserPage, signIn } from "../helpers";

const shot = (page: Page, name: string) =>
  page.screenshot({ path: resolve(REPO_ROOT, "docs", "images", `${name}.png`), animations: "disabled" });

test.use({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 });

test("catalog start page", async ({ page }) => {
  await signIn(page, USERS.business);
  await expect(page.getByRole("region", { name: "Recommended tables" })).toBeVisible();
  await page.getByPlaceholder(/^Search/).fill("customer");
  await expect(page).toHaveURL(/q=customer/);
  await shot(page, "catalog");
});

test("table detail with a restricted column (Business User)", async ({ page }) => {
  await signIn(page, USERS.business, "/tables/ecommerce_dev.customer.customer_info");
  const row = columnRow(page, "mobile_number");
  await expect(row).toContainText("Restricted");
  await row.scrollIntoViewIfNeeded();
  await page.mouse.wheel(0, -250);
  await shot(page, "table-restricted");
});

test("change request approved by the head of department, waiting for a Data Governance Officer", async ({ page, browser }) => {
  await signIn(page, USERS.requester, "/tables/ecommerce_dev.sales.order_details");
  await page.getByRole("link", { name: "Propose change to quantity" }).click();
  await page.getByLabel("Business definition").fill(
    "Number of units of the product ordered on the line; returns are recorded separately in refund_history.");
  await page.getByLabel("Justification (optional)").fill("Analysts asked whether returns reduce this value.");
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page).toHaveURL(/\/requests\/\d+$/);
  const requestPath = new URL(page.url()).pathname;
  // Stage 1 (ADR-040): the requester's head of department approves, then the request waits for governance.
  const hod = await newUserPage(browser, USERS.hod, requestPath);
  await hod.getByLabel(/Review comment/).fill("Confirmed with the Sales team.");
  await hod.getByRole("button", { name: "Approve" }).click();
  await expect(hod.getByText("Pending governance approval").first()).toBeVisible();
  const dgo = await newUserPage(browser, USERS.governance, requestPath);
  await dgo.setViewportSize({ width: 1280, height: 800 });
  await expect(dgo.getByRole("button", { name: "Approve" })).toBeVisible();
  await shot(dgo, "approval");
});

test("metadata assistant answer with sources", async ({ page }) => {
  await signIn(page, USERS.business, "/assistant");
  await page.getByLabel("Question").fill("Where is the refund reason stored?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByRole("region", { name: "Assistant answer" }).getByText("Sources")).toBeVisible();
  await shot(page, "assistant");
});

test("governance overview", async ({ page }) => {
  await signIn(page, USERS.governance, "/overview");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await shot(page, "overview");
});
