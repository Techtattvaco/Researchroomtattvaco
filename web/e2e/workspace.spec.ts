import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

async function signIn(page: Page, email: string) {
  await page.context().clearCookies();
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  const { cookie } = await res.json();
  await page.context().addCookies([{ name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" }]);
}

async function verifiedSession(page: Page, title: string): Promise<number> {
  const res = await page.request.post(`${E2E_API}/__e2e/verified-session?title=${encodeURIComponent(title)}`);
  return (await res.json()).session_id;
}

test("Writer: draft from verified claims → researcher can't accept → editor accepts → dossier saved", async ({ page }) => {
  const sid = await verifiedSession(page, `Dossier ${Date.now()}`);

  await signIn(page, "researcher@e2e.test");
  await page.goto(`/research/${sid}`);
  await page.getByRole("link", { name: "Dossier" }).click();
  await expect(page.getByRole("heading", { name: "Dossier", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Run the Writer" }).click();
  await expect(page.getByText("Finished with 1 proposal")).toBeVisible({ timeout: 30_000 });
  const draft = page.getByRole("listitem").filter({ hasText: "Dossier section (Writer)" });
  await expect(draft).toContainText("Ships probably left Calicut in late August.");
  await expect(draft.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await expect(page.getByText("Accepting text for the dossier needs an editor")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save new version" })).toHaveCount(0);

  await signIn(page, "owner@e2e.test");
  await page.goto(`/research/${sid}/dossier`);
  await page.getByRole("listitem").filter({ hasText: "Dossier section (Writer)" }).getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Sections to review" })).toBeVisible();
  const preview = page.locator("pre");
  await expect(preview).toContainText("## Narrative");
  await expect(preview).toContainText("### The sailing season");
  await expect(preview).toContainText("AI-drafted narrative, accepted by an editor");

  await page.getByLabel("What changed").fill("First narrative");
  await page.getByRole("button", { name: "Save new version" }).click();
  await expect(page.getByText("Version 1")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download (.md)" })).toHaveAttribute("href", /\/api\/dossiers\/\d+\/markdown$/);
});

test("Idea Lab: Ideation adds a labelled concept; an editor shortlists it", async ({ page }) => {
  const sid = await verifiedSession(page, `Ideas ${Date.now()}`);
  await signIn(page, "owner@e2e.test");
  await page.goto(`/research/${sid}/ideas`);
  await page.getByLabel("Documentary").check();
  await page.getByRole("button", { name: "Run Ideation" }).click();
  await expect(page.getByRole("heading", { name: "The Late August Fleet" })).toBeVisible({ timeout: 30_000 });
  const idea = page.getByRole("listitem").filter({ hasText: "The Late August Fleet" }).first();
  await expect(idea).toContainText("Grounded in verified research");
  await expect(idea).toContainText("Fictional invention");
  await expect(idea).toContainText("68/100");
  await idea.getByRole("button", { name: "Shortlist" }).click();
  await expect(idea).toContainText("shortlisted");
});

test("Projects: create, add research, see it listed", async ({ page }) => {
  const sid = await verifiedSession(page, `Project research ${Date.now()}`);
  await signIn(page, "researcher@e2e.test");
  await page.goto("/projects");
  const title = `Monsoon film ${Date.now()}`;
  await page.getByLabel("Title").fill(title);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await page.getByLabel("Add research to this project").selectOption(String(sid));
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Research (1)" })).toBeVisible();
});

test("Team and admin pages: owners manage people; researchers don't see them", async ({ page }) => {
  await signIn(page, "owner@e2e.test");
  await page.goto("/team");
  const email = `new${Date.now()}@e2e.test`;
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Add person" }).click();
  await expect(page.getByText(email)).toBeVisible();
  await expect(page.getByRole("heading", { name: /Audit trail/ })).toBeVisible();

  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Admin" }).click();
  await expect(page.getByRole("heading", { name: "Health checks" })).toBeVisible();
  await expect(page.getByText("Environment:")).toBeVisible();

  await signIn(page, "researcher@e2e.test");
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: "Team" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Admin" })).toHaveCount(0);
  await page.goto("/team");
  await expect(page.getByRole("alert").filter({ hasText: "cannot" })).toBeVisible();
});

test("Account, library and dashboard load for a viewer", async ({ page }) => {
  await signIn(page, "viewer@e2e.test");
  await page.goto("/");
  await expect(page.getByText("Active research")).toBeVisible();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Account" }).click();
  await expect(page.getByRole("heading", { name: "What your role allows" })).toBeVisible();
  await expect(page.getByText("viewer@e2e.test")).toBeVisible();
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Library" }).click();
  await expect(page.getByRole("heading", { name: "Knowledge library" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Claims \(\d+\)/ })).toBeVisible();
});
