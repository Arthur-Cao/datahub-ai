import { type Browser, expect, type Locator, type Page } from "@playwright/test";
import { E2E_PASSWORD } from "./constants";

/** Sign in through the login form, like a user; resolves once the app shell (user menu) is shown. */
export async function signIn(page: Page, username: string, path = "/"): Promise<void> {
  await page.goto(path);
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

/** A separate browser context = a separate user with their own session cookie. */
export async function newUserPage(browser: Browser, username: string, path = "/"): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await signIn(page, username, path);
  return page;
}

/** A column's row on the table page (rows carry id="col-<name>", also used as link anchors). */
export function columnRow(page: Page, column: string): Locator {
  return page.locator(`tr#col-${column}`);
}
