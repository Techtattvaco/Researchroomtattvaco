import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

async function signIn(page: Page, email: string) {
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  expect(res.ok()).toBeTruthy();
  const { cookie } = await res.json();
  await page.context().addCookies([
    { name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" },
  ]);
}

test("library search finds evidence by meaning, not just by words", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  await page.goto("/library");
  await page.getByLabel("Search the library").fill("spice costs");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\/library\?q=spice\+costs/);
  // No word in common with "Lisbon pepper prices doubled after the 1850 harvest."
  const hit = page.getByRole("listitem").filter({ hasText: "Lisbon pepper prices doubled" });
  await expect(hit).toBeVisible();
  await expect(hit.getByText("similar meaning")).toBeVisible();
  await expect(page.getByText("Matching words only")).toHaveCount(0);
});

test("admins see AI usage over time, quality runs and the search index", async ({ page }) => {
  await signIn(page, "owner@e2e.test");
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "AI usage, last 30 days" })).toBeVisible();
  await expect(page.getByRole("img", { name: "Tokens used per day" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Quality runs" })).toBeVisible();
  await expect(page.getByText("python -m ops.eval_agents --record")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Search by meaning" })).toBeVisible();
  await expect(page.getByText(/On \(e2e-concepts\)/)).toBeVisible();
});
