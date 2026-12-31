import { strFromU8, strToU8, unzip, zipSync } from "fflate";

const extensions = {
  json: "application/json", md: "text/markdown", txt: "text/plain; charset=utf-8", png: "image/png", jpg: "image/jpeg",
  jpeg: "image/jpeg", pdf: "application/pdf", zip: "application/zip",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
};

export const extension = (name) => name.split(".").at(-1).toLowerCase();
export const basename = (name) => name.split("/").at(-1);

export async function request(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The workbench could not reach the server. Check the local service and try again.");
  }
  if (response.ok) return response;
  const payload = await response.json().catch(() => null);
  const detail = Array.isArray(payload?.detail)
    ? payload.detail.map((issue) => `${issue.loc?.slice(1).join(".") || "Input"} — ${issue.msg}`).join("\n")
    : payload?.detail;
  throw new Error(typeof detail === "string" ? detail : `The server could not complete the request (HTTP ${response.status}).`);
}

export async function fetchJson(path, options) {
  return (await request(path, options)).json();
}

export async function readPackage(file, pasted) {
  if (!file && !pasted.trim()) throw new Error("Choose an Intermediate JSON file or paste its contents.");
  let data;
  try {
    data = JSON.parse((file ? await file.text() : pasted).replace(/^\uFEFF/, ""));
  } catch {
    throw new Error("The source must contain valid JSON.");
  }
  const packageData = data?.intermediate_package ?? data;
  if (!packageData?.document_metadata || !Array.isArray(packageData.modules)) {
    throw new Error("Choose a validated Intermediate JSON package with document metadata and modules.");
  }
  return packageData;
}

export function jsonBody(data) {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) };
}

const query = (values) => new URLSearchParams(values).toString();

export async function generate(source, output, config) {
  const pdf = source.kind === "pdf";
  const path = "/api/v1/sops/";
  let options;
  let packageData;
  if (pdf) {
    if (!source.file) throw new Error("Choose an SOP PDF to continue.");
    const form = new FormData();
    form.append("file", source.file);
    if (output === "video" && config.presentationSettings) {
      form.append("presentation_settings", JSON.stringify(config.presentationSettings));
    }
    if (config.visualReview && ["deck", "visual", "refine"].includes(output)) {
      form.append("visual_review", await config.visualReview.text());
    }
    if (output === "refine") {
      if (Boolean(config.prior) !== Boolean(config.digest.trim()) ||
          (config.digest && !/^[a-f0-9]{64}$/i.test(config.digest.trim()))) {
        throw new Error("Provide the previous verified PowerPoint and its 64-character SHA-256 digest.");
      }
      if (config.prior) {
        form.append("previous", config.prior);
        form.append("previous_sha256", config.digest.trim());
      }
    }
    options = { method: "POST", body: form };
  } else {
    packageData = await readPackage(source.file, source.pasted);
    options = output === "video" && config.presentationSettings
      ? jsonBody({ intermediate_package: packageData, presentation_settings: config.presentationSettings })
      : jsonBody(packageData);
  }

  const common = pdf ? { strict_grounding: config.strict } : {};
  if (output === "refine") {
    const params = { ai_ranking: config.aiRanking };
    if (config.verifiedCategory) params.verified_category = config.verifiedCategory;
    return readBundle(await request(`/workbench/refine?${query(params)}`, options));
  }
  if (output === "deck" || output === "visual") {
    const sumMode = config.summarizationMode || "mode_b_deterministic";
    const params = pdf
      ? { ...common, presentation_mode: output === "visual" ? "visual_training" : "production",
          summarization_mode: sumMode,
          ...(output === "deck" ? { preview: config.preview, training_mode: config.training,
            save_actual: config.saveDeck, animate: config.saveDeck && config.animate } : {}),
          ai_storyboard: config.aiStoryboard }
      : { bundle: true, preview: config.preview, training_mode: config.training, summarization_mode: sumMode };
    const result = await readBundle(await request(`${path}generate-pptx-from-${source.kind}?${query(params)}`, options));
    return packageData && result.report?.automated_checks_passed ? { ...result, packageData } : result;
  }
  const { params, promptMode } = promptParams(output, pdf, config);
  const routes = {
    prompt: pdf ? "generate-prompt" : "compile-from-json",
    video: pdf ? "generate-video-prompt" : "compile-video-from-json",
    external: "generate-ppt",
  };
  const data = await fetchJson(`${path}${routes[output]}?${query(params)}`, options);
  if (promptMode === "interactive" || promptMode === "copilot_skill") {
    if (!data?.compiled_interactive_prompt_markdown || !data?.interactive_storyboard) {
      throw new Error("Interactive prompt generation did not return an interactive storyboard and prompt.");
    }
    if (promptMode === "copilot_skill" && !Array.isArray(data?.copilot_skill_slide_prompts)) {
      throw new Error("Copilot @Create Interactive Slide generation did not return per-slide prompts.");
    }
    if (data?.interactive_validation_report && !data.interactive_validation_report.passed) {
      throw new Error("Interactive prompt specification validation failed closed. Review the validation report.");
    }
  }
  return { kind: "structured", data, output, promptMode };
}

function promptParams(output, pdf, config) {
  const params = { ...(pdf ? { strict_grounding: config.strict } : {}), save_to_disk: config.saveArtifacts };
  if (["prompt", "external"].includes(output) && config.branding?.enabled) {
    params.apply_branding = true;
    if (config.branding.profileId) params.branding_profile_id = config.branding.profileId;
  }
  let promptMode = null;
  if (output === "video") {
    params.narration_mode = config.narration;
    params.max_scene_chars = config.sceneChars;
  } else if (output === "prompt" || (pdf && output === "external")) {
    const interactive = config.promptMode !== "static";
    const resolvedVendor = config.promptMode === "copilot_skill"
      ? "copilot_create_interactive_slide"
      : (config.vendor || "microsoft_powerpoint_copilot");
    const sumMode = config.summarizationMode || "mode_b_deterministic";
    promptMode = interactive ? (resolvedVendor === "copilot_create_interactive_slide" ? "copilot_skill" : "interactive") : "static";
    params.interactive = interactive;
    if (output === "prompt") {
      params.summarization_mode = sumMode;
      if (sumMode === "mode_c_hybrid_llm") {
        params.use_llm = true;
      }
    }
    if (interactive) {
      params.vendor = resolvedVendor;
      params.use_llm = Boolean(config.useLlmPrompt) || (output === "prompt" && sumMode === "mode_c_hybrid_llm");
      if (output === "prompt" && config.batchSize) {
        params.batch_size = Number(config.batchSize);
      }
    }
  }
  return { params, promptMode };
}

const scopePath = "/workbench/prompt-scope";

// Reads the SOP on the server and suggests chapters. No AI model is called and nothing is saved.
export function outlineSop(file, signal) {
  const form = new FormData();
  form.append("file", file);
  return fetchJson(`${scopePath}/outline`, { method: "POST", body: form, signal });
}

// One prompt for each chosen part: the selected pages, or every suggested chapter.
export async function generateScoped(source, config, scope) {
  if (!source.file) throw new Error("Choose an SOP PDF to continue.");
  const { params } = promptParams("prompt", true, config);
  delete params.save_to_disk;
  const form = new FormData();
  form.append("file", source.file);
  form.append("scope", JSON.stringify(scope));
  const data = await fetchJson(`${scopePath}/prompts?${query(params)}`, { method: "POST", body: form });
  return { kind: "scoped", output: "scoped", data };
}

export function downloadPromptSet(parts, name) {
  const files = Object.fromEntries(parts.map((part) => [part.filename, strToU8(part.prompt)]));
  download(fileBlob(zipSync(files, { level: 1 }), "prompts.zip"), name);
}

export async function readBundle(input) {
  const blob = input instanceof File ? input : await input.blob();
  const name = input instanceof File ? input.name :
    input.headers.get("content-disposition")?.match(/filename="([^"]+)"/)?.[1] || "SOP_REVIEW.zip";
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const files = await new Promise((resolve, reject) => {
    let inflated = 0;
    unzip(bytes, {
      filter: ({ name, originalSize }) => {
        if (name.endsWith("/")) return false;
        inflated += originalSize;
        return inflated <= 768 * 1024 * 1024;
      },
    }, (error, entries) => {
      if (inflated > 768 * 1024 * 1024) resolve(null);
      else if (error) reject(new Error("This file is not a readable review ZIP."));
      else resolve(entries);
    });
  });
  if (!files) return { kind: "bundle", blob, name, files: {}, inspectionLimited: true };
  const reportName = files["FINAL_VALIDATION_REPORT.json"] ? "FINAL_VALIDATION_REPORT.json"
    : Object.keys(files).find((file) => /^[^/]+_VALIDATION\.json$/.test(file) && file !== "ANIMATION_VALIDATION_REPORT.json");
  const parse = (file) => files[file] ? JSON.parse(strFromU8(files[file])) : null;
  return {
    kind: "bundle", blob, name, files, report: reportName ? parse(reportName) : null,
    packageData: parse("SOURCE_INVENTORY.json"),
    run: parse("ACTUAL_PPT_RUN.json") || parse("CURRENT_RUN.json"),
  };
}

export function fileBlob(bytes, name) {
  return new Blob([bytes], { type: extensions[extension(name)] || "application/octet-stream" });
}

export function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = basename(filename);
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

export function textDownload(value, name) {
  const content = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  download(fileBlob(content, name), name);
}

export const brandingPath = "/api/v1/branding";
export const brandingLogoUrl = (id) => `${brandingPath}/logos/${encodeURIComponent(id)}`;
export const previewBranding = (settings, intermediatePackage = null, enabled = true) =>
  fetchJson(`${brandingPath}/preview`, jsonBody({
    settings, enabled, intermediate_package: intermediatePackage,
  }));

export async function downloadBrandedPromptPackage(prompt, filename, logo) {
  const asset = await request(brandingLogoUrl(logo.id));
  const promptName = basename(filename).replace(/[^a-z\d_.-]+/gi, "_").replace(/^\.+/, "") ||
    "POWERPOINT_TRAINING_PROMPT.md";
  const contents = zipSync({
    [promptName]: strToU8(prompt),
    [logo.filename]: new Uint8Array(await asset.arrayBuffer()),
  }, { level: 1 });
  download(fileBlob(contents, "prompt.zip"), promptName.replace(/\.md$/i, "_PACKAGE.zip"));
}

export function safeLink(raw) {
  try {
    const parsed = new URL(raw);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : null;
  } catch {
    return null;
  }
}

export const getPresentationCatalog = () => fetchJson("/api/v1/video-prompts/presentation-catalog");

export const getAvatarProfile = (avatarId = "") =>
  fetchJson(`/api/v1/video-prompts/avatar-profile${avatarId ? `?avatar_id=${encodeURIComponent(avatarId)}` : ""}`);

export const validatePresentationSettings = (presentationSettings) =>
  fetchJson("/api/v1/video-prompts/presentation-settings/validate", jsonBody({ presentation_settings: presentationSettings }));

export const previewVideoScenes = (payload) =>
  fetchJson("/api/v1/video-prompts/preview-scenes", jsonBody(payload));

export const regenerateVideoFromPackage = (
  packageData,
  presentationSettings,
  config,
) => {
  const params = query({
    save_to_disk: Boolean(config.saveArtifacts),
    narration_mode: config.narration,
    max_scene_chars: config.sceneChars,
  });
  return fetchJson(
    `/api/v1/sops/compile-video-from-json?${params}`,
    jsonBody({
      intermediate_package: packageData,
      presentation_settings: presentationSettings,
    }),
  );
};

export async function downloadVideoArtifact(artifact, payload, fallbackName) {
  const response = await request(`/api/v1/video-prompts/download/${artifact}`, jsonBody(payload));
  const filename =
    response.headers.get("content-disposition")?.match(/filename="([^"]+)"/)?.[1] || fallbackName;
  download(await response.blob(), filename);
}
