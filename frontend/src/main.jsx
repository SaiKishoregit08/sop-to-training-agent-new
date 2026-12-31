import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDownToLine, ArrowRight, BookOpen, ChevronDown, ClipboardCheck, CloudUpload, Copy,
  ExternalLink, FileArchive, FileJson, FileText, Image, Info, Layers3, LoaderCircle,
  PackageCheck, Presentation, Settings as SettingsIcon, ShieldCheck, SlidersHorizontal, TriangleAlert, Video, Volume2, X,
} from "lucide-react";
import {
  basename, download, downloadPromptSet, extension, fetchJson, fileBlob, generate, generateScoped,
  jsonBody, outlineSop, previewVideoScenes, readBundle, readPackage, regenerateVideoFromPackage,
  safeLink, textDownload,
} from "./api.js";
import {
  ScenePreviewNavigator, VideoPresentationConfigurator, VideoResultSection,
} from "./video_customization.jsx";
import TrainingPackage from "./hybrid.jsx";
import VoiceGenerator from "./voice.jsx";
import BrandingSettings, { BrandingControls, BrandingDownloads, useBrandingWorkspace } from "./settings.jsx";
import sciagenWordmark from "./assets/sciagen-wordmark.png";
import "./styles.css";

const routes = [
  ["generate", "Generate training", Presentation],
  ["package", "Training package", PackageCheck],
  ["voice", "Voice generation", Volume2],
  ["assessments", "Assessments", ClipboardCheck],
  ["library", "Review library", BookOpen],
  ["settings", "Settings", SettingsIcon],
];

const outputs = [
  ["deck", "Editable PowerPoint", "Standard slide deck with traceability.", Presentation, "Generate PowerPoint"],
  ["visual", "Visual training deck", "Full source coverage, original forms, and slide previews.", Layers3, "Generate visual deck"],
  ["refine", "Refined training deck", "Verified layout refinements with before-and-after previews.", SlidersHorizontal, "Refine training deck"],
  ["prompt", "PowerPoint prompt", "Interactive visual Copilot brief or static slide plan.", FileText, "Generate PowerPoint prompt"],
  ["video", "Colossyan prompt", "Download a scene-by-scene narration brief.", Video, "Generate Colossyan prompt"],
  ["external", "External PowerPoint service", "Submit a generation job to the configured service.", ExternalLink, "Submit to PowerPoint service"],
];
const jsonOutputs = new Set(["deck", "prompt", "video"]);
const defaults = {
  strict: true, preview: true, training: "balanced", saveDeck: false, animate: false,
  aiStoryboard: false, aiRanking: false, saveArtifacts: false, narration: "deterministic",
  sceneChars: 950, visualReview: null, prior: null, digest: "", verifiedCategory: "",
  promptMode: "interactive", vendor: "microsoft_powerpoint_copilot", useLlmPrompt: false, batchSize: "",
  summarizationMode: "mode_b_deterministic",
  presentationSettings: null,
};
const blankSource = (kind) => ({ kind, file: null, pasted: "" });
const defaultBranding = (workspace) => ({
  enabled: Boolean(workspace?.preferences.enabled && workspace.preferences.default_profile_id),
  profileId: workspace?.preferences.default_profile_id || "",
});

function useResource(url, active = true) {
  const [state, setState] = useState({ data: null, error: "" });
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    fetchJson(url, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setState({ data, error: "" });
    }).catch((error) => {
      if (!controller.signal.aborted) setState({ data: null, error: error.message });
    });
    return () => controller.abort();
  }, [url, active]);
  return state;
}

function useTask() {
  const [state, setState] = useState({ result: null, running: false, error: "" });
  const generation = useRef(0);
  async function run(action) {
    const requestId = ++generation.current;
    setState({ result: null, running: true, error: "" });
    try {
      const result = await action();
      if (generation.current === requestId) setState({ result, running: false, error: "" });
    } catch (error) {
      if (generation.current === requestId) setState({ result: null, running: false, error: error.message });
    }
  }
  function clear() {
    generation.current += 1;
    setState({ result: null, running: false, error: "" });
  }
  return [state, run, clear];
}

function PageHeading({ title, children }) {
  return <header className="page-heading"><h1>{title}</h1><p>{children}</p></header>;
}

function SectionTitle({ title, children }) {
  return <header className="section-title"><h2>{title}</h2>{children && <p>{children}</p>}</header>;
}

function Notice({ kind = "info", title, children }) {
  const Icon = kind === "info" ? Info : TriangleAlert;
  return <div className={`notice ${kind}`} role={kind === "error" ? "alert" : undefined}>
    <Icon size={17} aria-hidden="true" />
    <div>{title && <strong>{title}</strong>}{children && <div>{children}</div>}</div>
  </div>;
}

function ResultAction({ target, message }) {
  return <><span role="status">{message}</span>
    <button type="button" className="button secondary" onClick={() => target.current?.focus()}>View result</button>
  </>;
}

function FilePicker({ id, label, accept, file, onChange }) {
  const input = useRef(null);
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    <input ref={input} id={id} type="file" accept={accept} onChange={(event) => onChange(event.target.files[0] || null)} />
    {file && <div className="file-selection"><span>{file.name}</span>
      <button type="button" className="text-button" onClick={() => {
        input.current.value = ""; onChange(null);
      }}>Clear file</button></div>}
  </div>;
}

function SourceInput({ source, onChange, id }) {
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const fileInput = useRef(null);
  const type = source.kind === "pdf" ? "PDF" : "JSON";
  function select(file) {
    if (!file) return;
    if (extension(file.name) !== source.kind) {
      setError(`Choose a .${source.kind} file.`);
      return;
    }
    setError("");
    onChange({ ...source, file, pasted: "" });
  }
  return <>
    <input ref={fileInput} aria-label={`Upload ${type}`} type="file" accept={`.${source.kind}`} hidden
      onChange={(event) => { select(event.target.files[0]); event.target.value = ""; }} />
    <div className={`drop-zone ${dragging ? "dragging" : ""}`}
      onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => { event.preventDefault(); setDragging(false); select(event.dataTransfer.files[0]); }}>
      {source.file ? <div className="selected-file">
        <span className="drop-icon"><FileText size={22} /></span>
        <div><strong>{source.file.name}</strong><span>{(source.file.size / 1024).toFixed(1)} KB · {type}</span></div>
        <button type="button" className="icon-button" aria-label={`Remove ${type}`}
          onClick={() => onChange({ ...source, file: null })}><X size={17} /></button>
      </div> : <>
        <span className="drop-icon"><CloudUpload size={23} /></span>
        <div><button type="button" className="text-button" onClick={() => fileInput.current.click()}>Choose {type}</button>
          <span className="drop-hint"> or drag it here</span></div>
        <small>{type === "PDF" ? "Original SOP document" : "Validated Intermediate JSON package"}</small>
      </>}
    </div>
    {error && <Notice kind="error">{error}</Notice>}
    {source.kind === "json" && <details className="paste">
      <summary>Paste JSON instead <ChevronDown size={15} /></summary>
      <label htmlFor={id} className="sr-only">Paste Intermediate JSON</label>
      <textarea id={id} spellCheck="false" rows="7" value={source.pasted} placeholder="Paste the Intermediate JSON package"
        onChange={(event) => onChange({ ...source, file: null, pasted: event.target.value })} />
    </details>}
  </>;
}

function Toggle({ checked, onChange, children, help, disabled }) {
  return <label className="toggle">
    <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} disabled={disabled} />
    <span>{children}{help && <small>{help}</small>}</span>
  </label>;
}

function GenerateOptions({ output, source, config, change, services }) {
  const pdf = source === "pdf";
  const direct = output === "deck";
  const visual = output === "visual";
  const refined = output === "refine";
  return <details className="settings">
    <summary><SlidersHorizontal size={17} /> Generation settings <ChevronDown size={16} className="chevron" /></summary>
    <div className="settings-body">
      {pdf && <Toggle checked={visual || refined || (direct && config.saveDeck) || config.strict} onChange={change("strict")}
        disabled={visual || refined || (direct && config.saveDeck)}
        help={visual || refined || (direct && config.saveDeck) ? "Required for this workflow." : "Require source verification before export."}>
        Strict source verification
      </Toggle>}
      {(direct || visual || output === "prompt") && <label className="field"><span>Content summarization</span>
        <select value={config.summarizationMode} onChange={(event) => change("summarizationMode")(event.target.value)}>
          <option value="mode_b_deterministic">Mode B — Deterministic instructional condensation</option>
          <option value="mode_c_hybrid_llm" disabled={services?.ai_configured === false}>Mode C — Hybrid LLM (configured model)</option>
          <option value="mode_a_baseline">Mode A — Baseline minimal rewriting</option>
        </select>
        <small>Shared training content layer across Editable PPTX, Visual Training, and Prompt outputs.</small>
      </label>}
      {direct && <>
        <label className="field"><span>Training detail</span>
          <select value={config.training} onChange={(event) => change("training")(event.target.value)}>
            <option value="balanced">Balanced</option><option value="concise">Concise</option><option value="comprehensive">Comprehensive</option>
          </select>
        </label>
        <Toggle checked={config.preview} onChange={change("preview")}>Build LibreOffice preview</Toggle>
      </>}
      {pdf && (direct || visual || refined) && <>
        {direct && <Toggle checked={config.saveDeck} onChange={change("saveDeck")}
          help="Save a verified deck to the engine’s ACTUAL_PPT location.">Save verified PowerPoint on server</Toggle>}
        {direct && config.saveDeck && <Toggle checked={config.animate} onChange={change("animate")}
          help="Requires Microsoft PowerPoint desktop on the server.">Create animated PowerPoint copy</Toggle>}
        {(direct || visual) && <Toggle checked={config.aiStoryboard} onChange={change("aiStoryboard")}
          help={services?.ai_configured === false ? "No model provider is configured." : "Send eligible training content to the configured model."}>Use AI storyboard</Toggle>}
        {refined && <Toggle checked={config.aiRanking} onChange={change("aiRanking")}
          help={services?.ai_configured === false ? "No model provider is configured." : "Send verified layout candidates to the configured model."}>Use AI layout ranking</Toggle>}
        <FilePicker id="visual-review" label="Visual-region review (optional)"
          accept=".json" file={config.visualReview} onChange={change("visualReview")} />
        {refined && <>
          <label className="field"><span>SOP category</span>
            <select value={config.verifiedCategory} onChange={(event) => change("verifiedCategory")(event.target.value)}>
              <option value="">Automatic classification</option>
              {Object.entries(services?.refinement_categories || {}).map(([code, label]) =>
                <option value={code} key={code}>{code} · {label}</option>)}
            </select>
            <small>Choose a category only if it has already been verified for this SOP.</small>
          </label>
          <FilePicker id="previous-pptx" label="Previous verified PowerPoint (optional)"
            accept=".pptx" file={config.prior} onChange={change("prior")} />
          <label className="field"><span>Previous PowerPoint SHA-256</span>
            <input value={config.digest} maxLength={64} spellCheck="false" onChange={(event) => change("digest")(event.target.value)}
              placeholder="64-character digest from verification" />
          </label>
        </>}
      </>}
      {output === "video" && <div className="field-row">
        <label className="field"><span>Narration</span>
          <select value={config.narration} onChange={(event) => change("narration")(event.target.value)}>
            <option value="deterministic">Deterministic</option><option value="llm">Configured AI model</option>
          </select>
        </label>
        <label className="field"><span>Characters per scene</span>
          <input type="number" min="1" required value={config.sceneChars} onChange={(event) => change("sceneChars")(event.target.value)} />
        </label>
      </div>}
      {(output === "prompt" || (pdf && output === "external")) && <>
        <label className="field"><span>Prompt mode</span>
          <select value={config.promptMode} onChange={(event) => {
            const nextMode = event.target.value;
            change("promptMode")(nextMode);
            if (nextMode === "copilot_skill") change("vendor")("copilot_create_interactive_slide");
            else if (nextMode === "interactive" && config.vendor === "copilot_create_interactive_slide") {
              change("vendor")("microsoft_powerpoint_copilot");
            }
          }}>
            <option value="interactive">Interactive Visual Training (Microsoft Copilot)</option>
            <option value="copilot_skill">Copilot @Create Interactive Slide Skill</option>
            <option value="static">Static Training Presentation</option>
          </select>
        </label>
        {config.promptMode !== "static" && <>
          <div className="field-row">
            <label className="field"><span>Target PPT vendor</span>
              <select value={config.promptMode === "copilot_skill" ? "copilot_create_interactive_slide" : config.vendor}
                onChange={(event) => {
                  const nextVendor = event.target.value;
                  change("vendor")(nextVendor);
                  change("promptMode")(nextVendor === "copilot_create_interactive_slide" ? "copilot_skill" : "interactive");
                }}>
                <option value="microsoft_powerpoint_copilot">Microsoft PowerPoint Copilot (Standard Animations)</option>
                <option value="copilot_create_interactive_slide">Microsoft PowerPoint Copilot (@Create Interactive Slide Skill)</option>
                <option value="gamma_ppt_api">External Deck / Gamma API</option>
                <option value="python_pptx_direct">Direct Local PPTX Builder</option>
              </select>
            </label>
            {output === "prompt" && <label className="field"><span>Slide batch export</span>
              <select value={config.batchSize} onChange={(event) => change("batchSize")(event.target.value)}>
                <option value="">Automatic (single prompt; auto-batch over 10 slides)</option>
                <option value="6">6 slides per batch</option>
                <option value="8">8 slides per batch</option>
                <option value="10">10 slides per batch</option>
              </select>
            </label>}
          </div>
          <Toggle checked={config.useLlmPrompt} onChange={change("useLlmPrompt")}
            disabled={services?.ai_configured === false}
            help={services?.ai_configured === false ? "No model provider is configured." : "Enrich visual scenes and instructor coaching with the configured LLM."}>
            Use AI scene &amp; content enrichment
          </Toggle>
        </>}
      </>}
      {["prompt", "video", "external"].includes(output) && <Toggle checked={config.saveArtifacts}
        onChange={change("saveArtifacts")}>Save prompt and JSON on server</Toggle>}
    </div>
  </details>;
}

const pageRanges = (pages) => pages.reduce((runs, page) => {
  const last = runs.at(-1);
  if (last && last[1] === page - 1) last[1] = page; else runs.push([page, page]);
  return runs;
}, []).map(([first, last]) => (first === last ? `${first}` : `${first}-${last}`)).join(", ");

// Optional. The usual button still creates one prompt from the whole SOP.
function ScopeOptions({ outline, pages, setPages, onChapters, onPages }) {
  const { data, loading } = outline;
  if (!loading && !data) return null;
  const toggle = (page, on) => setPages(on ? [...pages, page].sort((a, b) => a - b) : pages.filter((item) => item !== page));
  return <section className="card" aria-label="Pages and chapters">
    <SectionTitle title="Pages and chapters (optional)">
      Create one prompt from the whole SOP as usual, or narrow it here. Nothing extra is created until you choose it.
    </SectionTitle>
    {loading && <p role="status"><LoaderCircle size={16} className="spin" aria-hidden="true" /> Reading the SOP…</p>}
    {data && <>
      {data.chapters.length > 1 && <div className="scope-suggestion">
        <strong>Suggestion: {data.chapters.length} separate presentations, one for each chapter</strong>
        <small>Based on the headings of this SOP. Every statement goes into exactly one chapter.</small>
        <ol>{data.chapters.map((chapter, index) => <li key={`${index}-${chapter.title}`}>
          {chapter.title} <small>pages {pageRanges(chapter.pages)}</small></li>)}</ol>
        <button type="button" className="button secondary" onClick={onChapters}>Create a prompt for each chapter</button>
      </div>}
      <details className="result-details">
        <summary>Choose pages <ChevronDown size={15} /></summary>
        <div className="scope-pages" role="group" aria-label="SOP pages">{data.pages.map((row) => <label className="toggle" key={row.page}>
          <input type="checkbox" checked={pages.includes(row.page)} onChange={(event) => toggle(row.page, event.target.checked)} />
          <span>Page {row.page}<small>{row.sections.join(" · ") || "Cover and document control"}</small></span>
        </label>)}</div>
        <div className="form-actions">
          <button type="button" className="text-button" onClick={() => setPages(data.pages.map((row) => row.page))}>Select all</button>
          <button type="button" className="text-button" onClick={() => setPages([])}>Clear</button>
          <button type="button" className="button secondary" disabled={!pages.length} onClick={onPages}>
            {pages.length ? `Create prompt from ${pages.length === 1 ? "page" : "pages"} ${pageRanges(pages)}` : "Create prompt from selected pages"}
          </button>
        </div>
      </details>
    </>}
  </section>;
}

function ScopedResult({ result }) {
  const { data } = result;
  const [status, setStatus] = useState("");
  const chapters = data.mode === "chapters";
  const ready = data.parts.filter((part) => part.prompt);
  return <section className="card result-card" aria-label="Prompts by page or chapter">
    <div className="result-heading">
      <SectionTitle title={chapters ? `${ready.length} chapter ${ready.length === 1 ? "prompt" : "prompts"}` : "Prompt for the selected pages"}>
        {data.sop_id} · {data.title}</SectionTitle>
      {ready[0]?.watermark && <span className="badge warning">{ready[0].watermark}</span>}
    </div>
    {ready.length > 1 && <div className="download-actions">
      <button type="button" className="button secondary" onClick={() => downloadPromptSet(ready, `${data.sop_id}_CHAPTER_PROMPTS.zip`)}>
        <FileArchive size={16} aria-hidden="true" /> Download all prompts</button>
    </div>}
    {data.parts.map((part) => <section className="pack-output" key={part.index} aria-label={part.title}>
      <div className="library-title"><h3>{chapters ? `Chapter ${part.index}: ` : ""}{part.title}</h3>
        <span className={`badge ${part.prompt ? "positive" : "warning"}`}>{part.prompt ? `${part.slides} slides` : "Not created"}</span></div>
      <p>SOP pages {part.pages} · {part.statements} {part.statements === 1 ? "statement" : "statements"}</p>
      {part.problem && <Notice kind="warning">{part.problem}</Notice>}
      {part.safety_left_out > 0 && <Notice kind="warning">
        {part.safety_left_out} safety {part.safety_left_out === 1 ? "statement" : "statements"} of this SOP {part.safety_left_out === 1 ? "is" : "are"} on pages you did not select.
      </Notice>}
      {part.prompt && <>
        <div className="download-actions">
          <button type="button" className="button secondary" onClick={() => textDownload(part.prompt, part.filename)}>
            <ArrowDownToLine size={16} aria-hidden="true" /> Download prompt</button>
          <button type="button" className="button secondary" onClick={async () => {
            try { await navigator.clipboard.writeText(part.prompt); setStatus(`Copied: ${part.title}`); }
            catch { setStatus("Open the preview, select the text and copy it."); }
          }}><Copy size={16} aria-hidden="true" /> Copy</button>
        </div>
        <details className="result-details"><summary>Preview prompt <ChevronDown size={15} /></summary>
          <div className="prompt-preview"><textarea readOnly rows="14" aria-label={`Prompt: ${part.title}`} value={part.prompt} /></div>
        </details>
      </>}
    </section>)}
    <span role="status">{status}</span>
  </section>;
}

function Generator({ services, health, onUsePackage, onUseVoice, show, brandingWorkspace }) {
  const [source, setSource] = useState(blankSource("pdf"));
  const [output, setOutput] = useState("deck");
  const [config, setConfig] = useState(defaults);
  const [state, run] = useTask();
  const [jsonPreview, runJsonPreview, clearJsonPreview] = useTask();
  const [prompts, setPrompts] = useState({});
  const [activePrompt, setActivePrompt] = useState(null);
  const [brandingOverride, setBrandingOverride] = useState(null);
  const [outline, setOutline] = useState({ data: null, loading: false });
  const [pages, setPages] = useState([]);
  const branding = brandingOverride || defaultBranding(brandingWorkspace.data);
  const isPromptResult = state.result?.output === "prompt" || state.result?.output === "video";
  const result = isPromptResult ? prompts[activePrompt] : state.result;
  const resultRef = useRef(null);
  const { data: catalogData, error: catalogError } = useResource("/api/v1/video-prompts/presentation-catalog", output === "video");
  const catalog = catalogData?.catalog || null;

  useEffect(() => {
    if (catalog?.defaults && !config.presentationSettings) {
      setConfig((previous) => (previous.presentationSettings ? previous : {
        ...previous,
        presentationSettings: structuredClone(catalog.defaults),
      }));
    }
  }, [catalog, config.presentationSettings]);

  const selected = outputs.find(([value]) => value === output);
  const pdf = source.kind === "pdf";
  const scopeFile = pdf && output === "prompt" ? source.file : null;
  useEffect(() => {
    setPages([]);
    if (!scopeFile) { setOutline({ data: null, loading: false }); return undefined; }
    const controller = new AbortController();
    setOutline({ data: null, loading: true });
    // The suggestion is optional. If the SOP cannot be read here, the usual button reports why.
    outlineSop(scopeFile, controller.signal).then((data) => setOutline({ data, loading: false }))
      .catch(() => { if (!controller.signal.aborted) setOutline({ data: null, loading: false }); });
    return () => controller.abort();
  }, [scopeFile]);
  const createScoped = (scope) => run(() => generateScoped(source, { ...config, branding }, scope));
  const selectable = pdf ? outputs : outputs.filter(([id]) => jsonOutputs.has(id));
  const change = (name) => (value) => setConfig((previous) => ({ ...previous, [name]: value }));
  function changeSource(next) {
    setSource(next);
    setPrompts({});
    setActivePrompt(null);
    clearJsonPreview();
  }
  function changeInput(kind) {
    changeSource(blankSource(kind));
    if (kind === "json" && !jsonOutputs.has(output)) setOutput("deck");
  }
  async function handlePreviewJsonScenes() {
    runJsonPreview(async () => {
      const pkg = await readPackage(source.file, source.pasted);
      return previewVideoScenes({
        intermediate_package: pkg,
        presentation_settings: config.presentationSettings,
        narration_mode: config.narration,
        max_scene_chars: Number(config.sceneChars) || 950,
      });
    });
  }
  async function handleRegenerateVideo() {
    const pkg = prompts.video?.data?.intermediate_package;
    if (!pkg) return;
    await run(async () => {
      const regenerated = {
        kind: "structured",
        output: "video",
        compiledNarration: config.narration,
        compiledSceneChars: config.sceneChars,
        data: await regenerateVideoFromPackage(pkg, config.presentationSettings, config),
      };
      setPrompts((previous) => ({ ...previous, video: regenerated }));
      setActivePrompt("video");
      return regenerated;
    });
  }
  return <section hidden={!show}>
    <PageHeading title="Generate training">Turn your SOP into editable training slides or a prompt for your authoring tool.</PageHeading>
    <div className="workspace-grid">
      <form onSubmit={(event) => {
        event.preventDefault();
        run(async () => {
          const selectedBranding = ["prompt", "external"].includes(output) && !brandingOverride && !brandingWorkspace.data
            ? defaultBranding(await brandingWorkspace.reload()) : branding;
          const generated = await generate(source, output, { ...config, branding: selectedBranding });
          const compiled = output === "video"
            ? { ...generated, compiledNarration: config.narration, compiledSceneChars: config.sceneChars }
            : generated;
          if (output === "prompt" || output === "video") {
            setPrompts((previous) => ({ ...previous, [output]: compiled }));
            setActivePrompt(output);
          }
          return compiled;
        });
      }}>
        <fieldset className="work-form" disabled={state.running} aria-label="Training generation">
          <section className="card">
            <SectionTitle title="Source document">Start with the original SOP or a validated JSON package.</SectionTitle>
            <div className="segmented" role="group" aria-label="Source type">
              <button aria-pressed={pdf} type="button" onClick={() => { if (!pdf) changeInput("pdf"); }}><FileText size={16} /> SOP PDF</button>
              <button aria-pressed={!pdf} type="button" onClick={() => { if (pdf) changeInput("json"); }}><FileJson size={16} /> Intermediate JSON</button>
            </div>
            <SourceInput key={source.kind} id="generation-json" source={source} onChange={changeSource} />
          </section>
          <section className="card">
            <SectionTitle title="Choose an output">Select what you want to generate from this source.</SectionTitle>
            <div className="output-options" role="radiogroup" aria-label="Training output">
              {selectable.map(([id, name, description, Icon]) => <label className="output-option" key={id}>
                <input type="radio" name="training-output" value={id} checked={output === id} onChange={() => setOutput(id)} />
                <span className="option-icon"><Icon size={18} /></span>
                <span><strong>{name}</strong><small>{description}</small></span>
              </label>)}
            </div>
          </section>
          <GenerateOptions output={output} source={source.kind} config={config} change={change} services={services} />
          {scopeFile && <ScopeOptions outline={outline} pages={pages} setPages={setPages}
            onChapters={() => createScoped({ mode: "chapters", parts: outline.data.chapters.map(
              ({ title, pages: chapterPages, sections }) => ({ title, pages: chapterPages, sections })) })}
            onPages={() => createScoped({ mode: "pages", parts: [{ title: `Pages ${pageRanges(pages)}`, pages }] })} />}
          {show && ["prompt", "external"].includes(output) && <BrandingControls
            workspace={brandingWorkspace} selection={branding} source={source} onChange={setBrandingOverride}
            getPackage={async () => {
              if (!pdf && (source.file || source.pasted.trim())) return readPackage(source.file, source.pasted);
              return prompts.prompt?.data.intermediate_package ||
                (state.result?.output === "external" ? state.result.data.intermediate_package : null);
            }}
          />}
          {output === "video" && catalogError && <Notice kind="error" title="Presentation catalog unavailable">{catalogError}</Notice>}
          {output === "video" && !catalogError && (
            <VideoPresentationConfigurator
              catalog={catalog}
              settings={config.presentationSettings}
              onChange={change("presentationSettings")}
              disabled={state.running}
              canPreviewJson={!pdf && Boolean(source.file || source.pasted.trim())}
              previewRunning={jsonPreview.running}
              onPreviewJson={handlePreviewJsonScenes}
            />
          )}
          {output === "video" && jsonPreview.error && <Notice kind="error" title="Scene preview failed">{jsonPreview.error}</Notice>}
          {output === "video" && !pdf && jsonPreview.result?.video_script_plan && !result && (
            <section className="card">
              <ScenePreviewNavigator
                plan={jsonPreview.result.video_script_plan}
                catalog={catalog}
                settings={config.presentationSettings}
                onChangeSettings={(nextSettings) => {
                  change("presentationSettings")(nextSettings);
                  runJsonPreview(async () => {
                    const pkg = await readPackage(source.file, source.pasted);
                    return previewVideoScenes({
                      intermediate_package: pkg,
                      presentation_settings: nextSettings,
                      narration_mode: config.narration,
                      max_scene_chars: Number(config.sceneChars) || 950,
                      existing_video_script_plan: jsonPreview.result.video_script_plan,
                    });
                  });
                }}
                previewBusy={jsonPreview.running}
                title="Pre-compile scene preview"
              />
            </section>
          )}
          {output === "external" && <Notice kind="warning" title="External submission">
            {services?.external_powerpoint_configured === false ? "The external PowerPoint service is not configured on this server." :
              "Submitting sends the validated training payload to the configured PowerPoint provider."}
          </Notice>}
          {output === "refine" && services?.libreoffice_available === false &&
            <Notice kind="warning">Configure LibreOffice on the server to run full-SOP refinement.</Notice>}
          {state.error && <Notice kind="error" title="Generation stopped">{state.error}</Notice>}
          <div className="form-actions">
            <button className="button primary" type="submit">
              {state.running ? <><LoaderCircle size={18} className="spin" /> Working…</> : <>{selected[4]}<ArrowRight size={18} /></>}
            </button>
            {state.running && <span role="status">Processing and verifying your source. This may take several minutes.</span>}
            {result && <ResultAction target={resultRef} message="Training run finished." />}
          </div>
        </fieldset>
      </form>
      <aside className="run-aside" aria-label="Generation summary">
        <div className="card summary-card">
          <SectionTitle title="Run summary" />
          <dl className="summary-list">
            <div><dt>Source type</dt><dd>{pdf ? "SOP PDF" : "Intermediate JSON"}</dd></div>
            <div><dt>Source file</dt><dd>{source.file?.name || (source.pasted.trim() ? "Pasted JSON" : "Awaiting upload")}</dd></div>
            <div><dt>Output</dt><dd>{selected[1]}</dd></div>
            {output === "video" && config.presentationSettings && (
              <>
                <div><dt>Avatar</dt><dd>{catalog?.avatars?.find((a) => a.avatar_id === config.presentationSettings.avatar?.avatar_id)?.name || config.presentationSettings.avatar?.avatar_id}</dd></div>
                <div><dt>Theme</dt><dd>{catalog?.text_themes?.find((t) => t.theme_id === config.presentationSettings.text_theme?.theme_id)?.theme_name || config.presentationSettings.text_theme?.theme_id}</dd></div>
              </>
            )}
          </dl>
          <div className="review-note"><ShieldCheck size={20} /><div><strong>Review before release</strong>
            <p>Check the source citations, validation findings, and any rendered previews with your SME or QA reviewer.</p></div></div>
        </div>
        {health?.allow_unapproved_draft_review && <Notice title="Internal draft review enabled">
          Unapproved sources remain subject to the engine’s draft labeling and output rules.
        </Notice>}
      </aside>
    </div>
    {result && <div ref={resultRef} tabIndex={-1} className="generation-result">
      {isPromptResult && prompts.prompt && prompts.video && <div className="segmented" role="group" aria-label="Generated prompts">
        <button type="button" aria-pressed={activePrompt === "prompt"} onClick={() => setActivePrompt("prompt")}>PowerPoint prompt</button>
        <button type="button" aria-pressed={activePrompt === "video"} onClick={() => setActivePrompt("video")}>Colossyan prompt</button>
      </div>}
      {result.kind === "scoped" ? <ScopedResult key="scoped" result={result} /> : <Result
        key={result.output}
        result={result}
        catalog={catalog}
        presentationSettings={config.presentationSettings}
        onChangePresentationSettings={change("presentationSettings")}
        narrationConfig={{ narration: config.narration, sceneChars: config.sceneChars }}
        onRegenerate={handleRegenerateVideo}
        regenerating={state.running}
        onUsePackage={onUsePackage}
        onUseVoice={onUseVoice}
      />}
    </div>}
  </section>;
}

function Assessments({ sharedPackage, show }) {
  const [source, setSource] = useState(blankSource("json"));
  const [useShared, setUseShared] = useState(true);
  const [mode, setMode] = useState("demo");
  const [countType, setCountType] = useState("auto");
  const [count, setCount] = useState(10);
  const [save, setSave] = useState(false);
  const [state, run] = useTask();
  const resultRef = useRef(null);
  async function submit(event) {
    event.preventDefault();
    run(async () => {
      const data = sharedPackage && useShared ? sharedPackage : await readPackage(source.file, source.pasted);
      return fetchJson(`/api/v1/assessments/generate?save_to_disk=${save}`, jsonBody({
        intermediate_package: data, mode, count: countType === "custom" ? Number(count) : null,
      }));
    });
  }
  return <section hidden={!show}>
    <PageHeading title="Assessments">Create a separate draft quiz, answer key, and practical checklist from a validated SOP package.</PageHeading>
    <div className="workspace-grid">
      <form onSubmit={submit}><fieldset className="work-form" disabled={state.running} aria-label="Assessment generation">
        <section className="card">
          <SectionTitle title="Source package">Use the Intermediate JSON from an approved SOP.</SectionTitle>
          {sharedPackage && <Toggle checked={useShared} onChange={setUseShared}>
            Use {sharedPackage.document_metadata.sop_id} from the training result
          </Toggle>}
          {!(sharedPackage && useShared) && <SourceInput source={source} onChange={setSource} id="assessment-json" />}
        </section>
        <section className="card">
          <SectionTitle title="Assessment settings" />
          <div className="field-row">
            <label className="field"><span>Generation mode</span>
              <select value={mode} onChange={(event) => setMode(event.target.value)}>
                <option value="demo">Offline demo</option><option value="llm">Configured AI model</option>
              </select>
            </label>
            <label className="field"><span>Question count</span>
              <select value={countType} onChange={(event) => setCountType(event.target.value)}>
                <option value="auto">Automatic</option><option value="custom">Custom count</option>
              </select>
            </label>
          </div>
          {countType === "custom" && <label className="field"><span>Number of questions</span>
            <input type="number" required min="1" max="200" value={count} onChange={(event) => setCount(event.target.value)} />
          </label>}
          <Toggle checked={save} onChange={setSave}>Save assessment artifacts on server</Toggle>
        </section>
        {mode === "llm" && <Notice>Running this mode sends selected assessment content to the configured model.</Notice>}
        {state.error && <Notice kind="error" title="Assessment stopped">{state.error}</Notice>}
        <div className="form-actions"><button type="submit" className="button primary">
          {state.running ? <><LoaderCircle size={18} className="spin" /> Generating assessment…</> : <>Generate draft assessment<ArrowRight size={18} /></>}
        </button>
          {state.running && <span role="status">Preparing the draft assessment and validation report.</span>}
          {state.result && <ResultAction target={resultRef} message="Assessment run finished." />}
        </div>
      </fieldset></form>
      <aside><div className="card summary-card"><div className="review-note standalone"><ShieldCheck size={20} />
        <div><strong>Draft review only</strong><p>Assessment files require SME or QA approval before use and are generated separately from training slides.</p></div>
      </div></div></aside>
    </div>
    {state.result && <section ref={resultRef} tabIndex={-1} className="card result-card" aria-label="Assessment result">
      <div className="result-heading"><SectionTitle title="Draft assessment">
        {state.result.learner_quiz?.items?.length ?? 0} questions generated
      </SectionTitle><span className="badge warning">DRAFT REVIEW ONLY</span></div>
      {state.result.validation_report?.structural_status !== "PASS" ?
        <Notice kind="error" title="Draft validation found issues">
          Check the validation report before using the draft. {state.result.validation_report?.release_status?.replace(/_/g, " ")}
        </Notice> : <Notice title="Assessment validation">
          {state.result.validation_report.release_status === "BLOCKED_PENDING_SME_QA"
            ? "The draft requires SME or QA review before release."
            : state.result.validation_report.release_status?.replace(/_/g, " ")}
        </Notice>}
      <TextArtifacts artifacts={{
        "Learner quiz": state.result.learner_quiz, "Answer key": state.result.answer_key,
        "Practical checklist": state.result.practical_checklist, "Blueprint": state.result.assessment_blueprint,
        "Validation report": state.result.validation_report, "Authoring prompt": state.result.quiz_prompt,
        "Complete quiz package": state.result.quiz_package,
      }} />
    </section>}
  </section>;
}

function ArtifactDialog({ preview, close }) {
  const dialog = useRef(null);
  function dismiss() {
    dialog.current.close();
    close();
  }
  useEffect(() => {
    dialog.current.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previous; };
  }, []);
  return <dialog ref={dialog} className="artifact-dialog" aria-label={preview.label} onCancel={(event) => {
    event.preventDefault(); dismiss();
  }}>
    <div className="dialog-heading"><h2>{preview.label}</h2>
      <button type="button" className="icon-button" aria-label="Close preview" onClick={dismiss}><X size={20} /></button>
    </div>
    {preview.image ? <img src={preview.image} alt={preview.label} /> :
      <pre>{typeof preview.value === "string" ? preview.value : JSON.stringify(preview.value, null, 2)}</pre>}
  </dialog>;
}

function TextArtifacts({ artifacts }) {
  const [preview, setPreview] = useState(null);
  return <div className="artifact-list">
    {Object.entries(artifacts).filter(([, value]) => value != null).map(([label, value]) => {
      const filename = `${label.toLowerCase().replace(/ /g, "_")}.${typeof value === "string" ? "md" : "json"}`;
      return <div className="artifact-row" key={label}><FileText size={17} aria-hidden="true" />
        <button type="button" className="text-button" onClick={() => setPreview({ label, value })}>{label}</button>
        <button type="button" className="icon-button" title={`Download ${label}`} aria-label={`Download ${label}`}
          onClick={() => textDownload(value, filename)}><ArrowDownToLine size={17} /></button>
      </div>;
    })}
    {preview && <ArtifactDialog preview={preview} close={() => setPreview(null)} />}
  </div>;
}

function useBlobUrl(blob) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!blob) return;
    const value = URL.createObjectURL(blob);
    setUrl(value);
    return () => URL.revokeObjectURL(value);
  }, [blob]);
  return url;
}

function ArtifactImage({ bytes, name, label, canPreview = true }) {
  const [blob] = useState(() => fileBlob(bytes, name));
  const [open, setOpen] = useState(false);
  const url = useBlobUrl(blob);
  return <>
    {url && (canPreview ? <button type="button" className="preview-image" onClick={() => setOpen(true)}>
      <img src={url} alt={label} loading="lazy" /><span>{label}</span>
    </button> : <img src={url} alt={label} loading="lazy" />)}
    {open && <ArtifactDialog preview={{ label, image: url }} close={() => setOpen(false)} />}
  </>;
}

function readable(name) {
  return basename(name).replace(/\.[^.]+$/, "").replace(/_/g, " ");
}

function UseVoiceButton({ packageData, onUseVoice }) {
  const [state, run] = useTask();
  if (!onUseVoice || !packageData?.document_metadata || !packageData.modules) return null;
  return <>
    <button type="button" className="button secondary" disabled={state.running} onClick={() => run(async () => {
      const blueprint = await fetchJson("/api/v1/sops/voice-blueprint", jsonBody(packageData));
      onUseVoice(blueprint);
    })}><Volume2 size={17} /> {state.running ? "Preparing voice blueprint…" : "Use for voice generation"}</button>
    {state.error && <Notice kind="error">{state.error}</Notice>}
  </>;
}

function BundleResult({ result, onUsePackage, onUseVoice }) {
  const { report, run, files, packageData, blob, name } = result;
  const names = Object.keys(files).sort();
  const decks = names.filter((file) => extension(file) === "pptx");
  const cover = names.filter((file) => /CONTACT_SHEET|_PREVIEW\.png$/i.test(file));
  const slides = names.filter((file) => /^slides\/\d+\.png$/i.test(file));
  const comparisons = names.filter((file) => /^comparisons\/.*\.png$/i.test(file));
  const [selectedSlide, setSelectedSlide] = useState(0);
  const [preview, setPreview] = useState(null);
  const save = (file) => download(fileBlob(files[file], file), file);
  const shownSlide = slides[Math.min(selectedSlide, slides.length - 1)];
  const review = report?.validation_status || run?.review_status || "";
  const hasDeck = decks.length > 0;
  return <section className="card result-card" aria-label="PowerPoint result">
    <div className="result-heading"><SectionTitle title={report && !hasDeck ? "PowerPoint withheld" : "Review artifacts"}>
      {report?.sop_id && <>{report.sop_id} · {report.slide_count || 0} slides</>}
    </SectionTitle>{review && <span className={`badge ${review === "PASS" ? "positive" : "warning"}`}>
      {review === "PASS" ? "Checks passed" : review}
    </span>}</div>
    {result.inspectionLimited && <Notice title="Download the complete review ZIP">
      This bundle is too large to inspect in the browser. The download includes all original files.
    </Notice>}
    {report?.watermark && <Notice kind="warning" title={report.watermark} />}
    {report && (!hasDeck || report.issues?.length > 0) && <details className="result-details" open={!hasDeck}>
      <summary>Validation findings <ChevronDown size={16} /></summary>
      {report.issues?.length ? <ul className="findings">
        {report.issues.map((issue, index) => <li key={index}><strong>{issue.code || issue.severity}</strong>
          {issue.slide ? ` (slide ${issue.slide})` : ""} · {issue.message}</li>)}
      </ul> : <p>Review the downloadable validation report for the reason export stopped.</p>}
    </details>}
    {report && <div className="result-facts">
      <span>PowerPoint checks <strong>{report.automated_checks_passed ? "Passed" : "Held for review"}</strong></span>
      <span>Source verification <strong>{report.grounding?.status || "Not checked"}</strong></span>
      <span>LibreOffice <strong>{(report.render_status || "Not reported").replace(/_/g, " ")}</strong></span>
      {run?.animation_status && <span>Animation <strong>{run.animation_status.replace(/_/g, " ")}</strong></span>}
    </div>}
    <div className="download-actions">
      {decks.map((file, index) => <button type="button" key={file} className={`button ${index === 0 ? "primary" : "secondary"}`} onClick={() => save(file)}>
        <ArrowDownToLine size={17} />{file.includes("ANIMATED") ? "Animated PowerPoint" : decks.length > 2 ? basename(file) : "Download PowerPoint"}
      </button>)}
      <button type="button" className="button secondary" onClick={() => download(blob, name)}><FileArchive size={17} /> Download review ZIP</button>
      {packageData && hasDeck && report?.automated_checks_passed && <button type="button" className="button secondary" onClick={() => onUsePackage(packageData)}>
        <ClipboardCheck size={17} /> Use for assessment
      </button>}
      {hasDeck && report?.automated_checks_passed && <UseVoiceButton packageData={packageData} onUseVoice={onUseVoice} />}
    </div>
    {(cover.length > 0 || slides.length > 0 || comparisons.length > 0) && <details className="result-details" open>
      <summary>Rendered previews <ChevronDown size={16} /></summary>
      {shownSlide && <div className="slide-view">
        <label className="field"><span>Preview slide</span><select value={selectedSlide} onChange={(event) => setSelectedSlide(Number(event.target.value))}>
          {slides.map((_, index) => <option key={index} value={index}>Slide {index + 1} of {slides.length}</option>)}
        </select></label>
        <ArtifactImage key={shownSlide} bytes={files[shownSlide]} name={shownSlide} label={`Slide ${selectedSlide + 1}`} />
      </div>}
      {cover.length > 0 && <details className="result-details" open={!shownSlide}>
        <summary>Contact sheets <ChevronDown size={16} /></summary>
        <div className="preview-grid">{cover.map((file, index) => <ArtifactImage key={file} name={file} bytes={files[file]} label={`Contact sheet ${index + 1}`} />)}</div>
      </details>}
      {comparisons.length > 0 && <details className="result-details">
        <summary>Before-and-after slides <ChevronDown size={16} /></summary>
        <p>Comparison deck on the left. Refined deck on the right.</p>
        <div className="preview-grid">{comparisons.map((file) => <ArtifactImage key={file} name={file} bytes={files[file]}
          label={`Comparison ${readable(file)}`} />)}</div>
      </details>}
    </details>}
    <details className="result-details">
      <summary>Evidence, reports, and files <ChevronDown size={16} /></summary>
      <div className="artifact-list">{names.filter((file) => !decks.includes(file) && !slides.includes(file)).map((file) =>
        <div className="artifact-row" key={file}><FileText size={17} />
          {["json", "md"].includes(extension(file)) ? <button type="button" className="text-button" onClick={() => {
            const text = new TextDecoder().decode(files[file]);
            setPreview({ label: file, value: text });
          }}>{file}</button> : <span>{file}</span>}
          <button type="button" className="icon-button" aria-label={`Download ${file}`} title={`Download ${file}`} onClick={() => save(file)}>
            <ArrowDownToLine size={17} />
          </button>
        </div>)}</div>
    </details>
    {preview && <ArtifactDialog preview={preview} close={() => setPreview(null)} />}
  </section>;
}

function CopilotSkillSlideList({ sopId, slides }) {
  const [preview, setPreview] = useState(null);
  const [copiedId, setCopiedId] = useState("");
  if (!slides?.length) return null;
  const interactiveSlides = slides.filter((s) => s.is_interactive);
  const visibleSlides = interactiveSlides.length ? interactiveSlides : slides;
  return <details className="result-details" open>
    <summary>Individual @Create Interactive Slide prompts ({visibleSlides.length} slides) <ChevronDown size={16} /></summary>
    <div className="artifact-list">
      {visibleSlides.map((slide) => {
        const fname = `${sopId}_SLIDE_${String(slide.slide_number).padStart(2, "0")}_COPILOT_SKILL.md`;
        const label = `Slide ${slide.slide_number} — ${slide.title} (${slide.word_count} words)`;
        return <div className="artifact-row" key={slide.slide_id}>
          <FileText size={17} aria-hidden="true" />
          <button type="button" className="text-button" onClick={() => setPreview({ label, value: slide.prompt_markdown })}>
            {label}
          </button>
          <button type="button" className="text-button" onClick={async () => {
            try {
              await navigator.clipboard.writeText(slide.prompt_markdown);
              setCopiedId(slide.slide_id);
            } catch {
              setCopiedId(`err:${slide.slide_id}`);
            }
          }}>{copiedId === slide.slide_id ? "Copied" : copiedId === `err:${slide.slide_id}` ? "Download instead" : "Copy slide"}</button>
          <button type="button" className="icon-button" title={`Download Slide ${slide.slide_number} skill prompt`}
            aria-label={`Download Slide ${slide.slide_number} skill prompt`}
            onClick={() => textDownload(slide.prompt_markdown, fname)}>
            <ArrowDownToLine size={17} />
          </button>
        </div>;
      })}
    </div>
    {preview && <ArtifactDialog preview={preview} close={() => setPreview(null)} />}
  </details>;
}

function StructuredResult({ result, onUsePackage, onUseVoice }) {
  const { data, output, promptMode } = result;
  const [copyStatus, setCopyStatus] = useState("");
  const promptRef = useRef(null);
  const video = output === "video";
  const external = output === "external";
  const interactive = !video && (promptMode === "interactive" || promptMode === "copilot_skill");
  const isCopilotSkill = interactive && data.interactive_storyboard?.vendor_id === "copilot_create_interactive_slide";
  const promptLabel = video
    ? "Colossyan prompt"
    : isCopilotSkill
      ? "@Create Interactive Slide prompt"
      : interactive
        ? "Interactive PowerPoint prompt"
        : "PowerPoint prompt";
  const prompt = video
    ? data.compiled_video_prompt_markdown
    : interactive
      ? data.compiled_interactive_prompt_markdown
      : data.compiled_prompt_markdown;
  const filename = video
    ? `${data.sop_id}_COLOSSYAN_VIDEO_PROMPT.md`
    : isCopilotSkill
      ? `${data.sop_id}_COPILOT_CREATE_INTERACTIVE_SLIDE_PROMPT.md`
      : interactive
        ? `${data.sop_id}_INTERACTIVE_POWERPOINT_PROMPT.md`
        : `${data.sop_id}_POWERPOINT_TRAINING_PROMPT.md`;
  const jobUrl = safeLink(data.ppt_job?.download_url);
  const storyboard = data.interactive_storyboard;
  const interactiveReport = data.interactive_validation_report;
  const batches = Array.isArray(data.interactive_prompt_batches) ? data.interactive_prompt_batches : [];
  const skillSlides = Array.isArray(data.copilot_skill_slide_prompts) ? data.copilot_skill_slide_prompts : [];
  const artifacts = {
    "Prompt Markdown": external ? prompt : null,
    ...(interactive ? {
      "Interactive Storyboard": storyboard,
      "Interactive Validation Report": interactiveReport,
      ...(data.supporting_references_markdown ? { "Supporting References": data.supporting_references_markdown } : {}),
    } : {}),
    "Intermediate JSON": data.intermediate_package,
    [video ? "Video scene plan" : "Slide plan"]: video ? data.video_script_plan : data.slide_plan,
    "Source grounding report": data.grounding_report,
    "External job details": data.ppt_job,
  };
  for (const batch of batches) {
    artifacts[`Batch ${batch.batch_index} (${batch.label})`] = batch.markdown;
  }
  async function copyPrompt() {
    try {
      await navigator.clipboard.writeText(prompt);
      setCopyStatus("Prompt copied.");
    } catch {
      if (promptRef.current) {
        promptRef.current.focus();
        promptRef.current.select();
        setCopyStatus("Prompt selected. Use your keyboard’s Copy command.");
      } else {
        setCopyStatus("Clipboard unavailable. Download the Markdown file.");
      }
    }
  }
  if (interactive && (!prompt || !storyboard)) {
    return <section className="card result-card" aria-label="Prompt result">
      <Notice kind="error" title="Interactive prompt generation failed">
        Interactive mode was selected, but no validated interactive storyboard or prompt was returned.
      </Notice>
    </section>;
  }
  return <section className="card result-card" aria-label="Prompt result">
    <div className="result-heading"><SectionTitle title={external ? "External PowerPoint job" : isCopilotSkill ? "Generated @Create Interactive Slide prompts" : interactive ? "Generated interactive prompt" : "Generated prompt"}>
      {data.sop_id} · {video ? `${data.total_scenes} scenes` : `${data.total_slides} planned slides`}
      {interactive && storyboard?.summary_stats ? ` · ${storyboard.summary_stats.total_interactive_objects} interactive objects` : ""}
    </SectionTitle>{data.watermark_banner && <span className="badge warning">{data.watermark_banner}</span>}</div>
    <div className="result-facts">
      <span>Traceability <strong>{data.traceability_passed ? "Passed" : "Review required"}</strong></span>
      {interactive && storyboard && <span>Prompt mode <strong>{isCopilotSkill ? "@Create Interactive Slide Skill" : "Interactive"} ({storyboard.generation_mode})</strong></span>}
      {interactive && storyboard && <span>Target vendor <strong>{storyboard.vendor_id}</strong></span>}
      {interactive && interactiveReport && <span>Interactive checks <strong>{interactiveReport.specification_status}</strong></span>}
      {data.grounding_report && <span>Source verification <strong>{data.grounding_report.status}</strong></span>}
      {data.ppt_job && <span>External status <strong>{data.ppt_job.status}</strong></span>}
    </div>
    {interactive && interactiveReport?.pptx_interaction_status && <Notice title="Prompt validation scope">
      Prompt specification checks passed, but runtime Slide Show behavior depends on {storyboard?.vendor_id || "the target generator"} ({interactiveReport.pptx_interaction_status.replace(/_/g, " ").toLowerCase()}).
    </Notice>}
    <div className="download-actions">
      {!external && <button type="button" className="button primary" onClick={copyPrompt}><Copy size={17} /> Copy prompt</button>}
      <button type="button" className={`button ${external ? "primary" : "secondary"}`} onClick={() => textDownload(prompt, filename)}>
        <ArrowDownToLine size={17} /> Download prompt
      </button>
      {jobUrl && <a className="button secondary" href={jobUrl} target="_blank" rel="noreferrer">Open provider download <ExternalLink size={15} /></a>}
      <button type="button" className="button secondary" onClick={() => onUsePackage(data.intermediate_package)}>
        <ClipboardCheck size={17} /> Use for assessment
      </button>
      {data.traceability_passed && <UseVoiceButton packageData={data.intermediate_package} onUseVoice={onUseVoice} />}
    </div>
    <BrandingDownloads key={prompt} branding={data.branding} prompt={prompt} filename={filename} />
    {!external && <>
      <p className="prompt-copy-status" role="status">{copyStatus}</p>
      <div className="prompt-preview">
        <label className="field">{promptLabel} Markdown
          <textarea ref={promptRef} readOnly spellCheck={false} value={prompt} />
        </label>
      </div>
    </>}
    {isCopilotSkill && <CopilotSkillSlideList sopId={data.sop_id} slides={skillSlides} />}
    <TextArtifacts artifacts={artifacts} />
    {external && <div className="copy-row">
      <button type="button" className="text-button" onClick={copyPrompt}>Copy prompt</button>
      <span role="status">{copyStatus}</span>
    </div>}
  </section>;
}

function Result(props) {
  if (props.result.kind === "bundle") return <BundleResult {...props} />;
  if (props.result.output === "video") {
    return (
      <VideoResultSection
        result={props.result}
        catalog={props.catalog}
        presentationSettings={props.presentationSettings}
        onChangePresentationSettings={props.onChangePresentationSettings}
        narrationConfig={props.narrationConfig}
        onRegenerate={props.onRegenerate}
        regenerating={props.regenerating}
        onUsePackage={props.onUsePackage}
        onUseVoice={props.onUseVoice}
        UseVoiceButtonComponent={UseVoiceButton}
        TextArtifactsComponent={TextArtifacts}
      />
    );
  }
  return <StructuredResult {...props} />;
}

function ReviewLibrary({ show, onUsePackage }) {
  const { data, error } = useResource("/workbench/library", show);
  const [state, run] = useTask();
  const [preview, setPreview] = useState(null);
  const resultRef = useRef(null);
  return <section hidden={!show}>
    <PageHeading title="Review library">Open existing training decks, validation evidence, and visual comparisons.</PageHeading>
    {error && <Notice kind="error">{error}</Notice>}
    {!data && !error && <p role="status">Loading the review library…</p>}
    <div className="library-grid">
      {data?.map((entry) => <section key={entry.id} className="card library-card" aria-label={entry.title}>
        <div className="library-title"><span className="option-icon">{entry.id === "pilot" ? <FileArchive size={20} /> : <Presentation size={20} />}</span>
          <div><small>{entry.reference}</small><h2>{entry.title}</h2></div>
          <span className="badge warning">{entry.status}</span>
        </div>
        <div className="artifact-list">{entry.files.filter((file) => file.type !== "png").map((file) =>
          <div className="artifact-row" key={file.url}><FileText size={17} />
            <a href={file.url} target={file.type === "pdf" ? "_blank" : undefined}
              rel={file.type === "pdf" ? "noreferrer" : undefined}>{file.label}</a>
            {file.type === "pdf" ? <ExternalLink size={16} /> : <ArrowDownToLine size={16} />}
          </div>)}</div>
        {entry.files.some((file) => file.type === "png") && <details className="result-details">
          <summary>Side-by-side comparisons <ChevronDown size={16} /></summary>
          <div className="comparison-links">{entry.files.filter((file) => file.type === "png").map((file) =>
            <button type="button" className="button secondary" key={file.url} onClick={() => setPreview({ label: file.label, image: file.url })}>
              <Image size={16} />{file.label}</button>)}</div>
        </details>}
      </section>)}
    </div>
    <section className="card import-card">
      <SectionTitle title="Open a review ZIP">Inspect a bundle previously downloaded from this workbench.</SectionTitle>
      <label className="field"><span>Review ZIP</span>
        <input type="file" accept=".zip" disabled={state.running}
          onChange={(event) => { const file = event.target.files[0]; if (file) run(() => readBundle(file)); event.target.value = ""; }} />
      </label>
      {state.running && <p role="status">Opening review ZIP…</p>}
      {state.error && <Notice kind="error">{state.error}</Notice>}
      {state.result && <div className="form-actions"><ResultAction target={resultRef} message="Review ZIP opened." /></div>}
    </section>
    {state.result && <div ref={resultRef} tabIndex={-1}><Result result={state.result} onUsePackage={onUsePackage} /></div>}
    {preview && <ArtifactDialog preview={preview} close={() => setPreview(null)} />}
  </section>;
}

function selectedRoute() {
  const hash = location.hash.slice(1);
  return routes.some(([id]) => id === hash) ? hash : "generate";
}

function App() {
  const [route, setRoute] = useState(selectedRoute);
  const [handoff, setHandoff] = useState({ data: null, revision: 0 });
  const [voiceBlueprint, setVoiceBlueprint] = useState(null);
  const { data: health, error } = useResource("/health");
  const { data: services } = useResource("/workbench/status");
  // The page exists only while the server runs in shadow or staging mode.
  const { data: hybrid } = useResource("/workbench/hybrid/status");
  const visibleRoutes = routes.filter(([id]) => id !== "package" || hybrid?.enabled);
  const page = visibleRoutes.some(([id]) => id === route) ? route : "generate";
  const brandingWorkspace = useBrandingWorkspace();
  const main = useRef(null);
  useEffect(() => {
    function navigate() { setRoute(selectedRoute()); main.current.focus(); window.scrollTo(0, 0); }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  function usePackage(data) {
    setHandoff((previous) => ({ data, revision: previous.revision + 1 }));
    location.hash = "assessments";
  }
  function useVoice(blueprint) {
    setVoiceBlueprint(blueprint);
    location.hash = "voice";
  }
  return <div className="app-shell">
    <a className="skip" href="#workspace" onClick={(event) => { event.preventDefault(); main.current.focus(); }}>Skip to workspace</a>
    <aside className="sidebar">
      <a href="#generate" className="brand" aria-label="Sciagen SOP Training Workbench">
        <img src={sciagenWordmark} alt="" width="509" height="104" />
        <span>SOP Training Workbench</span>
      </a>
      <nav aria-label="Workflows">
        {visibleRoutes.map(([id, label, Icon]) => <a key={id} href={`#${id}`} aria-current={page === id ? "page" : undefined}>
          <Icon size={19} aria-hidden="true" /><span>{label}</span>
        </a>)}
      </nav>
      <div className="sidebar-footer"><ShieldCheck size={19} aria-hidden="true" /><span>Source traceability<br /><small>SME / QA review workflow</small></span></div>
    </aside>
    <div className="main-column">
      <header className="topbar"><span><Layers3 size={17} /> Training workspace</span>
        <span className={`service ${health ? "online" : error ? "offline" : ""}`}>
          <span aria-hidden="true" />{health ? "Engine connected" : error ? "Engine unavailable" : "Connecting…"}
        </span></header>
      <main id="workspace" ref={main} tabIndex={-1}>
        <Generator show={page === "generate"} services={services} health={health} onUsePackage={usePackage}
          onUseVoice={useVoice} brandingWorkspace={brandingWorkspace} />
        {hybrid?.enabled && <TrainingPackage show={page === "package"} status={hybrid} brandingWorkspace={brandingWorkspace} />}
        <VoiceGenerator show={route === "voice"} handoff={voiceBlueprint} />
        <Assessments key={handoff.revision} show={route === "assessments"} sharedPackage={handoff.data} />
        <ReviewLibrary show={route === "library"} onUsePackage={usePackage} />
        <BrandingSettings show={route === "settings"} workspace={brandingWorkspace} />
      </main>
    </div>
  </div>;
}

createRoot(document.getElementById("root")).render(<App />);
