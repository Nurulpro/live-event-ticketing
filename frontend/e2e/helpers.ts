import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect, type Browser, type Page } from "@playwright/test";

const root = new URL("../../", import.meta.url);

/** Loads a fresh, empty copy of the Appendix A venue and returns its event id. */
export function freshEvent(changes: Record<string, unknown> = {}): number {
  const file = new URL("backend/fixtures/venues/dhaka-winter-concert.json", root);
  const slug = `e2e-${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
  const data = { ...JSON.parse(readFileSync(file, "utf8")), name: "E2E Concert", hold_limit: 100, ...changes };
  const output = execFileSync(
    "docker",
    ["compose", "exec", "-T", "api", "sh", "entrypoint.sh", "python", "manage.py", "load_venue", "-"].concat(
      "--slug",
      slug,
      "--organizer",
      "organizer@example.com",
    ),
    { cwd: root, input: JSON.stringify(data), encoding: "utf8" },
  );
  return Number(/id (\d+)/.exec(output)![1]);
}

/** The seeded demo password, as listed in the README. */
const password = /DEMO_PASSWORD = "([^"]+)"/.exec(
  readFileSync(new URL("backend/ticketing/management/commands/seed.py", root), "utf8"),
)![1]!;

export async function signIn(browser: Browser, email: string, size = { width: 1280, height: 900 }): Promise<Page> {
  const context = await browser.newContext({ viewport: size });
  const page = await context.newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/On sale now|Your events/);
  return page;
}

export const seat = (page: Page, id: string) => page.locator(`[data-seat="${id}"]`);
export const live = (page: Page) => expect(page.getByTestId("connection")).toHaveText("Live");
