import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

/** The test backend seeds this session with evidence and a claim (tests/e2e/server.py). */
const SEEDED = "Seeded: Malabar pepper evidence";

async function signIn(page: Page, email: string) {
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  expect(res.ok()).toBeTruthy();
  const { cookie } = await res.json();
  await page.context().addCookies([
    { name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" },
  ]);
}

async function openCopilot(page: Page) {
  await page.goto("/");
  await page.getByRole("link", { name: new RegExp(SEEDED) }).click();
  await page.getByRole("link", { name: "Ask the Copilot" }).click();
  await expect(page.getByRole("heading", { name: "Copilot" })).toBeVisible();
}

test("researcher: ask the Copilot → cited, checked answer streams in → kept after reload", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  await openCopilot(page);
  await expect(page.getByText(/It can draw on 2 evidence records and 1 claim/)).toBeVisible();

  await page.getByLabel("Your question").fill("When did the pepper ships leave Calicut?");
  await page.getByRole("button", { name: "Ask" }).click();

  // The cited sentence arrives with its citation chip; the "not found" sentence is kept.
  await expect(page.getByText("Pepper ships left Calicut with the late August monsoon.")).toBeVisible();
  await expect(page.getByRole("link", { name: /^cites E\d+$/ })).toBeVisible();
  await expect(page.getByText(/Not found in this session's evidence: how long the return voyage took/)).toBeVisible();
  // The uncited sentence was removed on the server and never reached the page.
  await expect(page.getByText("1 sentence was removed because it didn't cite a record from this session.")).toBeVisible();
  await expect(page.getByText("The crews sang loudly on deck.")).toHaveCount(0);

  // The cited record, with its source and locator.
  await expect(page.getByText("Records cited (1)")).toBeVisible();
  await expect(page.getByText("Pepper ships left Calicut with the late August winds.")).toBeVisible();
  await expect(page.getByText(/Calicut Port Ledgers, 1840-1860 · page 12/)).toBeVisible();

  await page.reload();
  await expect(page.getByText("When did the pepper ships leave Calicut?")).toBeVisible();
  await expect(page.getByText("Pepper ships left Calicut with the late August monsoon.")).toBeVisible();
});

test("a viewer can open the Copilot but not ask, and can't see others' conversations", async ({ page }) => {
  await signIn(page, "viewer@e2e.test");
  await openCopilot(page);
  await expect(page.getByText("Your role can read research but not ask the Copilot.")).toBeVisible();
  await expect(page.getByLabel("Your question")).toHaveCount(0);
  await expect(page.getByText("When did the pepper ships leave Calicut?")).toHaveCount(0);
});
