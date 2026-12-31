import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { unzipSync } from "fflate";

test("voice generation plays audio, downloads manifests, and regenerates a single segment", async ({ page }) => {
  await page.goto("/#voice");
  await page.getByRole("button", { name: "Plain text demo", exact: true }).click();
  await expect(page.getByText("Enter text to generate audio.", { exact: true })).toBeVisible();
  await page.getByLabel("Text to speak").fill("Hold for 5 minutes before moving the sealed container.");
  let submitAudio;
  const submission = new Promise((resolve) => { submitAudio = resolve; });
  await page.route(/\/synthesize\/text\?async_job=true$/, async (route) => { await submission; await route.continue(); });
  await page.getByRole("button", { name: "Generate audio" }).click();
  await expect(page.getByText("Submitting audio generation…")).toBeInViewport();
  submitAudio();
  const result = page.getByRole("region", { name: "Voice result" });
  await expect(result.getByText("DEMO AUDIO ONLY", { exact: true })).toBeVisible({ timeout: 20000 });
  await expect(page.getByText("Audio is ready to play and download.")).toBeVisible();
  await page.getByRole("button", { name: "View audio result" }).click();
  await expect(result).toBeFocused();
  const track = result.getByLabel("Combined narration");
  const wav = await page.request.get(await track.getAttribute("src"));
  expect(wav.headers()["content-type"]).toBe("audio/wav");
  expect((await wav.body()).subarray(0, 4).toString()).toBe("RIFF");

  const downloadPromise = page.waitForEvent("download");
  await result.getByRole("link", { name: "Download voice bundle" }).click();
  const download = await downloadPromise;
  const files = unzipSync(await readFile(await download.path()));
  for (const suffix of ["NARRATION_MANIFEST.json", "AUDIO_TIMING_MANIFEST.json", "SLIDE_BLUEPRINT.json", "FULL_NARRATION.wav"]) {
    expect(Object.keys(files).some((name) => name.endsWith(suffix))).toBeTruthy();
  }

  await result.getByText("Segments and timing", { exact: true }).click();
  await result.getByText(/Slide 1 · seg-001-01/).click();
  await result.getByLabel("Segment script").fill("Leave the sealed container in place for 5 minutes.");
  let finishRegeneration;
  const regeneration = new Promise((resolve) => { finishRegeneration = resolve; });
  await page.route("**/segments/*/regenerate", async (route) => { await regeneration; await route.continue(); });
  await result.getByRole("button", { name: "Regenerate segment" }).click();
  await expect(result.getByRole("button", { name: "Regenerating audio…" })).toBeDisabled();
  await expect(result.getByText("Regenerating this audio segment…")).toBeVisible();
  finishRegeneration();
  await expect(track).toHaveAttribute("src", /version=1$/);
  await expect(result.getByText("Segment audio and the combined track were updated.")).toBeVisible();
  await page.getByLabel("Text to speak").fill("A new narration to generate.");
  await expect(page.getByText("Audio is ready to play and download.")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "View previous audio result" })).toBeVisible();
});

test("JSON narration and blueprint preview keep their content and validate edits", async ({ page }) => {
  await page.goto("/#voice");
  await page.getByRole("button", { name: "Narration JSON", exact: true }).click();
  await page.getByRole("button", { name: "Load sample", exact: true }).click();
  await expect(page.getByLabel("Request JSON")).toHaveValue(/segments/);
  await expect(page.getByText("Sample JSON loaded.")).toBeVisible();
  await page.getByRole("button", { name: "Generate audio" }).click();
  await expect(page.getByRole("heading", { name: "Generated narration" })).toBeVisible();

  await page.getByRole("button", { name: "Slide Blueprint JSON", exact: true }).click();
  await page.getByRole("button", { name: "Load visual sample" }).click();
  await expect(page.getByLabel("Request JSON")).toHaveValue(/MULTISLIDE-VISUAL/);
  await page.getByLabel("Segments").selectOption("element");
  await page.getByRole("button", { name: "Preview narration" }).click();
  await page.getByText("Slide 1 · seg-001-01", { exact: true }).click();
  const script = page.getByLabel("Edit narration").first();
  const original = await script.inputValue();
  await script.fill("What did you learn?");
  await page.getByRole("button", { name: "Validate edits" }).click();
  await expect(page.getByText(/No-Question Rule violation/)).toBeVisible();
  await script.fill(original);
  await page.getByRole("button", { name: "Validate edits" }).click();
  await expect(page.getByText("Narration edits passed validation.")).toBeVisible();
  await page.getByRole("button", { name: "Generate audio" }).click();
  await expect(page.getByRole("region", { name: "Voice result" }).getByText(/^3 segments ·/)).toBeVisible({ timeout: 20000 });
  await expect(page.getByRole("region", { name: "Voice result" }).getByText(/visual_description/)).toBeVisible();
});

test("blueprint plays only reviewed slide-level scripts", async ({ page }) => {
  await page.goto("/#voice");
  await page.getByRole("button", { name: "Slide Blueprint JSON", exact: true }).click();
  await page.getByRole("button", { name: "Load visual sample" }).click();
  await page.getByLabel("Segments").selectOption("slide");
  await page.getByRole("button", { name: "Preview narration" }).click();
  const generate = page.getByRole("button", { name: "Generate audio" });
  await expect(generate).toBeDisabled();
  await page.getByLabel("I reviewed the blueprint slide scripts").check();
  await generate.click();
  await expect(page.getByRole("region", { name: "Voice result" }).getByText(/^2 segments ·/)).toBeVisible();
});


async function uploadDeck(page, fixture = "voice-phase1.pptx", filename = "review-deck.pptx") {
  const deck = await page.request.get(`/test-fixtures/${fixture}`);
  await page.getByLabel("PowerPoint file").setInputFiles({
    name: filename, mimeType: deck.headers()["content-type"], buffer: await deck.body(),
  });
}

const slideCard = (page, number) => page.locator(".voice-deck-slide").filter({ has: page.getByText(
  new RegExp(`^Slide ${number} ·`),
) });

test("PowerPoint supports audio for ready slides and retries unfinished slides", async ({ page }) => {
  await page.goto("/#voice");
  const requests = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/presentations/preview-stream")) requests.push(request);
  });
  await uploadDeck(page);
  await expect(page.getByText("4 slides loaded.")).toBeVisible();
  const narration = page.getByRole("button", { name: "Generate Narration", exact: true });
  await expect(narration).toBeDisabled();
  await page.getByLabel("Narration style").selectOption("deterministic");
  await narration.click();
  await expect(page.getByText("Narration processing finished.")).toBeVisible();
  expect(requests).toHaveLength(1);
  await expect(page.getByLabel("Slide scripts").locator("summary > span:first-child")).toHaveText([
    "Slide 1 · Cold transfer", "Slide 2 · Acceptance limits", "Slide 3 · Untitled", "Slide 4 · Untitled",
  ]);
  await expect(slideCard(page, 4).locator("summary").first()).toContainText("Skipped");
  await expect(slideCard(page, 3).locator("summary").first()).toContainText("Needs attention");
  const audio = page.getByRole("button", { name: "Generate audio" });
  const confirmation = page.getByLabel("I reviewed the deck scripts for internal-review audio");
  await expect(audio).toBeDisabled();
  await expect(confirmation).toBeEnabled();
  await expect(page.getByText("1 slide has no script available for review and will be silent.")).toBeVisible();
  const partialPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download completed scripts" }).click();
  const partial = await partialPromise;
  expect(partial.suggestedFilename()).toBe("review-deck_COMPLETED_NARRATION_SCRIPT.txt");
  const partialText = await readFile(await partial.path(), "utf8");
  expect(partialText).toContain("PARTIAL EXPORT — COMPLETED SCRIPTS ONLY");
  expect(partialText).toContain("NOT APPROVED / INTERNAL REVIEW");
  expect(partialText).toContain("Total slides: 4");
  expect(partialText).toContain("SLIDE 4\nUntitled\n\nSkipped — No narration required.");
  expect(partialText).toContain("within 30 minutes");
  expect(partialText).toContain("Script unavailable in this export.");

  await confirmation.check();
  await audio.click();
  const partialResult = page.getByRole("region", { name: "Voice result" });
  await expect(partialResult.getByText("Partial narration. 1 unfinished slide stays silent.")).toBeVisible({ timeout: 15000 });
  await partialResult.getByText("Segments and timing", { exact: true }).click();
  await expect(partialResult.getByText(/^Slide [12] ·/)).toHaveCount(2);
  await expect(partialResult.getByText(/^Slide [34] ·/)).toHaveCount(0);

  await page.getByLabel("Filter slides").selectOption("needs_attention");
  await expect(page.locator(".voice-deck-slide")).toHaveCount(1);
  await slideCard(page, 3).locator("summary").first().click();
  await page.getByLabel("Slide 3 visual description").fill("The photograph shows a sealed transfer container.");
  const retryResponse = page.waitForResponse("**/presentations/preview-stream");
  await page.getByRole("button", { name: "Retry Unfinished Slides" }).click();
  expect((await (await retryResponse).text()).split("\n").filter(Boolean).map(JSON.parse)
    .filter((event) => event.type === "writing").map((event) => event.slide_number)).toEqual([3]);
  await page.getByRole("button", { name: "View all scripts" }).click();
  await expect(slideCard(page, 3).locator("summary").first()).toContainText("Ready");
  await expect(slideCard(page, 2).getByText(/acceptable range for temperature is 2 to 8°C.*quarantine/)).toBeVisible();
  await slideCard(page, 2).getByRole("button", { name: "Regenerate slide 2" }).click();
  await expect(page.getByText("Slide 2 is ready.")).toBeVisible();

  const fullPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download scripts", exact: true }).click();
  const full = await fullPromise;
  expect(full.suggestedFilename()).toBe("review-deck_NARRATION_SCRIPT.txt");
  expect(await readFile(await full.path(), "utf8")).toContain("Estimated duration:");
  await expect(audio).toBeDisabled();
  await page.getByLabel("I reviewed the deck scripts for internal-review audio").check();
  await audio.click();
  const result = page.getByRole("region", { name: "Voice result" });
  await expect(result.getByText(/^4 slides ·/)).toBeVisible({ timeout: 15000 });
  const track = result.getByLabel("Combined narration");
  const wav = await page.request.get(await track.getAttribute("src"));
  expect((await wav.body()).subarray(0, 4).toString()).toBe("RIFF");
  await result.getByText("Segments and timing", { exact: true }).click();
  await result.getByText(/^Slide 2 · Acceptance limits/).click();
  await result.getByRole("button", { name: "Regenerate slide audio" }).click();
  await expect(track).toHaveAttribute("src", /version=1$/);
  const narratedDownload = page.waitForEvent("download");
  await result.getByRole("button", { name: "Download narrated PowerPoint" }).click();
  const deck = await narratedDownload;
  expect(deck.suggestedFilename()).toBe("review-deck_NARRATED_INTERNAL_REVIEW.pptx");
  expect((await readFile(await deck.path())).subarray(0, 2).toString()).toBe("PK");
  const preparation = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return url.pathname.endsWith("/narrated-powerpoint") && url.searchParams.get("back_controls") === "true";
  });
  const backDownload = page.waitForEvent("download");
  await result.getByRole("button", { name: "Download PowerPoint with Back controls" }).click();
  const exported = await backDownload;
  const prepared = await (await preparation).json();
  expect(new URL(exported.url()).pathname).toMatch(new RegExp(`/narrated-powerpoint/${prepared.download_id}$`));
  expect(exported.suggestedFilename()).toBe("review-deck_NARRATED_WITH_BACK_CONTROLS_INTERNAL_REVIEW.pptx");
  expect((await readFile(await exported.path())).subarray(0, 2).toString()).toBe("PK");
});

test("verified AI output downloads without approval and optional edits must be revalidated", async ({ page }) => {
  await page.goto("/#voice");
  await uploadDeck(page, "voice-single.pptx");
  await expect(page.getByLabel("Narration style")).toHaveValue("llm");
  await page.getByLabel(/Allow sending slide content/).check();
  await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
  await expect(page.getByRole("button", { name: "Download scripts", exact: true })).toBeEnabled();
  const card = slideCard(page, 1);
  await card.locator("summary").first().click();
  await expect(card.getByText(/finish the move within 30 minutes/)).toBeVisible();
  await expect(card.getByText(/PowerPoint-grounded/)).toBeVisible();
  await card.getByText("Spoken text preview", { exact: true }).click();
  await expect(card.getByText(/finish the move within thirty minutes/)).toBeVisible();
  const confirmation = page.getByLabel("I reviewed the deck scripts for internal-review audio");
  const audio = page.getByRole("button", { name: "Generate audio" });
  await confirmation.check();
  await expect(audio).toBeEnabled();
  await card.getByRole("button", { name: "Edit slide 1 script" }).click();
  const script = card.getByLabel("Slide 1 script");
  const original = await script.inputValue();
  await script.fill(original.replace("30 minutes", "90 minutes"));
  await card.getByRole("button", { name: "Validate slide 1 edits" }).click();
  await expect(card.getByRole("alert")).toBeVisible();
  await expect(audio).toBeDisabled();
  await expect(confirmation).not.toBeChecked();
  await expect(confirmation).toBeDisabled();
  await script.fill(original);
  await card.getByRole("button", { name: "Validate slide 1 edits" }).click();
  await expect(card.getByText("Slide 1 edits passed validation.")).toBeVisible();
  await confirmation.check();
  await audio.click();
  await expect(page.getByRole("region", { name: "Voice result" }).getByText(/^1 slides? ·/)).toBeVisible();
  await page.getByLabel("Target seconds per slide").fill("30");
  await expect(page.getByRole("region", { name: "Voice result" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Generate Narration", exact: true })).toBeEnabled();
});

test("AI batch exposes an accuracy failure and preserves verified scripts when regeneration fails", async ({ page }) => {
  await page.goto("/#voice");
  await uploadDeck(page);
  await page.getByLabel(/Allow sending slide content/).check();
  const previewResponse = page.waitForResponse("**/presentations/preview-stream");
  await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
  await expect(page.getByText("Narration processing finished.")).toBeVisible();
  const events = (await (await previewResponse).text()).trim().split("\n").map(JSON.parse);
  const first = events.find((event) => event.slide?.slide_number === 1).slide;
  const failed = events.find((event) => event.slide?.slide_number === 2).slide;
  expect(first.plan.presenter_quality_status).toBe("PASS");
  expect(first.instructor_review).toBeTruthy();
  expect(failed.narration_status).toBe("needs_attention");
  expect(failed.instructor_review).toBeNull();
  expect(failed.draft_review_receipt).toBeTruthy();
  await slideCard(page, 2).locator("summary").first().click();
  await expect(slideCard(page, 2).getByText("Draft — review before generating audio")).toBeVisible();
  await slideCard(page, 2).getByText("Diagnostics", { exact: true }).click();
  await expect(slideCard(page, 2).getByLabel("Slide generation diagnostics")).toContainText("gpt-5.6-luna");
  await expect(page.getByRole("button", { name: "Generate audio" })).toBeDisabled();

  await page.route("**/presentations/slide", (route) => route.fulfill({ json: {
    source_sha256: events[0].source_sha256,
    slides: [{ ...failed, slide_number: 1 }],
  } }), { times: 1 });
  const card = slideCard(page, 1);
  await card.locator("summary").first().click();
  await card.getByRole("button", { name: "Regenerate slide 1" }).click();
  await expect(card.getByText(/Kept the verified script/)).toBeVisible();
  await expect(card.getByText(first.script, { exact: true })).toBeVisible();
  await expect(card.locator("summary").first()).toContainText("Ready");

  await card.getByRole("button", { name: "Edit slide 1 script" }).click();
  await expect(card.locator("summary").first()).toContainText("Needs attention");
  await expect(page.getByText("Confirming review includes 1 draft on a slide marked Needs attention or Failed.")).toBeVisible();
  const confirmation = page.getByRole("checkbox", { name: "I reviewed the deck scripts for internal-review audio" });
  await expect(confirmation).toBeEnabled();
  await confirmation.check();
  await page.getByRole("button", { name: "Generate audio" }).click();
  const generated = page.getByRole("region", { name: "Voice result" });
  await generated.getByText("Segments and timing", { exact: true }).click();
  await expect(generated.getByText(/^Slide 2 · Acceptance limits/)).toBeVisible();
  await expect(generated.getByText(/^Slide 1 · Cold transfer/)).toHaveCount(0);
  await expect(slideCard(page, 2).locator("summary").first()).toContainText("Needs attention");
});

async function simulateStream(page, mode) {
  await page.addInitScript((mode) => {
    const fetchNative = window.fetch.bind(window);
    let first = true;
    window.fetch = async (path, options) => {
      if (!String(path).endsWith("/presentations/preview-stream") || !first) return fetchNative(path, options);
      first = false;
      const response = await fetchNative(path, { ...options, signal: undefined });
      const lines = (await response.text()).trim().split("\n");
      const firstSlide = lines.findIndex((line) => JSON.parse(line).type === "slide");
      const prefix = new TextEncoder().encode(lines.slice(0, firstSlide + 2).join("\n") + "\n");
      const tail = new TextEncoder().encode(lines.slice(firstSlide + 2).join("\n"));
      return new Response(new ReadableStream({
        async start(controller) {
          controller.enqueue(prefix.slice(0, 11));
          await new Promise((resolve) => setTimeout(resolve, 50));
          controller.enqueue(prefix.slice(11));
          if (mode === "held") {
            await new Promise((resolve) => { window.releaseOldStream = resolve; });
            controller.enqueue(tail);
          }
          controller.close();
        },
      }));
    };
  }, mode);
}

test("partial chunks and interrupted streams retain completed scripts and resume only unfinished slides", async ({ page }) => {
  await simulateStream(page, "interrupted");
  await page.goto("/#voice");
  await uploadDeck(page);
  await page.getByLabel("Narration style").selectOption("deterministic");
  await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Narration was interrupted.");
  await expect(slideCard(page, 1).locator("summary").first()).toContainText("Ready");
  const retryResponse = page.waitForResponse("**/presentations/preview-stream");
  await page.getByRole("button", { name: "Retry Unfinished Slides" }).click();
  expect((await (await retryResponse).text()).trim().split("\n").map(JSON.parse)
    .filter((event) => event.type === "writing").map((event) => event.slide_number)).toEqual([2, 3, 4]);
  await expect(slideCard(page, 4).locator("summary").first()).toContainText("Skipped");
  await expect(slideCard(page, 1).locator("summary").first()).toContainText("Ready");
});

test("live progress can be stopped and an old stream cannot reach a replacement deck", async ({ page }) => {
  await simulateStream(page, "held");
  await page.goto("/#voice");
  await uploadDeck(page);
  await page.getByLabel("Narration style").selectOption("deterministic");
  await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Processing slide 2 of 4" })).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveAttribute("value", "1");
  await expect(page.getByRole("button", { name: "Generate Narration", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Stop generation" }).click();
  await expect(page.getByText("Narration stopped. Completed scripts were kept.")).toBeVisible();
  await expect(slideCard(page, 1).locator("summary").first()).toContainText("Ready");
  await uploadDeck(page, "voice-single.pptx", "replacement.pptx");
  await expect(page.getByText("1 slide loaded.")).toBeVisible();
  await expect(page.getByText("replacement.pptx", { exact: true })).toBeVisible();
  await page.evaluate(() => window.releaseOldStream());
  await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
  await expect(page.getByText("Narration processing finished.")).toBeVisible();
  await expect(page.locator(".voice-deck-slide")).toHaveCount(1);
  await expect(slideCard(page, 1).locator("summary").first()).toContainText("Ready");
});

test("upload failures are readable on mobile and retry does not require choosing the file again", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#voice");
  await page.route("**/presentations/outline", (route) => route.fulfill({
    status: 503, json: { detail: "The PowerPoint reader is temporarily unavailable." },
  }), { times: 1 });
  await uploadDeck(page);
  await expect(page.getByRole("alert")).toContainText("The PowerPoint reader is temporarily unavailable.");
  await page.getByRole("button", { name: "Retry loading PowerPoint" }).click();
  await expect(page.getByText("4 slides loaded.")).toBeVisible();
});

for (const sample of [
  ["engineering", "visual_training_visual_lessons/SOP-ENG-047_VISUAL_TRAINING.pptx", 27],
  ["warehouse", "visual_training_visual_lessons/SOP-WH-082_VISUAL_TRAINING.pptx", 28],
  ["synthetic business", "presenter-v2/phase1/SYNTHETIC_REVIEW.pptx", 7],
]) {
  const [label, file, count] = sample;
  test(`local ${label} sample processes from a single browser action`, async ({ page }) => {
    const path = fileURLToPath(new URL(`../../output/${file}`, import.meta.url));
    test.skip(!existsSync(path), "The optional local sample is unavailable.");
    await page.goto("/#voice");
    await page.getByLabel("PowerPoint file").setInputFiles(path);
    await expect(page.getByText(`${count} slides loaded.`)).toBeVisible();
    await page.getByLabel("Narration style").selectOption("deterministic");
    const response = page.waitForResponse("**/presentations/preview-stream");
    await page.getByRole("button", { name: "Generate Narration", exact: true }).click();
    await expect(page.getByText("Narration processing finished.")).toBeVisible();
    const events = (await (await response).text()).trim().split("\n").map(JSON.parse);
    expect(events.at(-1).metrics).toMatchObject({ total: count, processed: count, model_calls: 0 });
    expect(events.at(-1).metrics.ready).toBeGreaterThan(0);
    await expect(page.locator(".voice-deck-slide")).toHaveCount(count);
  });
}
