import { expect, test, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

async function signIn(page: Page, email: string) {
  const res = await page.request.get(`${E2E_API}/__e2e/session?email=${encodeURIComponent(email)}`);
  const { cookie } = await res.json();
  await page.context().addCookies([{ name: cookie.name, value: cookie.value, domain: "localhost", path: "/", sameSite: "Lax" }]);
}

/** A session with one registered source: create, Run research, approve the first proposal. */
async function sessionWithSource(page: Page, title: string) {
  await page.goto("/research/new");
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Research question").fill("When did ships leave the Malabar ports?");
  await page.getByRole("button", { name: "Create research session" }).click();
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await page.getByRole("button", { name: "Run research" }).click();
  await expect(page.getByText("Finished with 2 proposals")).toBeVisible({ timeout: 30_000 });
  await page
    .getByRole("listitem")
    .filter({ hasText: "Pepper and the Monsoon: Malabar Trade" })
    .getByRole("button", { name: "Approve" })
    .click();
  await expect(page.getByRole("heading", { name: "Sources (1)" })).toBeVisible();
}

test("researcher: upload → Reader quotes (live) → approve → Analyst claim → approve → pending review", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  const title = `Evidence ${Date.now()}`;
  await sessionWithSource(page, title);

  await page.getByRole("link", { name: "Evidence Centre" }).click();
  await expect(page.getByRole("heading", { name: "Evidence Centre" })).toBeVisible();

  // Upload goes straight from the browser to the API (with the sign-in token).
  const pdf = await (await page.request.get(`${E2E_API}/__e2e/sample.pdf`)).body();
  await page.getByLabel("File (PDF or Word)").setInputFiles({ name: "port.pdf", mimeType: "application/pdf", buffer: pdf });
  await page.getByRole("button", { name: "Upload" }).click();
  await expect(page.getByRole("status")).toContainText("2 passages extracted");
  // (The source's open-access copy may also have been attached automatically, so don't count documents.)
  await expect(page.getByRole("heading", { name: /^Documents \(\d+\)$/ })).toBeVisible();
  await expect(page.getByRole("link", { name: "port.pdf" })).toHaveAttribute("href", /\/api\/documents\/\d+\/file$/);

  // Reader: live timeline, one verbatim quote proposed.
  await page.getByRole("button", { name: "Run the Reader" }).click();
  await expect(page.getByText("Searched documents for “August”")).toBeVisible();
  await expect(page.getByText(/Proposed quote: “Ships probably left the port in late August”/)).toBeVisible();
  await expect(page.getByText("Finished with 1 proposal")).toBeVisible({ timeout: 30_000 });

  await expect(page.getByRole("heading", { name: "Proposals to review (1)" })).toBeVisible();
  await page.getByRole("listitem").filter({ hasText: "Quote (Reader)" }).getByRole("button", { name: "Approve" }).click();
  // (Evidence recorded on this shared source by other journeys is listed too, so check the quote itself.)
  await expect(page.getByText("“Ships probably left the port in late August”").last()).toBeVisible();

  // Analyst: proposes a claim resting on that evidence; approval leaves it pending review.
  await page.getByRole("button", { name: "Run the Analyst" }).click();
  await expect(page.getByText(/Proposed claim: Ships probably left the port in late August/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Run the Analyst" })).toBeEnabled({ timeout: 30_000 });
  await page.getByRole("listitem").filter({ hasText: "Claim (Analyst)" }).getByRole("button", { name: "Approve" }).click();
  await expect(page.getByRole("heading", { name: "Claims (1)" })).toBeVisible();
  const claim = page.getByRole("listitem").filter({ hasText: "Ships probably left the port in late August." }).last();
  await expect(claim).toContainText("pending review");
  await expect(claim).toContainText("AI-proposed");
  await expect(claim).toContainText("supports: evidence #");

  // The other Scout proposal is still waiting in the review inbox.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Review" }).click();
  await expect(page.getByRole("heading", { name: "Review inbox" })).toBeVisible();
  // (Filtered to this session: other journeys leave items about the same works in the inbox.)
  const scout = page.getByRole("listitem").filter({ hasText: "Winds of Commerce in the Indian Ocean" }).filter({ hasText: title });
  await expect(scout.first()).toBeVisible();
  await expect(scout.first().getByRole("link", { name: title })).toBeVisible();
});

test("a viewer sees the Evidence Centre but cannot upload or run agents", async ({ page }) => {
  await signIn(page, "researcher@e2e.test");
  const title = `Viewer check ${Date.now()}`;
  await sessionWithSource(page, title);
  const url = page.url();

  await page.context().clearCookies();
  await signIn(page, "viewer@e2e.test");
  await page.goto(`${url}/evidence`);
  await expect(page.getByRole("heading", { name: "Evidence Centre" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Run the Reader" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Run the Analyst" })).toHaveCount(0);
});
