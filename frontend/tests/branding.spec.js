import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { strFromU8, unzipSync } from "fflate";

const api = "/api/v1/branding";
const sectionHeading = "## 2A. Organization Branding & Presentation Customization";

async function runPrompt(page) {
  const response = page.waitForResponse((res) => res.url().includes("/api/v1/sops/compile-from-json"));
  await page.getByRole("button", { name: "Generate PowerPoint prompt", exact: true }).click();
  const result = await response;
  expect(result.ok(), await result.text()).toBeTruthy();
  return result.json();
}

async function downloadWith(page, action) {
  const response = page.waitForEvent("download");
  await action.click();
  const file = await response;
  return { name: file.suggestedFilename(), contents: await readFile(await file.path()) };
}

test("branding settings persist and generate one downloadable addition to the PowerPoint prompt", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Workflows" });
  await nav.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Settings", exact: true })).toBeVisible();
  const settings = page.getByRole("group", { name: "PowerPoint branding settings" });
  await settings.getByLabel("Configuration name").fill("Quality training");
  await settings.getByLabel("Company name", { exact: true }).fill("Quality Operations");
  await settings.getByLabel("Upload company logo").setInputFiles("src/assets/sciagen-wordmark.png");
  await expect(settings.getByAltText("Uploaded company logo")).toBeVisible();
  await settings.getByLabel("Logo position").selectOption("top_left");
  await settings.getByLabel("Primary colour HEX").fill("#030460");
  await settings.getByLabel("Accent colour HEX").fill("#02B4D8");
  await settings.getByLabel("Font family").selectOption("Museo Sans");
  await settings.getByLabel("Body font size (pt)").fill("19");
  await settings.getByRole("radio", { name: /Professional Training/ }).check();
  await settings.getByLabel("Layout preference").selectOption("structured");
  await settings.getByLabel("Enable optional custom header").check();
  await settings.getByLabel("Show company name in header").check();
  await settings.getByLabel("Enable optional custom footer").check();
  await settings.getByLabel("Custom footer text").fill("Slide {slide_number}");
  const preview = page.getByRole("complementary", { name: "Presentation preview" });
  await preview.getByLabel("Sample slide").selectOption("table");
  await expect(preview.getByRole("table")).toBeVisible();
  await preview.getByRole("button", { name: "Preview branding instructions" }).click();
  await expect(preview.getByLabel("Branding instruction Markdown")).toHaveValue(/Professional Training/);
  await settings.getByRole("button", { name: "Save changes" }).click();
  await expect(settings.getByText("Saved Quality training (version 1).")).toBeVisible();
  await settings.getByRole("button", { name: "Set as default" }).click();
  const master = settings.getByLabel("Apply branding settings to PowerPoint prompts");
  await expect(master).toBeEnabled();
  await master.check();
  await expect(settings.getByText("Default branding enabled.")).toBeVisible();

  await page.reload();
  await expect(master).toBeChecked();
  const state = await (await page.request.get(`${api}/workspace`)).json();
  const profileId = state.preferences.default_profile_id;
  await settings.getByLabel("Load configuration").selectOption(profileId);
  await expect(settings.getByLabel("Company name", { exact: true })).toHaveValue("Quality Operations");
  await expect(settings.getByAltText("Uploaded company logo")).toBeVisible();

  await nav.getByRole("link", { name: "Generate training" }).click();
  await page.getByRole("button", { name: "Intermediate JSON", exact: true }).click();
  const fixture = await page.request.get("/test-fixtures/approved.json");
  const generation = page.getByRole("group", { name: "Training generation" });
  await generation.locator("input[type=file]").first().setInputFiles({
    name: "approved.json", mimeType: "application/json", buffer: await fixture.body(),
  });
  await generation.getByRole("radio", { name: /PowerPoint prompt/ }).check();
  const branding = page.getByRole("region", { name: "Prompt branding" });
  await expect(branding.getByLabel("Apply branding settings")).toBeChecked();
  await expect(branding.getByLabel("Selected profile")).toHaveValue(profileId);
  await branding.getByRole("button", { name: "Preview branding instructions" }).click();
  await expect(branding.getByLabel("Branding instruction Markdown")).toHaveValue(/Quality Operations/);
  const interactive = await runPrompt(page);
  expect(interactive.compiled_interactive_prompt_markdown.split(sectionHeading)).toHaveLength(2);
  expect(interactive.compiled_interactive_prompt_markdown).toContain(interactive.branding.markdown);
  await generation.getByText("Generation settings", { exact: true }).click();
  await generation.getByLabel("Prompt mode").selectOption("static");
  const branded = await runPrompt(page);
  expect(branded.compiled_prompt_markdown.split(sectionHeading)).toHaveLength(2);
  await expect(branding.getByLabel("Branding instruction Markdown")).toHaveValue(branded.branding.markdown);
  const result = page.getByRole("region", { name: "Prompt result" });
  await expect(result.getByLabel("PowerPoint prompt Markdown")).toHaveValue(branded.compiled_prompt_markdown);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await result.getByRole("button", { name: "Copy prompt" }).click();
  await expect(result.getByText("Prompt copied.")).toBeVisible();
  expect((await page.evaluate(() => navigator.clipboard.readText())).replaceAll("\r\n", "\n"))
    .toBe(branded.compiled_prompt_markdown);

  const markdown = await downloadWith(page, result.getByRole("button", { name: "Download prompt", exact: true }));
  expect(markdown.contents.toString()).toBe(branded.compiled_prompt_markdown);
  const logo = await downloadWith(page, result.getByRole("link", { name: "Download logo" }));
  expect(logo.name).toBe("company_logo.png");
  const archive = await downloadWith(page, result.getByRole("button", { name: "Download prompt package" }));
  const entries = unzipSync(new Uint8Array(archive.contents));
  expect(Object.keys(entries).sort()).toEqual([markdown.name, logo.name].sort());
  expect(strFromU8(entries[markdown.name])).toBe(branded.compiled_prompt_markdown);
  expect(Buffer.from(entries[logo.name])).toEqual(logo.contents);

  await branding.getByLabel("Apply branding settings").uncheck();
  const plain = await runPrompt(page);
  expect(plain.compiled_prompt_markdown).toBe(branded.compiled_prompt_markdown.replace(`${branded.branding.markdown}\n\n`, ""));
  expect(plain.slide_plan).toEqual(branded.slide_plan);
});

test("settings fit a phone viewport and flag unusable palette contrast", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 850 });
  await page.goto("/#settings");
  await page.getByLabel("Body text colour HEX").fill("#EEEEEE");
  await expect(page.getByText("Body text colour #EEEEEE was omitted because it has insufficient text contrast.")).toBeVisible();
  const preview = page.getByRole("complementary", { name: "Presentation preview" });
  await preview.getByLabel("Sample slide").selectOption("warning");
  await expect(preview.getByText("Stop and report")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("a per-run branding configuration works on the PDF upload path", async ({ page }) => {
  await page.goto("/");
  await page.request.get(`${api}/workspace`);
  const profile = await (await page.request.post(`${api}/profiles`, {
    data: { name: "Fixture review", settings: { identity: { company_name: "Fixture Quality" }, template: "corporate" } },
  })).json();
  const fixture = await page.request.get("/test-fixtures/approved.pdf");
  const generation = page.getByRole("group", { name: "Training generation" });
  await generation.locator("input[type=file]").first().setInputFiles({
    name: "approved.pdf", mimeType: "application/pdf", buffer: await fixture.body(),
  });
  await generation.getByRole("radio", { name: /PowerPoint prompt/ }).check();
  const branding = page.getByRole("region", { name: "Prompt branding" });
  await branding.getByLabel("Selected profile").selectOption(profile.id);
  await expect(branding.getByLabel("Apply branding settings")).not.toBeChecked();
  await branding.getByLabel("Apply branding settings").check();
  const response = page.waitForResponse((res) => res.url().includes("/api/v1/sops/generate-prompt?"));
  await generation.getByRole("button", { name: "Generate PowerPoint prompt", exact: true }).click();
  const result = await response;
  expect(result.ok(), await result.text()).toBeTruthy();
  const data = await result.json();
  expect(data.traceability_passed).toBe(true);
  expect(data.branding.markdown).toContain("Fixture Quality");
  expect(new URL(result.url()).searchParams.get("branding_profile_id")).toBe(profile.id);
  expect((await (await page.request.get(`${api}/workspace`)).json()).preferences.enabled).toBe(false);
});
