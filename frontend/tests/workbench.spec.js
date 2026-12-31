import { expect, test } from "@playwright/test";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { strFromU8, unzipSync } from "fflate";

const radio = (page, name) => page.getByRole("radio", { name: new RegExp(`^${name}`, "i") });
const button = (page, name) => page.getByRole("button", { name, exact: true });
const result = (page) => page.getByRole("region", { name: "PowerPoint result" });

async function upload(page, name, source = "PDF") {
  const response = await page.request.get(`/test-fixtures/${name}`);
  expect(response.ok()).toBeTruthy();
  await page.locator(`input[aria-label="Upload ${source}"]:visible, [aria-label="Training generation"] input[aria-label="Upload ${source}"]`).first().setInputFiles({
    name, mimeType: source === "PDF" ? "application/pdf" : "application/json", buffer: await response.body(),
  });
}

async function getDownload(page, control) {
  const [download] = await Promise.all([page.waitForEvent("download"), control.click()]);
  const contents = await readFile(await download.path());
  expect(contents.byteLength).toBeGreaterThan(0);
  return { name: download.suggestedFilename(), contents };
}

async function resultBundle(page) {
  await expect(result(page)).toBeVisible({ timeout: 100000 });
  return unzipSync((await getDownload(page, button(page, "Download review ZIP"))).contents);
}

async function submit(page, label, route) {
  const [response] = await Promise.all([
    page.waitForResponse((response) => new URL(response.url()).pathname === route
      && response.request().method() === "POST", { timeout: 120000 }),
    button(page, label).click(),
  ]);
  return response;
}

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("Engine connected")).toBeVisible();
});

test("PDF prompt, artifact inspection, and assessment handoff", async ({ page }, testInfo) => {
  await page.screenshot({ path: testInfo.outputPath("desktop-workspace.png"), fullPage: true });
  await upload(page, "approved.pdf");
  await radio(page, "PowerPoint prompt").check();
  await page.getByText("Generation settings", { exact: true }).click();
  await expect(page.getByLabel("Prompt mode")).toHaveValue("interactive");
  await expect(page.getByLabel("Target PPT vendor")).toHaveValue("microsoft_powerpoint_copilot");
  await page.getByLabel("Slide batch export").selectOption("6");
  await page.getByLabel("Save prompt and JSON on server").check();
  const compiled = await submit(page, "Generate PowerPoint prompt", "/api/v1/sops/generate-prompt");
  const compiledUrl = new URL(compiled.url());
  expect(compiledUrl.searchParams.get("save_to_disk")).toBe("true");
  expect(compiledUrl.searchParams.get("interactive")).toBe("true");
  expect(compiledUrl.searchParams.get("vendor")).toBe("microsoft_powerpoint_copilot");
  expect(compiledUrl.searchParams.get("batch_size")).toBe("6");
  expect(compiled.ok(), await compiled.text()).toBeTruthy();
  await expect(page.getByRole("heading", { name: "Generated interactive prompt" })).toBeVisible();
  const markdown = (await compiled.json()).compiled_interactive_prompt_markdown;
  await button(page, "View result").click();
  await expect(page.locator(".generation-result")).toBeFocused();
  const preview = page.getByRole("textbox", { name: "Interactive PowerPoint prompt Markdown" });
  await expect(preview).toBeInViewport();
  expect(await preview.inputValue()).toBe(markdown);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await button(page, "Copy prompt").click();
  await expect(page.getByText("Prompt copied.", { exact: true })).toBeVisible();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied.replaceAll("\r\n", "\n")).toBe(markdown);
  await page.screenshot({ path: testInfo.outputPath("desktop-interactive-prompt.png"), fullPage: true });
  await button(page, "Interactive Storyboard").click();
  await expect(page.getByRole("dialog", { name: "Interactive Storyboard" })).toBeVisible();
  await page.keyboard.press("Escape");
  await button(page, "Interactive Validation Report").click();
  await expect(page.getByRole("dialog", { name: "Interactive Validation Report" })).toContainText("PASS");
  await page.keyboard.press("Escape");
  await button(page, "Slide plan").click();
  await expect(page.getByRole("dialog", { name: "Slide plan" })).toBeVisible();
  await page.keyboard.press("Escape");
  const prompt = await getDownload(page, button(page, "Download prompt"));
  expect(prompt.name).toContain("INTERACTIVE_POWERPOINT_PROMPT.md");
  expect(prompt.contents.toString()).toContain("SOP-TEST-833");
  expect(prompt.contents.toString()).toContain("Visual Scene & Illustration");
  await button(page, "Use for voice generation").click();
  await expect(page.getByRole("heading", { name: "Voice generation" })).toBeVisible();
  await expect(page.getByLabel("Request JSON")).toHaveValue(/SOP-TEST-833/);
  await button(page, "Preview narration").click();
  await expect(page.getByText("Slide 1 · seg-001-01", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Generate training" }).click();
  await button(page, "Use for assessment").click();
  await expect(page.getByLabel(/Use SOP-TEST-833/)).toBeChecked();
  await page.getByLabel("Save assessment artifacts on server").check();
  const assessment = await submit(page, "Generate draft assessment", "/api/v1/assessments/generate");
  expect(assessment.ok(), await assessment.text()).toBeTruthy();
  await expect(page.getByText("DRAFT REVIEW ONLY", { exact: true })).toBeVisible();
  for (const file of ["Learner quiz", "Answer key", "Practical checklist", "Blueprint", "Validation report", "Authoring prompt", "Complete quiz package"]) {
    expect((await getDownload(page, button(page, `Download ${file}`))).contents.length).toBeGreaterThan(0);
  }
  await page.getByLabel("Question count").selectOption("custom");
  await page.getByLabel("Number of questions").fill("2");
  await page.getByLabel("Generation mode").selectOption("llm");
  const custom = await submit(page, "Generate draft assessment", "/api/v1/assessments/generate");
  expect(custom.request().postDataJSON()).toMatchObject({ mode: "llm", count: 2 });
  expect(custom.ok(), await custom.text()).toBeTruthy();
  expect((await custom.json()).quiz_package.mode).toBe("llm");
});

test("PDF Colossyan and external job submission", async ({ page }) => {
  await upload(page, "approved.pdf");
  await radio(page, "Colossyan prompt").check();
  await page.getByText("Generation settings", { exact: true }).click();
  await page.getByLabel("Characters per scene").fill("1");
  const tooSmall = await submit(page, "Generate Colossyan prompt", "/api/v1/sops/generate-video-prompt");
  expect(tooSmall.status()).toBe(422);
  await expect(page.getByRole("alert")).toContainText("Increase Characters per scene");
  await page.getByRole("combobox", { name: "Narration", exact: true }).selectOption("llm");
  await page.getByLabel("Characters per scene").fill("1250");
  const compiled = await submit(page, "Generate Colossyan prompt", "/api/v1/sops/generate-video-prompt");
  expect(compiled.ok(), await compiled.text()).toBeTruthy();
  expect(new URL(compiled.url()).searchParams.get("max_scene_chars")).toBe("1250");
  await button(page, "View result").click();
  const preview = page.getByRole("textbox", { name: "Colossyan prompt Markdown" });
  await expect(preview).toBeInViewport();
  const markdown = (await compiled.json()).compiled_video_prompt_markdown;
  expect(await preview.inputValue()).toBe(markdown);
  await page.evaluate(() => Object.defineProperty(navigator, "clipboard", { value: undefined }));
  await button(page, "Copy prompt").click();
  await expect(preview).toBeFocused();
  expect(await preview.evaluate((field) => [field.selectionStart, field.selectionEnd])).toEqual([0, markdown.length]);
  await expect(page.getByText(/Prompt selected/)).toBeVisible();
  expect((await getDownload(page, button(page, "Download prompt"))).name).toContain("COLOSSYAN");
  await expect(button(page, "Video scene plan")).toBeVisible();
  await radio(page, "External PowerPoint service").check();
  const external = await submit(page, "Submit to PowerPoint service", "/api/v1/sops/generate-ppt");
  expect(external.ok(), await external.text()).toBeTruthy();
  await expect(page.getByRole("heading", { name: "External PowerPoint job" })).toBeVisible();
  await expect(page.getByText("accepted", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open provider download" })).toHaveAttribute("href", "https://example.invalid/training.pptx");
  await button(page, "External job details").click();
  await expect(page.getByRole("dialog")).toContainText("fixture-job");
});

test("JSON deck, prompt compilers, and malformed JSON handling", async ({ page }, testInfo) => {
  await button(page, "Intermediate JSON").click();
  await expect(page.getByRole("radio")).toHaveCount(3);
  await upload(page, "approved.json", "JSON");
  await page.getByText("Generation settings", { exact: true }).click();
  await page.getByLabel("Training detail").selectOption("comprehensive");
  const generated = await submit(page, "Generate PowerPoint", "/api/v1/sops/generate-pptx-from-json");
  expect(generated.ok(), await generated.text()).toBeTruthy();
  const jsonDeck = await resultBundle(page);
  expect(Object.keys(jsonDeck)).toEqual(expect.arrayContaining([expect.stringMatching(/TRAINING\.pptx$/)]));
  await expect(result(page).getByText("Not checked", { exact: true })).toBeVisible();
  await expect(button(page, "Use for assessment")).toBeVisible();
  await button(page, "Remove JSON").click();
  const generation = page.getByRole("group", { name: "Training generation" });
  await generation.getByText("Paste JSON instead").click();
  await generation.getByLabel("Paste Intermediate JSON").fill("{");
  await radio(page, "PowerPoint prompt").check();
  await button(page, "Generate PowerPoint prompt").click();
  await expect(page.getByRole("alert")).toContainText("valid JSON");
  const approved = await page.request.get("/test-fixtures/approved.json");
  await generation.getByLabel("Paste Intermediate JSON").fill(await approved.text());
  const prompt = await submit(page, "Generate PowerPoint prompt", "/api/v1/sops/compile-from-json");
  expect(prompt.ok(), await prompt.text()).toBeTruthy();
  expect(new URL(prompt.url()).searchParams.get("interactive")).toBe("true");
  await expect(page.getByRole("heading", { name: "Generated interactive prompt" })).toBeVisible();
  const interJsonPrompt = await getDownload(page, button(page, "Download prompt"));
  expect(interJsonPrompt.name).toContain("INTERACTIVE_POWERPOINT_PROMPT.md");
  await expect(button(page, "Download Intermediate JSON")).toBeVisible();
  await page.getByLabel("Prompt mode").selectOption("copilot_skill");
  const skillPrompt = await submit(page, "Generate PowerPoint prompt", "/api/v1/sops/compile-from-json");
  expect(skillPrompt.ok(), await skillPrompt.text()).toBeTruthy();
  expect(new URL(skillPrompt.url()).searchParams.get("vendor")).toBe("copilot_create_interactive_slide");
  await expect(page.getByRole("heading", { name: "Generated @Create Interactive Slide prompts" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("desktop-copilot-skill.png"), fullPage: true });
  const firstSkillBtn = page.locator("details").filter({ hasText: "Individual @Create Interactive Slide prompts" }).locator("button.text-button").first();
  await firstSkillBtn.click();
  await expect(page.getByRole("dialog")).toContainText("Use @Create Interactive Slide to");
  await button(page, "Close preview").click();
  const skillSlideDl = await getDownload(page, page.locator("details").filter({ hasText: "Individual @Create Interactive Slide prompts" }).locator("button.icon-button").first());
  expect(skillSlideDl.name).toMatch(/SLIDE_\d+_COPILOT_SKILL\.md$/);
  const skillDeckDl = await getDownload(page, button(page, "Download prompt"));
  expect(skillDeckDl.name).toContain("COPILOT_CREATE_INTERACTIVE_SLIDE_PROMPT.md");
  await page.getByLabel("Prompt mode").selectOption("static");
  const staticPrompt = await submit(page, "Generate PowerPoint prompt", "/api/v1/sops/compile-from-json");
  expect(staticPrompt.ok(), await staticPrompt.text()).toBeTruthy();
  expect(new URL(staticPrompt.url()).searchParams.get("interactive")).toBe("false");
  await expect(page.getByRole("heading", { name: "Generated prompt" })).toBeVisible();
  const staticDl = await getDownload(page, button(page, "Download prompt"));
  expect(staticDl.name).toContain("POWERPOINT_TRAINING_PROMPT.md");
  await radio(page, "Colossyan prompt").check();
  const video = await submit(page, "Generate Colossyan prompt", "/api/v1/sops/compile-video-from-json");
  expect(video.ok(), await video.text()).toBeTruthy();
  expect((await video.json()).total_scenes).toBeGreaterThan(0);
  const prompts = page.getByRole("group", { name: "Generated prompts" });
  await expect(prompts.getByRole("button", { name: "Colossyan prompt" })).toHaveAttribute("aria-pressed", "true");
  await prompts.getByRole("button", { name: "PowerPoint prompt" }).click();
  expect(await page.getByRole("textbox", { name: "PowerPoint prompt Markdown" }).inputValue())
    .toBe((await prompt.json()).compiled_prompt_markdown);
  await prompts.getByRole("button", { name: "Colossyan prompt" }).click();
  expect(await page.getByRole("textbox", { name: "Colossyan prompt Markdown" }).inputValue())
    .toBe((await video.json()).compiled_video_prompt_markdown);
  await generation.getByLabel("Paste Intermediate JSON").fill("{}");
  await expect(prompts).toHaveCount(0);
});

test("saved PDF PowerPoint, storyboard, LibreOffice preview, and animation fallback", async ({ page }) => {
  await upload(page, "approved.pdf");
  await page.getByText("Generation settings", { exact: true }).click();
  await page.getByLabel("Save verified PowerPoint on server").check();
  await page.getByLabel("Create animated PowerPoint copy").check();
  await page.getByLabel("Use AI storyboard").check();
  await page.getByLabel("Visual-region review (optional)").setInputFiles({
    name: "regions.json", mimeType: "application/json", buffer: Buffer.from("[]"),
  });
  const generated = await submit(page, "Generate PowerPoint", "/api/v1/sops/generate-pptx-from-pdf");
  expect(generated.ok()).toBeTruthy();
  const params = new URL(generated.url()).searchParams;
  expect(Object.fromEntries(params)).toMatchObject({ save_actual: "true", animate: "true", ai_storyboard: "true", preview: "true" });
  const bundle = await resultBundle(page);
  expect(bundle["ACTUAL_PPT.pptx"]).toBeTruthy();
  expect(JSON.parse(strFromU8(bundle["ACTUAL_PPT_RUN.json"]))).toMatchObject({ status: "published", animation_status: "unavailable" });
  const report = JSON.parse(strFromU8(bundle["SOP-TEST-833_VALIDATION.json"]));
  expect(report).toMatchObject({ render_status: "passed", validation_status: "REVIEW REQUIRED" });
  expect(report.storyboard.responses).toBeGreaterThan(0);
  const deck = await getDownload(page, button(page, "Download PowerPoint"));
  expect(deck.name).toBe("ACTUAL_PPT.pptx");
  await expect(page.getByRole("img", { name: "Contact sheet 1" })).toBeVisible();
});

test("visual training exposes slides, native deck, and evidence, and withholds unreadable sources", async ({ page }) => {
  await upload(page, "approved.pdf");
  await radio(page, "Visual training deck").check();
  await page.getByText("Generation settings", { exact: true }).click();
  await page.getByLabel("Use AI storyboard").check();
  const generated = await submit(page, "Generate visual deck", "/api/v1/sops/generate-pptx-from-pdf");
  expect(generated.ok()).toBeTruthy();
  expect(new URL(generated.url()).searchParams.get("ai_storyboard")).toBe("true");
  const bundle = await resultBundle(page);
  expect(bundle["ACTUAL_PPT.pptx"]).toBeTruthy();
  expect(bundle["SAVED_PPTX_OBJECT_VALIDATION.json"]).toBeTruthy();
  expect(bundle["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"]).toBeTruthy();
  const teaching = JSON.parse(strFromU8(bundle["TEACHING_CONTENT_VALIDATION.json"]));
  expect(teaching.decisions.some((decision) => decision.outcome === "accepted")).toBeTruthy();
  await page.getByLabel("Preview slide").selectOption("1");
  await page.getByRole("img", { name: "Slide 2" }).click();
  await expect(page.getByRole("dialog", { name: "Slide 2" })).toBeVisible();
  await button(page, "Close preview").click();
  await button(page, "Remove PDF").click();
  await upload(page, "scan.pdf");
  await button(page, "Generate visual deck").click();
  await expect(page.getByRole("heading", { name: "PowerPoint withheld" })).toBeVisible();
  await expect(button(page, "Download PowerPoint")).toHaveCount(0);
  await expect(button(page, "Use for assessment")).toHaveCount(0);
  await expect(button(page, "Download review ZIP")).toBeVisible();
});

test("full-SOP refinement verifies native layout, comparisons, and pinned prior input", async ({ page }) => {
  await upload(page, "approved.pdf");
  await radio(page, "Refined training deck").check();
  await page.getByText("Generation settings", { exact: true }).click();
  await page.getByLabel("SOP category").selectOption("T05-02");
  await page.getByLabel("Use AI layout ranking").check();
  const response = await submit(page, "Refine training deck", "/workbench/refine");
  expect(response.ok(), response.ok() ? "" : await response.text()).toBeTruthy();
  const bundle = await resultBundle(page);
  const deckName = "SOP-TEST-833_TRAINING_REFINED.pptx";
  const deck = Buffer.from(bundle[deckName]);
  const report = JSON.parse(strFromU8(bundle["FINAL_VALIDATION_REPORT.json"]));
  expect(report).toMatchObject({ render_status: "passed", validation_status: "REVIEW REQUIRED",
    refinement_comparison: "verified_baseline", pptx_sha256: createHash("sha256").update(deck).digest("hex") });
  expect(unzipSync(deck)["ppt/slides/slide1.xml"]).toBeTruthy();
  expect(bundle["SOURCE_TO_REFINED_SLIDE_CROSSWALK.json"]).toBeTruthy();
  expect(bundle["BASELINE_PREVIEW.pdf"]).toBeTruthy();
  expect(bundle["ADVISORY_PROVIDER_TELEMETRY.json"]).toBeTruthy();
  await page.getByLabel("Previous verified PowerPoint (optional)").setInputFiles({
    name: deckName, mimeType: "application/vnd.openxmlformats-officedocument.presentationml.presentation", buffer: deck,
  });
  await page.getByLabel("Previous PowerPoint SHA-256").fill("0".repeat(64));
  await button(page, "Refine training deck").click();
  await expect(page.getByRole("alert")).toContainText("does not match its supplied SHA-256 digest");
  await page.getByLabel("Previous PowerPoint SHA-256").fill(report.pptx_sha256);
  const prior = await submit(page, "Refine training deck", "/workbench/refine");
  expect(prior.ok(), prior.ok() ? "" : await prior.text()).toBeTruthy();
  const comparison = await resultBundle(page);
  expect(JSON.parse(strFromU8(comparison["FINAL_VALIDATION_REPORT.json"])).refinement_comparison).toBe("previous_verified_deck");
});

test("review library, blinded downloads, and comparison previews work on mobile", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("link", { name: "Review library" }).click();
  await expect(page.getByRole("heading", { name: "Review library" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Visual design corrections" })).toBeVisible();
  const packet = await getDownload(page, page.getByRole("link", { name: "Blinded packet and scorecard" }));
  const packetFiles = Object.keys(unzipSync(packet.contents));
  expect(packetFiles.some((file) => file.endsWith(".csv"))).toBeTruthy();
  expect(packetFiles.some((file) => /coordinator/i.test(file))).toBeFalsy();
  const correction = page.getByRole("region", { name: "Visual design corrections" });
  await page.screenshot({ path: testInfo.outputPath("mobile-library.png"), fullPage: true });
  await correction.getByText("Side-by-side comparisons").click();
  await button(page, "T15 comparison").click();
  await expect(page.getByRole("dialog", { name: "T15 comparison" })).toBeVisible();
  await expect(page.getByRole("img", { name: "T15 comparison" })).toBeVisible();
  await expect.poll(() => page.getByRole("img", { name: "T15 comparison" }).evaluate((image) => image.naturalWidth)).toBeGreaterThan(0);
  await page.keyboard.press("Escape");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const library = await (await page.request.get("/workbench/library")).json();
  for (const entry of library) {
    const responses = await Promise.all(entry.files.map((file) => page.request.head(file.url)));
    expect(responses.every((response) => response.ok())).toBeTruthy();
  }
});

test("ZIP import and server-side assessment eligibility", async ({ page }) => {
  await upload(page, "approved.pdf");
  await radio(page, "Visual training deck").check();
  const compiled = await submit(page, "Generate visual deck", "/api/v1/sops/generate-pptx-from-pdf");
  expect(compiled.ok()).toBeTruthy();
  const bytes = await compiled.body();
  await page.getByRole("link", { name: "Review library" }).click();
  await page.getByLabel("Review ZIP", { exact: true }).setInputFiles({ name: "Review.zip", mimeType: "application/zip", buffer: bytes });
  await expect(result(page)).toBeVisible({ timeout: 20000 });
  await expect(button(page, "Download PowerPoint")).toBeVisible();
  const approved = await (await page.request.get("/test-fixtures/approved.json")).json();
  approved.review_status = { ...approved.review_status, approval_status: "DRAFT", is_training_eligible: false,
    watermark_required: true, blocking_reasons: ["Pending QA approval"] };
  await page.getByRole("link", { name: "Assessments" }).click();
  const assessment = page.getByRole("group", { name: "Assessment generation" });
  await assessment.getByText("Paste JSON instead").click();
  await assessment.getByLabel("Paste Intermediate JSON").fill(JSON.stringify(approved));
  await button(page, "Generate draft assessment").click();
  await expect(page.getByRole("alert")).toContainText("not eligible");
});

test("Colossyan video customization, scene preview, stale invalidation, and downloads", async ({ page }) => {
  await upload(page, "approved.pdf");
  await radio(page, "Colossyan prompt").check();

  const customization = page.getByRole("region", { name: "Colossyan presentation customization" });
  await expect(customization).toBeVisible();
  const femaleCard = customization.locator('[data-avatar-id="professional_female"]');
  await expect(femaleCard.locator("img")).toHaveAttribute("src", "/images/avatars/professional_female.png");

  // Preview reusable avatar profile dynamically loaded from backend
  await customization.locator('[data-avatar-id="laboratory_trainer"]').getByRole("button", { name: "Preview" }).click();
  await expect(customization).toContainText("Laboratory Trainer · Profile details");

  // Select avatar, framing, gestures, voice tone/speed/pauses, theme & typography
  await customization.locator('[data-avatar-id="professional_male"]').getByRole("button", { name: "Select" }).click();
  await customization.getByLabel("Avatar position").selectOption("left");
  await customization.getByLabel("Avatar size").selectOption("large");
  await customization.getByLabel("Gesture style").selectOption("expressive");
  await customization.getByLabel("Presenter tone").selectOption("friendly");
  await customization.getByLabel("Speaking speed").selectOption("slow");
  await customization.getByLabel("Narration pauses").selectOption("deliberate");

  await customization.getByRole("group", { name: "Text theme" }).getByRole("button", { name: /Dark Professional/ }).click();
  await customization.getByLabel("Font weight").selectOption("bold");
  await customization.getByLabel("Text alignment").selectOption("center");
  await customization.getByLabel("Subtitle style").selectOption("minimal");

  const compiled = await submit(page, "Generate Colossyan prompt", "/api/v1/sops/generate-video-prompt");
  expect(compiled.ok(), await compiled.text()).toBeTruthy();

  const promptResult = page.getByRole("region", { name: "Prompt result" });
  await expect(promptResult).toBeVisible();
  await expect(promptResult.getByText("Outdated — regenerate required")).toHaveCount(0);
  await expect(promptResult).toContainText("Professional Male");
  await expect(promptResult).toContainText("Dark Professional");

  // Navigate scenes and apply a scene-level layout override -> marks old prompt outdated
  const scenePreview = promptResult.getByLabel("Scene preview");
  await scenePreview.getByRole("button", { name: "Next scene" }).click();
  await expect(scenePreview).toContainText("Scene 2 of");
  await scenePreview.getByLabel("Scene layout override for SCENE_002").selectOption("highlight");

  await expect(promptResult.getByText("Outdated — regenerate required")).toBeVisible();
  await expect(button(page, "Download prompt")).toBeDisabled();

  // Regenerate clears outdated state and enables Markdown, Scene JSON, and Subtitles downloads
  const regen = await submit(page, "Regenerate Colossyan prompt", "/api/v1/sops/compile-video-from-json");
  expect(regen.ok(), await regen.text()).toBeTruthy();
  await expect(promptResult.getByText("Outdated — regenerate required")).toHaveCount(0);

  const mdDownload = await getDownload(page, button(page, "Download prompt"));
  expect(mdDownload.name).toContain("COLOSSYAN_VIDEO_PROMPT.md");
  expect(mdDownload.contents.toString()).toContain("Dark Professional");
  expect(mdDownload.contents.toString()).toContain("position=left, size=large");

  const jsonDownload = await getDownload(page, button(page, "Download Scene JSON"));
  expect(jsonDownload.name).toContain("VIDEO_SCENES.json");
  expect(JSON.parse(jsonDownload.contents.toString()).scenes[1].layout_id).toBe("highlight");

  const subDownload = await getDownload(page, button(page, "Download Subtitles"));
  expect(subDownload.name).toContain("UNTIMED_SUBTITLES.txt");
  expect(subDownload.contents.toString()).toContain("Synchronization by the external video platform is required");

  // Switch to No Avatar mode, verify controls disable + voiceover notice shows, and regenerate
  await customization.locator('[data-avatar-id="no_avatar"]').getByRole("button", { name: "Select" }).click();
  await expect(customization.getByLabel("Avatar position")).toBeDisabled();
  await expect(customization).toContainText("No-avatar mode active");
  const noAvRegen = await submit(page, "Regenerate Colossyan prompt", "/api/v1/sops/compile-video-from-json");
  expect(noAvRegen.ok(), await noAvRegen.text()).toBeTruthy();
  const noAvMd = await getDownload(page, button(page, "Download prompt"));
  expect(noAvMd.contents.toString()).toContain("No On-Screen AI Avatar Mode (no_avatar)");
  expect(noAvMd.contents.toString()).not.toContain("Lip-Sync Instruction:");
});

test("Empty or unextractable SOP under Colossyan prompt displays clear stage extraction error", async ({ page }) => {
  await upload(page, "scan.pdf");
  await radio(page, "Colossyan prompt").check();
  const res = await submit(page, "Generate Colossyan prompt", "/api/v1/sops/generate-video-prompt");
  expect(res.status()).toBe(400);
  await expect(page.getByRole("alert")).toContainText("[Extraction] No readable text");
});
