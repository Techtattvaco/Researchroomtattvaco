import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

/** Signs in by storing a session minted by the test backend, in the cookie @supabase/ssr reads.
 *  The web app and API then verify it against the test signing key like a real Supabase session. */
async function signIn(page: Page, email: string) {
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  expect(res.ok()).toBeTruthy();
  const { cookie } = await res.json();
  await page.context().addCookies([
    { name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" },
  ]);
}

test("signed-out visitors are sent to sign in, keeping where they were going", async ({ page }) => {
  await page.goto("/research/1");
  await expect(page).toHaveURL(/\/login\?next=%2Fresearch%2F1$/);
  await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
});

test("someone not added to the workspace is told so", async ({ page }) => {
  await signIn(page, "stranger@e2e.test");
  await page.goto("/");
  const alert = page.getByRole("alert").filter({ hasText: "No access yet" });
  await expect(alert).toContainText("has not been given access");
});

test("a viewer can read but not start research", async ({ page }) => {
  await signIn(page, "viewer@e2e.test");
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Research sessions" })).toBeVisible();
  await expect(page.getByText("Viewer · viewer")).toBeVisible();
  await expect(page.getByRole("link", { name: "New session" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "New research session" })).toHaveCount(0);
});

test("researcher: question → Run research (live) → approve a proposal → source registered", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "New session" }).click();

  const title = `Malabar pepper ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Research question").fill("How did monsoon timing shape the Malabar pepper trade?");
  await page.getByRole("button", { name: "Create research session" }).click();

  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByText("No plan yet.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept plan" })).toHaveCount(0); // researchers can't accept plans

  await page.getByRole("button", { name: "Run research" }).click();
  // Live timeline: planning notes, then the Scout's steps, streamed as they happen.
  await expect(page.getByText("Drafting a research plan…")).toBeVisible();
  await expect(page.getByText(/Drafted research plan version 1/)).toBeVisible();
  await expect(page.getByText("Searched “monsoon pepper trade”")).toBeVisible();
  await expect(page.getByText("Finished with 2 proposals")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Run research" })).toBeEnabled();

  // The drafted plan is shown, still awaiting an editor.
  await expect(page.getByText("How did monsoon timing shape Malabar pepper trade?")).toBeVisible();
  await expect(page.getByText("unreviewed", { exact: true }).first()).toBeVisible();

  // Review: approve one proposal; it becomes a registered source.
  await expect(page.getByRole("heading", { name: "Proposals to review (2)" })).toBeVisible();
  const row = page.getByRole("listitem").filter({ hasText: "Pepper and the Monsoon: Malabar Trade" }).filter({
    has: page.getByRole("button", { name: "Approve" }),
  });
  await row.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Proposals to review (1)" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Sources (1)" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Pepper and the Monsoon: Malabar Trade" })).toHaveCount(0); // no URL
  await expect(page.getByText(/found with "monsoon pepper trade/)).toBeVisible();
  // Its open-access full text is fetched and attached in the background (no upload needed).
  await expect(page.getByText("Full text attached")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/Open-access copy from OpenAlex: E2E repository, licence cc-by/)).toBeVisible();
});

test("owner can accept the drafted plan", async ({ page }) => {
  await signIn(page, "owner@e2e.test");
  await page.goto("/research/new");
  const title = `Konkan ports ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Research question").fill("Which Konkan ports traded with the Gulf before 1700?");
  await page.getByRole("button", { name: "Create research session" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();

  await page.getByRole("button", { name: "Generate plan" }).click();
  await expect(page.getByRole("button", { name: "Accept plan" })).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Accept plan" }).click();
  await expect(page.getByText("accepted", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept plan" })).toHaveCount(0);
});
