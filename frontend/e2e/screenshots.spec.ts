import { test } from "@playwright/test";
import { freshEvent, live, seat, signIn } from "./helpers";

/** Not a check: SHOTS=1 npx playwright test screenshots writes docs/screenshots. */
test.skip(!process.env.SHOTS, "only when asked for");
const shot = (name: string) => `../docs/screenshots/${name}.png`;

test("screenshots", async ({ browser }) => {
  const id = freshEvent({ name: "Dhaka Winter Concert" });
  const other = await signIn(browser, "customer2@example.com");
  await other.goto(`/events/${id}`);
  await live(other);
  for (const one of ["C-6", "C-7", "D-3", "D-4"]) await seat(other, one).click();
  await other.getByRole("button", { name: /^Hold for/ }).click();
  await other.getByRole("button", { name: /^Pay BDT/ }).click();
  await other.getByRole("button", { name: "Succeed", exact: true }).click();
  await other.getByText("Paid. Your tickets").waitFor();
  await other.screenshot({ path: shot("booking-desktop"), fullPage: true });
  await other.goto(`/events/${id}`);
  await live(other);
  for (const one of ["E-1", "E-2", "E-3"]) await seat(other, one).click();
  await other.getByRole("button", { name: /^Hold for/ }).click();
  await other.getByTestId("countdown").waitFor();

  for (const [name, size] of [
    ["mobile", { width: 360, height: 740 }],
    ["desktop", { width: 1366, height: 900 }],
  ] as const) {
    const page = await signIn(browser, "customer@example.com", size);
    await page.screenshot({ path: shot(`events-${name}`) });
    await page.goto(`/events/${id}`);
    await live(page);
    await page.getByRole("button", { name: /^GOLD/ }).click();
    for (const one of ["D-5", "D-6", "D-7"]) await seat(page, one).click();
    await page.getByRole("heading", { name: /BDT/ }).first().waitFor();
    await page.waitForTimeout(600);
    await page.screenshot({ path: shot(`seat-map-${name}`) });
    await seat(page, "D-9").click();
    await page.getByText(/leaves D-8 alone/).waitFor();
    await page.screenshot({ path: shot(`violation-${name}`) });
    await seat(page, "D-9").click();
    await page.waitForTimeout(500);
    await page.getByRole("button", { name: /^Hold for/ }).click();
    await page.getByTestId("countdown").waitFor();
    await page.screenshot({ path: shot(`checkout-${name}`), fullPage: true });
    await page.getByRole("button", { name: "Give the seats back" }).click();
    await live(page);
  }
});

test("dashboard screenshot", async ({ browser }) => {
  const page = await signIn(browser, "organizer@example.com", { width: 1366, height: 900 });
  await page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Dhaka Winter Concert", exact: true }) })
    .first() // the seeded event is the oldest one
    .getByRole("link", { name: "Open the dashboard" })
    .click();
  await page.getByText("Revenue per day").waitFor();
  await page.waitForTimeout(500);
  await page.screenshot({ path: shot("dashboard-desktop"), fullPage: true });
});

test("the dropped idea: the whole hall fitted to the phone", async ({ browser }) => {
  const page = await signIn(browser, "customer@example.com", { width: 360, height: 740 });
  await page.goto(`/events/${freshEvent()}`);
  await live(page);
  await page.addStyleTag({
    content: `.section{display:block!important}.row{gap:2px!important}.row-seats{flex:1;gap:2px!important;padding:0!important}
      .grid{width:100%!important}.row-label.end{display:none}
      .seat{flex:1 1 0!important;width:auto!important;min-width:0;height:auto!important;aspect-ratio:1;font-size:.6rem!important;border-width:1px!important;border-radius:4px!important}`,
  });
  const width = await page.locator('[data-seat="G-1"]').evaluate((node) => node.getBoundingClientRect().width);
  console.log(`Seat width when 15 seats share 360 px: ${width.toFixed(1)} px`);
  await page.screenshot({ path: "test-results/fitted.png" });
});
