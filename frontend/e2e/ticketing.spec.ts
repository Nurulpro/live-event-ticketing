import { expect, test, type Page } from "@playwright/test";
import { freshEvent, live, seat, signIn } from "./helpers";

const PHONE = { width: 360, height: 740 };
const holdButton = (page: Page) => page.getByRole("button", { name: /^Hold for/ });

async function holdSeats(page: Page, eventId: number, ids: string[]) {
  await page.goto(`/events/${eventId}`);
  await live(page);
  for (const id of ids) await seat(page, id).click();
  await holdButton(page).click();
  await expect(page.getByTestId("countdown")).toBeVisible();
}

async function noSidewaysScroll(page: Page) {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(extra).toBeLessThanOrEqual(0);
}

test("TC-21: a change arrives within a second, and an offline browser catches up without a reload", async ({
  browser,
}) => {
  const id = freshEvent();
  const [offline, online, buyer] = await Promise.all([
    signIn(browser, "customer@example.com"),
    signIn(browser, "customer2@example.com"),
    signIn(browser, "customer2@example.com"),
  ]);
  for (const page of [offline, online]) {
    await page.goto(`/events/${id}`);
    await live(page);
  }
  await offline.evaluate(() => ((window as unknown as { marker: boolean }).marker = true));

  await offline.context().setOffline(true);
  await expect(offline.getByTestId("connection")).toHaveText("Reconnecting");
  const wentOffline = Date.now();

  for (const ids of [["C-1", "C-2"], ["D-1", "D-2"], ["E-1", "E-2"]]) {
    await buyer.goto(`/events/${id}`);
    await live(buyer);
    for (const one of ids) await seat(buyer, one).click();
    await expect(holdButton(buyer)).toBeEnabled();
    const answered = buyer.waitForResponse((r) => r.url().endsWith("/api/holds"));
    await holdButton(buyer).click();
    await answered;
    // "yours" because both pages belong to the same account, or "held" before the booking list knows.
    await expect(seat(online, ids[0]!)).not.toHaveClass(/free/, { timeout: 1000 });
  }
  await expect(seat(offline, "C-1")).toHaveClass(/free/);

  await offline.waitForTimeout(Math.max(0, 30_000 - (Date.now() - wentOffline)));
  await offline.context().setOffline(false);
  await live(offline);
  for (const one of ["C-1", "C-2", "D-1", "D-2", "E-1", "E-2"]) {
    await expect(seat(offline, one)).toHaveClass(/held/, { timeout: 3000 });
  }
  expect(await offline.evaluate(() => (window as unknown as { marker?: boolean }).marker)).toBe(true);
});

test("a seat taken by someone else is named and the rest stays selected", async ({ browser }) => {
  const id = freshEvent();
  const [slow, fast] = await Promise.all([
    signIn(browser, "customer@example.com"),
    signIn(browser, "customer2@example.com"),
  ]);
  await slow.goto(`/events/${id}`);
  await live(slow);
  for (const one of ["C-2", "C-3", "C-4"]) await seat(slow, one).click();
  await holdSeats(fast, id, ["C-1", "C-2"]);
  await expect(slow.getByText("C-2 was just taken by someone else. C-3 and C-4 are still selected.")).toBeVisible();
  await expect(seat(slow, "C-3")).toHaveAttribute("aria-pressed", "true");
  await expect(seat(slow, "C-2")).toHaveAttribute("aria-disabled", "true");
});

test("buying and cancelling on a 360 px phone with the keyboard only", async ({ browser }) => {
  const id = freshEvent();
  const page = await signIn(browser, "customer@example.com", PHONE);
  await page.goto(`/events/${id}`);
  await live(page);
  await noSidewaysScroll(page);

  const tabTo = async (name: RegExp) => {
    for (let i = 0; i < 60; i += 1) {
      await page.keyboard.press("Tab");
      const label = await page.evaluate(
        () => document.activeElement?.getAttribute("aria-label") ?? document.activeElement?.textContent ?? "",
      );
      if (name.test(label)) return;
    }
    throw new Error(`Tab never reached ${name}`);
  };
  await tabTo(/^GOLD/);
  await page.keyboard.press("Enter");
  await tabTo(/^Seat C-1,/);
  await page.keyboard.press("Space");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Space");
  await expect(page.getByRole("heading", { name: /2 seats/ })).toBeVisible();
  await tabTo(/^Hold for/);
  await page.keyboard.press("Enter");

  const countdown = page.getByTestId("countdown");
  await expect(countdown).toHaveText(/^(8:00|7:5\d)$/);
  await noSidewaysScroll(page);
  await page.waitForTimeout(2000);
  await page.reload();
  await expect(countdown).toHaveText(/^7:5\d$/); // it did not start again
  for (const line of ["Gross", "Early bird", "Discount", "Service fee", "VAT", "Payable"]) {
    await expect(page.getByText(line, { exact: true })).toBeVisible();
  }

  await tabTo(/^Pay BDT/);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Test payment gateway" })).toBeVisible();
  await noSidewaysScroll(page);
  await tabTo(/^Succeed$/);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Paid. Your tickets are below")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/^Ticket [0-9A-F]+$/)).toHaveCount(2);
  await noSidewaysScroll(page);

  await tabTo(/^$/); // the first checkbox has no text of its own
  await page.keyboard.press("Space");
  await tabTo(/^Cancel C-1/);
  await page.keyboard.press("Enter");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel the seat" }).press("Enter");
  await expect(page.getByText(/^C-1 cancelled\. You get BDT .* back\.$/)).toBeVisible();
});

test("a failed payment keeps the hold, and a double webhook still pays once", async ({ browser }) => {
  const id = freshEvent();
  const page = await signIn(browser, "customer@example.com");
  await holdSeats(page, id, ["C-1", "C-2"]);
  await page.getByRole("button", { name: /^Pay BDT/ }).click();
  await page.getByRole("button", { name: "Fail", exact: true }).click();
  await page.getByRole("link", { name: "Try to pay again" }).click({ timeout: 10_000 });
  await page.getByRole("button", { name: /^Pay BDT/ }).click();
  await page.getByRole("button", { name: /twice/ }).click();
  await expect(page.getByText(/^Ticket [0-9A-F]+$/)).toHaveCount(2, { timeout: 10_000 });
});

test("an expired hold explains itself, and a late payment is still settled", async ({ browser }) => {
  const id = freshEvent({ hold_seconds: 8 });
  const page = await signIn(browser, "customer@example.com");
  await holdSeats(page, id, ["C-1", "C-2"]);
  await page.getByRole("button", { name: /^Pay BDT/ }).click();
  await page.getByRole("button", { name: /after 9 minutes/ }).click();
  const gateway = page.url();
  const reference = await page.getByRole("link", { name: "Back to the booking" }).getAttribute("href");
  await page.goto(reference!.replace("/bookings/", "/checkout/"));
  await expect(page.getByRole("heading", { name: "Your hold has ended" })).toBeVisible({ timeout: 12_000 });
  await expect(page.getByRole("link", { name: "Try the same seats" })).toBeVisible();

  const other = await signIn(browser, "customer2@example.com");
  await holdSeats(other, id, ["C-1", "C-2"]);
  await page.goto(gateway);
  await page.getByRole("button", { name: /Skip the wait/ }).click();
  await expect(page.getByText(/We owe you/)).toBeVisible({ timeout: 10_000 });
});

test("the organizer dashboard shows the seeded sales", async ({ browser }) => {
  const page = await signIn(browser, "organizer@example.com", PHONE);
  await page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Dhaka Winter Concert", exact: true }) })
    .first() // the seeded event is the oldest one
    .getByRole("link", { name: "Open the dashboard" })
    .click();
  // One day only (B5 and B6), so that tickets sold today do not change the result.
  await page.getByLabel("From").fill("2027-01-10");
  await page.getByLabel("To", { exact: true }).fill("2027-01-10");
  await expect(page.getByText("BDT 28,354")).toBeVisible();
  await noSidewaysScroll(page);
  await page.getByLabel("Email contains").fill("nobody");
  await expect(page.getByText("No booking matches these filters.")).toBeVisible();
});
