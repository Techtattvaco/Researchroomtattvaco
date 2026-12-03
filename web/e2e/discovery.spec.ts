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

test("owner: run Discovery (live) → two candidates → approve the new source into its session", async ({ page }) => {
  await signIn(page, "owner@e2e.test");
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Discovery" }).click();
  await expect(page.getByRole("heading", { name: "Discovery Feed" })).toBeVisible();

  await page.getByRole("button", { name: "Run Discovery" }).click();
  await expect(page.getByText("Searched recent work for “monsoon pepper trade”")).toBeVisible();
  await expect(page.getByText("Proposed a subject idea: Reading the Monsoon Winds")).toBeVisible();
  await expect(page.getByText("Finished with 2 candidates for the Discovery Feed")).toBeVisible({ timeout: 30_000 });

  await expect(page.getByRole("link", { name: "To review (2)" })).toBeVisible();
  const subject = page.getByRole("listitem").filter({ hasText: "Reading the Monsoon Winds" });
  await expect(subject.getByText("Subject idea", { exact: true })).toBeVisible();
  await expect(subject.getByText("Backed by")).toBeVisible();

  const source = page.getByRole("listitem").filter({ hasText: "New source" }).filter({ hasText: "Pepper and the Monsoon" });
  await expect(source.getByText("A recent study of the pepper trade.")).toBeVisible();
  await source.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("link", { name: "To review (1)" })).toBeVisible();

  await page.getByRole("link", { name: /^Approved/ }).click();
  const approved = page.getByRole("listitem").filter({ hasText: "Pepper and the Monsoon" });
  await expect(approved.getByText("Added as a source to the session.")).toBeVisible();
});

test("a researcher can read the feed but not run Discovery or decide", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  await page.goto("/discovery");
  await expect(page.getByRole("heading", { name: "Discovery Feed" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Run Discovery" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
});
