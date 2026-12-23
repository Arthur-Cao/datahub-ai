import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { columnRow, newUserPage, signIn } from "./helpers";

const CUSTOMER = "/tables/ecommerce_dev.customer.customer_info";
const MOBILE_DEFINITION = /E\.164/;     // part of the RESTRICTED mobile_number definition

test.describe("restricted metadata (ADR-009, ADR-024, ADR-033)", () => {
  test("a Business User sees that mobile_number exists but never its definition; a DGO sees it", async ({ page, browser }) => {
    await signIn(page, USERS.business, CUSTOMER);
    const row = columnRow(page, "mobile_number");
    await expect(row).toContainText("Restricted — definition hidden for your role");
    await expect(page.locator("body")).not.toContainText(MOBILE_DEFINITION);

    const dgo = await newUserPage(browser, USERS.governance, CUSTOMER);
    await expect(columnRow(dgo, "mobile_number")).toContainText(MOBILE_DEFINITION);
  });

  test("the assistant never names a restricted column to a Business User; a DGO gets it", async ({ page, browser }) => {
    const question = "Which column contains customer mobile numbers?";
    await signIn(page, USERS.business, "/assistant");
    await page.getByLabel("Question").fill(question);
    await page.getByRole("button", { name: "Ask" }).click();
    const answer = page.getByRole("region", { name: "Assistant answer" });
    await expect(answer).toBeVisible();
    await expect(answer).not.toContainText("mobile_number");

    const dgo = await newUserPage(browser, USERS.governance, "/assistant");
    await dgo.getByLabel("Question").fill(question);
    await dgo.getByRole("button", { name: "Ask" }).click();
    await expect(dgo.getByRole("region", { name: "Assistant answer" })).toContainText("customer_info.mobile_number");
  });

  test("a Business User has no Publishing page", async ({ page }) => {
    await signIn(page, USERS.business);
    await expect(page.getByRole("navigation").getByRole("link", { name: "Publishing" })).toHaveCount(0);
    await page.goto("/publishing");
    await expect(page.getByText("Only Data Governance Officers and Administrators can see the publishing queue."))
      .toBeVisible();
  });
});
