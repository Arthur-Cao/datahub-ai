import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { signIn } from "./helpers";

test("the assistant answers with sources that link to the catalog", async ({ page }) => {
  await signIn(page, USERS.business, "/assistant");
  await page.getByLabel("Question").fill("Where is the refund reason stored?");
  await page.getByRole("button", { name: "Ask" }).click();
  const answer = page.getByRole("region", { name: "Assistant answer" });
  await expect(answer.getByText("Answer", { exact: true })).toBeVisible();
  await expect(answer).toContainText("Simulated");                         // the mock is labelled as such
  await answer.getByRole("link").filter({ hasText: /Refund/ }).first().click();
  await expect(page).toHaveURL(/\/tables\/ecommerce_dev\.[a-z_]+\.refund_history/);
  await expect(page.getByRole("heading", { level: 1, name: "Refund History" })).toBeVisible();
});
