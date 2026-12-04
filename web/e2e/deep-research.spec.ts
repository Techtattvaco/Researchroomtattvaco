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

test("researcher: one click from a question to a cited research brief", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  await page.goto("/research/new");
  const title = `Deep monsoon ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Research question").fill("How did monsoon timing shape the Malabar pepper trade?");
  await page.getByRole("button", { name: "Create research session" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  await page.getByRole("button", { name: "Run Deep research" }).click();
  // The live timeline shows each stage.
  await expect(page.getByText(/Searching the catalogue for sources/)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Added 2 sources from the Scout's search.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Full text attached: Pepper and the Monsoon/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Reading the \d+ most relevant passages/)).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText(/^Copied \d+ exact quotes?\./)).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText(/Research brief written: 2 sections/)).toBeVisible({ timeout: 40_000 });
  await expect(page.getByText("Checked every sentence against its quotes: 1 removed because their quotes don't say that."))
    .toBeVisible({ timeout: 40_000 });

  // The brief: a cited finding, the gap, the uncited sentence removed, and the quote awaiting review.
  await expect(page.getByRole("heading", { name: "Research brief", exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Draft from unreviewed quotes")).toBeVisible();
  await expect(page.getByText("Ships left the port in late August.")).toBeVisible();
  await expect(page.getByRole("link", { name: /^cites quote Q\d+$/ })).toBeVisible();
  await expect(page.getByText(/Not found in the sources read: how long the return voyage took/)).toBeVisible();
  await expect(page.getByText("The crews sang loudly on deck.")).toHaveCount(0);
  await expect(page.getByText(/1 sentence was removed for citing nothing/)).toBeVisible();
  // The support check: the overreaching sentence is gone from the brief, listed with the reason.
  await expect(page.getByText("Each cited sentence was checked against its quotes.")).toBeVisible();
  await page.getByText("Removed by the support check (1)").click();
  await expect(page.locator("s", { hasText: "The monsoon decided every merchant's fortune." })).toBeVisible();
  await expect(page.getByText("Not supported by its quote: The quote only gives the sailing month.")).toBeVisible();
  await expect(page.getByText(/\d+ quotes? (is|are) waiting for review/)).toBeVisible();
  // Its sources were added automatically, with their full texts.
  await expect(page.getByText("Full text attached", { exact: true }).first()).toBeVisible();
});
