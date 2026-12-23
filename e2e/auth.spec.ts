import { expect, test } from "@playwright/test";
import { USERS } from "./constants";
import { signIn } from "./helpers";

test.describe("sign-in", () => {
  test("a wrong password shows a generic message and clears the password", async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Username").fill(USERS.business);
    await page.getByLabel("Password").fill("not-the-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toHaveText("Invalid username or password.");
    await expect(page.getByLabel("Password")).toHaveValue("");
  });

  test("a protected deep link goes through sign-in and back to the requested page", async ({ page }) => {
    await signIn(page, USERS.business, "/assistant");
    await expect(page).toHaveURL(/\/assistant$/);
    await expect(page.getByRole("heading", { name: "Metadata assistant" })).toBeVisible();
  });

  test("signing out ends the session: protected pages ask to sign in again", async ({ page }) => {
    await signIn(page, USERS.business);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
    await page.goto("/overview");
    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  });
});
