// The weekly flow from start to finish, through the real frontend and orchestrator:
// access code → This Week → Add to slip → Suggest stakes → Lock plan → Track record.
import { expect, test } from "@playwright/test";
import { ACCESS_CODE } from "./constants";

test("a user builds, sizes and locks the week's plan, and sees it on the track record", async ({ page }) => {
  await page.goto("/");

  // The orchestrator has an access code set, so the page asks for it before loading the week.
  await page.getByLabel("Access code").fill(ACCESS_CODE);
  await page.getByRole("button", { name: "Continue" }).click();

  // The real betting math ranks the fake week: two value bets first, the caution game after them.
  await expect(page.getByRole("heading", { name: "Week 12 best bets" })).toBeVisible();
  const cards = page.getByRole("article");
  await expect(cards).toHaveCount(4);
  await expect(cards.nth(0)).toContainText("Value");
  await expect(cards.nth(1)).toContainText("Value");
  await expect(cards.nth(2)).toContainText("Caution: far from market");
  await expect(cards.nth(3)).toContainText("No value bet");
  await expect(page.getByRole("button", { name: "Value bets 2" })).toBeVisible();

  // Add both value bets and open the slip.
  await cards.nth(0).getByRole("button", { name: "Add to slip" }).click();
  await cards.nth(1).getByRole("button", { name: "Add to slip" }).click();
  const slipLink = page.getByRole("link", { name: /Bet slip/ });
  await expect(slipLink).toContainText("2");
  await slipLink.click();

  // Suggest stakes: the orchestrator's /allocate sizes them with quarter Kelly and the caps.
  await expect(page.getByRole("heading", { name: "Bet slip · Week 12" })).toBeVisible();
  const lock = page.getByRole("button", { name: "Lock plan for Week 12" });
  await expect(lock).toBeDisabled();
  await page.getByRole("button", { name: "Suggest stakes" }).click();
  const summary = page.getByRole("region", { name: "If you bet this plan" });
  await expect(summary).toContainText("staked of $150 cap");
  await expect(page.getByText(/Stake \$\d+ · to win/)).toHaveCount(2);

  // Lock it: the orchestrator writes the plan, write-once.
  await lock.click();
  await expect(page.getByRole("heading", { name: "Plan locked" })).toBeVisible();
  await expect(page.getByText(/2 bets, \$\d+ staked/)).toBeVisible();

  // The track record now lists week 12 as locked and waiting for final scores.
  await page.getByRole("link", { name: "Go to Track record" }).click();
  await expect(page.getByRole("heading", { name: "2026 track record" })).toBeVisible();
  await expect(page.getByRole("row", { name: /^12 Locked: 2 bets/ })).toContainText("waiting for final scores");
});
