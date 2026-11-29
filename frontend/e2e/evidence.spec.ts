import { expect, test } from "@playwright/test";

test("모의 불일치에서 양측 출력과 원시 근거를 조회한다", async ({ page }) => {
  await page.goto("/#/new");
  await page.getByLabel("모의 시나리오").selectOption("mismatch");
  await page.getByRole("button", { name: "작업 등록" }).click();
  await expect(page.getByRole("heading", { name: "실행 상세" })).toBeVisible();
  await expect(page.getByTestId("fixture-verdict")).toContainText("불일치", {
    timeout: 30000,
  });
  await page
    .getByRole("button", { name: /케이스 열기/ })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "케이스 근거" }),
  ).toBeVisible();
  const output = page.getByTestId("original-stdout");
  await expect.poll(() => output.locator("pre").textContent()).toBe("hello\n");
  const raw = output.getByRole("link", { name: "원시 파일" });
  const res = await page.request.get((await raw.getAttribute("href"))!);
  expect(res.ok()).toBe(true);
  expect((await res.body()).toString("hex")).toBe("68656c6c6f0a");
  await expect(
    page.getByTestId("reconstruction-stdout").locator("pre"),
  ).toContainText("[fixture difference]");
  await output.getByRole("button", { name: "16진수 보기" }).click();
  await expect(output.locator("pre")).toHaveText("68 65 6c 6c 6f 0a");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
