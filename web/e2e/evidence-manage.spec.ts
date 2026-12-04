import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

async function signIn(page: Page, email: string) {
  await page.context().clearCookies();
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  const { cookie } = await res.json();
  await page.context().addCookies([{ name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" }]);
}

const claimItem = (page: Page, text: string) =>
  page.getByRole("listitem").filter({ hasText: text }).filter({ has: page.getByRole("button", { name: "Set status" }) }).first();

test("claims: add, link, researcher sends for review, AI suggestions checked, editor verifies; sources and audit", async ({ page }) => {
  const seed = await (await page.request.post(`${E2E_API}/__e2e/verified-session?title=${encodeURIComponent(`Claims ${Date.now()}`)}`)).json();
  const sid = seed.session_id;

  // Researcher: a claim by hand, linked to the evidence, sent for review.
  await signIn(page, "researcher@e2e.test");
  await page.goto(`/research/${sid}/evidence`);
  await page.getByText("Add a claim by hand").click();
  const text = "The fleet waited for the monsoon to ease.";
  await page.getByLabel("Claim", { exact: true }).fill(text);
  await page.getByRole("button", { name: "Add claim" }).click();
  await expect(page.getByRole("heading", { name: "Claims (2)" })).toBeVisible();

  await claimItem(page, text).getByRole("button", { name: "Link evidence" }).click();
  await claimItem(page, text).getByRole("button", { name: "Link", exact: true }).click();
  await expect(claimItem(page, text)).toContainText("supports: evidence #");

  await claimItem(page, text).getByRole("button", { name: "Set status" }).click();
  const status = claimItem(page, text).getByLabel("Status");
  await expect(status.locator('option[value="supported"]')).toHaveCount(0); // an editorial decision
  await status.selectOption("pending_review");
  await claimItem(page, text).getByRole("button", { name: "Save status" }).click();
  await expect(claimItem(page, text)).toContainText("pending review");

  // AI suggestions: the one whose quoted basis isn't in the excerpt can't be imported.
  await page.getByRole("button", { name: "Suggest claims (AI)" }).click();
  await expect(page.getByText("Its quoted basis isn't copied exactly from the excerpt")).toBeVisible();
  await page.getByRole("button", { name: "Import 1" }).click();
  await expect(page.getByText("Imported as pending review.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Claims (3)" })).toBeVisible();

  // Editor: verifies the claim (supported needs located supporting evidence, which it has).
  await signIn(page, "owner@e2e.test");
  await page.goto(`/research/${sid}/evidence`);
  await claimItem(page, text).getByRole("button", { name: "Set status" }).click();
  await claimItem(page, text).getByLabel("Status").selectOption("supported");
  await claimItem(page, text).locator('select[name="confidence"]').selectOption("medium");
  await claimItem(page, text).locator('input[name="rationale"]').fill("One located primary account.");
  await claimItem(page, text).getByRole("button", { name: "Save status" }).click();
  await expect(claimItem(page, text)).toContainText("supported");
  await expect(claimItem(page, text)).toContainText("Confidence: medium");

  // Sources: classification and a quality assessment.
  await page.getByRole("link", { name: "Sources & quality" }).click();
  await expect(page.getByRole("heading", { name: "Sources & quality" })).toBeVisible();
  await page.getByText("Classify or assess").first().click();
  await page.locator('select[name="source_type"]').first().selectOption("primary");
  await page.locator('input[name="note"]').first().fill("Read the full text");
  await page.getByRole("button", { name: "Save classification" }).click();
  await expect(page.locator("span.rounded-full", { hasText: /^primary$/ })).toBeVisible(); // the badge
  await page.locator('input[name="authority"]').first().fill("20");
  await page.locator('input[name="relevance"]').first().fill("15");
  await page.locator('form').filter({ has: page.getByRole("button", { name: "Save assessment" }) }).first().locator('input[name="rationale"]').fill("Well-documented archive study.");
  await page.getByRole("button", { name: "Save assessment" }).click();
  await expect(page.getByText("quality 35/100")).toBeVisible();

  // Citation audit.
  await page.goto(`/research/${sid}/audit`);
  await expect(page.getByRole("heading", { name: "Citation audit" })).toBeVisible();
  await expect(page.getByText(/3 claims · \d+ supported/)).toBeVisible();
});
