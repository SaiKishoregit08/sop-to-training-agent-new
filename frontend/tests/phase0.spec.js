import { test, expect } from "@playwright/test";

test("training depth changes only the direct deck request", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Engine connected")).toBeVisible();
  await page.getByRole("button", { name: "Intermediate JSON", exact: true }).click();
  const json = await page.request.get("/test-fixtures/approved.json");
  await page.locator('input[aria-label="Upload JSON"]:visible, [aria-label="Training generation"] input[aria-label="Upload JSON"]').first()
    .setInputFiles({ name: "approved.json", mimeType: "application/json", buffer: await json.body() });
  await page.getByText("Generation settings", { exact: true }).click();
  const detail = page.getByLabel("Training detail");
  await expect(detail).toHaveValue("balanced");
  await detail.selectOption("concise");
  const deck = page.waitForResponse(r => r.url().includes("/sops/generate-pptx-from-json"));
  await page.getByRole("button", { name: "Generate PowerPoint", exact: true }).click();
  const generated = await deck;
  expect(new URL(generated.url()).searchParams.get("training_mode")).toBe("concise");
  expect(generated.ok()).toBeTruthy();
  await page.getByRole("radio", { name: /^PowerPoint prompt/i }).check();
  await expect(detail).toHaveCount(0);
  const prompt = page.waitForResponse(r => r.url().includes("/sops/compile-from-json"));
  await page.getByRole("button", { name: "Generate PowerPoint prompt", exact: true }).click();
  const response = await prompt;
  const params = new URL(response.url()).searchParams;
  for (const key of ["training_mode", "summarize_mode"]) {
    expect(params.has(key)).toBe(false);
  }
  expect(params.get("summarization_mode")).toBe("mode_b_deterministic");
  expect(params.get("interactive")).toBe("true");
  expect(params.get("use_llm")).toBe("false");
  const result = await response.json();
  expect(result.training_content.summarization_mode).toBe("mode_b_deterministic");
  expect(result.training_content.telemetry.llm_invocations).toBe(0);
});
