import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine, ArrowRight, Check, ChevronDown, Circle, Copy, Info, LoaderCircle, ShieldCheck, SlidersHorizontal,
  Trash2, TriangleAlert,
} from "lucide-react";
import { extension, fetchJson, jsonBody, request } from "./api.js";
import { BrandingControls, BrandingDownloads } from "./settings.jsx";

const api = "/workbench/hybrid";
const choices = [
  ["static", "Static PowerPoint prompt", "One slide-by-slide brief for a standard deck."],
  ["interactive", "Interactive PowerPoint prompt", "A brief with reveals, scenarios and guided practice."],
  ["narration", "Narration script", "A spoken script matched to each slide."],
  ["audio", "Narration audio", "Local speech made from the checked script."],
  ["assessment", "Draft assessment", "A learner quiz with a separate answer key."],
];
const titles = {
  waiting: "Waiting to start", running: "Creating your training", stopping: "Stopping", complete: "Ready for review",
  partial: "Some outputs are ready", blocked: "The source needs attention", cancelled: "Stopped",
  interrupted: "Interrupted", stopped: "Could not finish",
};
const working = new Set(["waiting", "running", "stopping"]);
const stepText = { done: "Done", running: "In progress", waiting: "Waiting", attention: "Needs attention", stopped: "Stopped" };

function Message({ kind = "info", title, children }) {
  const Icon = kind === "info" ? Info : TriangleAlert;
  return <div className={`notice ${kind}`} role={kind === "error" ? "alert" : undefined}><Icon size={17} aria-hidden="true" />
    <div>{title && <strong>{title}</strong>}{children && <div>{children}</div>}</div></div>;
}

function PromptPreview({ file, branding }) {
  const [text, setText] = useState(null);
  const [note, setNote] = useState("");
  async function open(event) {
    if (!event.currentTarget.open || text !== null) return;
    try { setText(await (await request(file.url)).text()); } catch (problem) { setNote(problem.message); }
  }
  return <details className="result-details" onToggle={open}>
    <summary>Preview {file.label.toLowerCase()} <ChevronDown size={15} /></summary>
    {text !== null && <div className="prompt-preview">
      <textarea readOnly rows="14" aria-label={file.label} value={text} />
      <button type="button" className="button secondary" onClick={async () => {
        try { await navigator.clipboard.writeText(text); setNote("Copied"); } catch { setNote("Select the text and copy it."); }
      }}><Copy size={16} aria-hidden="true" /> Copy text</button>
      <BrandingDownloads branding={branding} prompt={text} filename={file.name} />
    </div>}
    <span role="status">{note}</span>
  </details>;
}

function NarrationWording({ run, disabled, onApply }) {
  const [rows, setRows] = useState(null);
  const [edits, setEdits] = useState({});
  const [error, setError] = useState("");
  async function open(event) {
    if (!event.currentTarget.open || rows) return;
    try { setRows(await fetchJson(`${api}/runs/${run.id}/narration`)); } catch (problem) { setError(problem.message); }
  }
  return <details className="result-details" onToggle={open}>
    <summary>Review and change slide wording <ChevronDown size={15} /></summary>
    {error && <Message kind="error">{error}</Message>}
    {rows && <>
      <p>Every wording offered here keeps the facts from the SOP. Only the slides you change are written again.</p>
      <ol className="pack-scripts">{rows.map((row) => <li key={row.slide_id}>
        <strong>Slide {row.number}: {row.title}</strong>
        {row.options.length > 1 && <label className="field"><span className="sr-only">Wording for slide {row.number}</span>
          <select value={edits[row.slide_id] ?? row.text} onChange={(event) => setEdits((old) => {
            const next = { ...old, [row.slide_id]: event.target.value };
            if (event.target.value === row.text) delete next[row.slide_id];
            return next;
          })}>{row.options.map((text, index) => <option key={text} value={text}>
            {index ? `Alternative ${index}` : "Current wording"}</option>)}</select></label>}
        <p>{edits[row.slide_id] ?? row.text}</p>
      </li>)}</ol>
      <button type="button" className="button secondary" disabled={disabled || !Object.keys(edits).length}
        onClick={() => onApply({ narration_edits: edits })}>Apply wording changes</button>
    </>}
  </details>;
}

function Output({ item, run, busy, onChange }) {
  const file = item.files[0];
  return <section className="pack-output" aria-label={item.label}>
    <div className="library-title"><h3>{item.label}</h3>
      <span className={`badge ${item.state === "ready" ? "positive" : item.state === "attention" ? "warning" : ""}`}>
        {item.state === "ready" ? "Ready for review" : item.state === "attention" ? "Needs attention" : "Not ready yet"}</span></div>
    {item.reason && <Message kind="warning">{item.reason}</Message>}
    {item.id === "assessment" && file && <p>Draft only. A subject expert or QA must approve it before learners use it.</p>}
    {item.files.length > 0 && <div className="download-actions">{item.files.map((entry) =>
      <a key={entry.name} className="button secondary" href={entry.url} download><ArrowDownToLine size={16} aria-hidden="true" /> {entry.label}</a>)}</div>}
    {file && item.id === "audio" && <audio controls preload="none" src={file.url} aria-label="Narration audio" />}
    {file && ["static", "interactive"].includes(item.id) && <PromptPreview file={file} branding={run.branding} />}
    {file && item.id === "narration" && <NarrationWording run={run} disabled={busy} onApply={onChange} />}
  </section>;
}

function RunCard({ run, busy, act, resultRef }) {
  const active = working.has(run.status);
  const done = run.steps.filter((step) => step.state === "done").length;
  return <section className="card result-card" aria-label="Training package result" ref={resultRef} tabIndex={-1}>
    <div className="result-heading"><header className="section-title"><h2>{titles[run.status]}</h2><p>{run.filename}</p></header>
      <span className="badge warning">DRAFT REVIEW ONLY</span></div>
    {run.problem && <Message kind="error">{run.problem}</Message>}
    <p role="status">{active ? run.steps.length ? `${done} of ${run.steps.length} steps done` : "Your run is in the queue." :
      run.corrections > 0 ? `${run.corrections} ${run.corrections === 1 ? "item was" : "items were"} corrected from the SOP automatically. Details are in the run report.` : ""}</p>
    {run.steps.length > 0 && <ol className="pack-steps" aria-label="Progress">{run.steps.map((step) => <li key={step.id} className={step.state}>
      {step.state === "done" ? <Check size={16} aria-hidden="true" /> : step.state === "running" ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> :
        step.state === "attention" ? <TriangleAlert size={16} aria-hidden="true" /> : <Circle size={16} aria-hidden="true" />}
      <span>{step.label}</span><small>{step.reused ? "Reused" : stepText[step.state]}</small></li>)}</ol>}
    {!active && run.outputs.map((item) => <Output key={`${run.id}-${item.id}`} item={item} run={run} busy={busy}
      onChange={(changes) => act(`runs/${run.id}/changes`, jsonBody(changes))} />)}
    <div className="form-actions">
      {active && <button type="button" className="button secondary" disabled={busy || run.status === "stopping"}
        onClick={() => act(`runs/${run.id}/cancel`, { method: "POST" })}>Stop</button>}
      {run.can_resume && <button type="button" className="button primary" disabled={busy}
        onClick={() => act(`runs/${run.id}/resume`, { method: "POST" })}>Continue</button>}
      {run.report_url && <a className="button secondary" href={run.report_url} download><ArrowDownToLine size={16} aria-hidden="true" /> Run report</a>}
    </div>
  </section>;
}

export default function TrainingPackage({ show, status, brandingWorkspace }) {
  const [file, setFile] = useState(null);
  const [selected, setSelected] = useState(["static", "interactive", "narration", "assessment"]);
  const [category, setCategory] = useState("");
  const [scope, setScope] = useState("");
  const [count, setCount] = useState("");
  const [voice, setVoice] = useState("");
  const [voices, setVoices] = useState(null);
  const [useAi, setUseAi] = useState(false);
  const [branding, setBranding] = useState({ enabled: false, profileId: "" });
  const [run, setRun] = useState(null);
  const [recent, setRecent] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const resultRef = useRef(null);
  const kind = file ? extension(file.name) : "pdf";
  const allowed = (id) => kind !== "pptx" || ["narration", "audio"].includes(id);
  const outputs = choices.map(([id]) => id).filter((id) => selected.includes(id) && allowed(id));
  const active = run && working.has(run.status);

  const refresh = () => fetchJson(`${api}/runs`).then(setRecent).catch(() => {});
  useEffect(() => { if (show && brandingWorkspace.data) refresh(); }, [show, brandingWorkspace.data]);
  useEffect(() => {
    if (!show || voices || !selected.includes("audio")) return;
    fetchJson("/api/v1/voice/voices?provider_id=piper_tts").then(setVoices).catch(() => setVoices([]));
  }, [show, voices, selected]);
  useEffect(() => {
    if (!active) return undefined;
    let current = true;
    const timer = setTimeout(async () => {
      try {
        const next = await fetchJson(`${api}/runs/${run.id}`);
        if (!current) return;
        setRun(next);
        if (!working.has(next.status)) refresh();
      } catch (problem) {
        // Keep checking after a brief connection loss.
        if (current) { setError(problem.message); setRun({ ...run }); }
      }
    }, 1000);
    return () => { current = false; clearTimeout(timer); };
  }, [run, active]);

  async function act(path, options) {
    setBusy(true);
    setError("");
    try {
      setRun(await fetchJson(`${api}/${path}`, options));
      refresh();
      resultRef.current?.focus();
    } catch (problem) { setError(problem.message); } finally { setBusy(false); }
  }

  function submit(event) {
    event.preventDefault();
    if (!file) { setError("Choose a file to continue."); return; }
    if (!outputs.length) { setError("Choose at least one output."); return; }
    const form = new FormData();
    form.append("file", file);
    form.append("options", JSON.stringify({
      outputs, use_ai: useAi, category: kind === "pdf" && category ? category : null,
      assessment_scope: scope || null, assessment_count: count ? Number(count) : null,
      voice: outputs.includes("audio") && voice ? voice : null,
    }));
    const profile = branding.enabled && branding.profileId
      ? `?${new URLSearchParams({ apply_branding: true, branding_profile_id: branding.profileId })}` : "";
    act(`runs${profile}`, { method: "POST", body: form });
  }

  async function remove(id) {
    setError("");
    try {
      await request(`${api}/runs/${id}`, { method: "DELETE" });
      if (run?.id === id) setRun(null);
      refresh();
    } catch (problem) { setError(problem.message); }
  }

  return <section hidden={!show}>
    <header className="page-heading"><h1>Training package</h1>
      <p>Create slide prompts, narration and a draft assessment from one SOP. Every output is checked against the source.</p></header>
    <div className="workspace-grid">
      <form onSubmit={submit} className="pack-form"><fieldset className="work-form" disabled={busy || active} aria-label="Training package">
        <section className="card">
          <header className="section-title"><h2>Source</h2><p>Upload an approved SOP PDF, a validated Intermediate JSON file, or a PowerPoint file to narrate.</p></header>
          <label className="field"><span>Source file</span>
            <input type="file" accept=".pdf,.json,.pptx" onChange={(event) => setFile(event.target.files[0] || null)} /></label>
          {kind === "pdf" && <label className="field"><span>SOP category</span>
            <select value={category} required={!useAi} onChange={(event) => setCategory(event.target.value)}>
              <option value="">{useAi ? "Identify automatically" : "Choose a category"}</option>
              {Object.entries(status.categories).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </select></label>}
        </section>
        <section className="card">
          <header className="section-title"><h2>Outputs</h2></header>
          {choices.map(([id, label, help]) => <label className="toggle" key={id}>
            <input type="checkbox" checked={selected.includes(id) && allowed(id)} disabled={!allowed(id) || (id === "audio" && voices?.length === 0)}
              onChange={(event) => setSelected((old) => event.target.checked ? [...old, id] : old.filter((item) => item !== id))} />
            <span>{label}<small>{help}</small></span></label>)}
          {voices?.length === 0 && selected.includes("audio") && <Message kind="warning">No local voice is installed on this server, so audio is not available.</Message>}
          {outputs.includes("audio") && voices?.length > 0 && <label className="field"><span>Voice</span>
            <select value={voice} onChange={(event) => setVoice(event.target.value)}><option value="">Default voice</option>
              {voices.map((item) => <option key={item.voice_id} value={item.voice_id}>{item.display_name}</option>)}</select></label>}
        </section>
        {outputs.includes("assessment") && <details className="settings">
          <summary><SlidersHorizontal size={17} /> Assessment settings <ChevronDown size={16} className="chevron" /></summary>
          <div className="settings-body"><div className="field-row">
            <label className="field"><span>Base questions on</span><select value={scope} onChange={(event) => setScope(event.target.value)}>
              <option value="">Recommended for this file</option><option value="instructional_design">What the lesson teaches</option>
              <option value="sop_knowledge">The whole SOP</option></select></label>
            <label className="field"><span>Number of questions</span>
              <input type="number" min="1" max="100" placeholder="Automatic" value={count} onChange={(event) => setCount(event.target.value)} /></label>
          </div></div></details>}
        {(outputs.includes("static") || outputs.includes("interactive")) && <BrandingControls workspace={brandingWorkspace}
          selection={branding} source={file} onChange={setBranding} getPackage={async () => null} />}
        {status.mode === "staging" && <section className="card">
          <label className="toggle"><input type="checkbox" checked={useAi} disabled={!status.ai_available} onChange={(event) => setUseAi(event.target.checked)} />
            <span>Use AI assistance<small>{status.ai_available
              ? "Sends this document to the authorized AI model. Facts are still checked against the SOP." : status.ai_reason}</small></span></label>
        </section>}
        {error && <Message kind="error">{error}</Message>}
        <div className="form-actions"><button type="submit" className="button primary">
          {active ? <><LoaderCircle size={18} className="spin" /> Creating…</> : <>Create training package<ArrowRight size={18} /></>}</button></div>
      </fieldset></form>
      <aside className="pack-aside"><div className="card summary-card"><div className="review-note standalone"><ShieldCheck size={20} /><div>
        <strong>{status.mode === "staging" ? "Controlled testing" : "Trial mode"}</strong>
        <p>Outputs are drafts for review and are kept apart from your other training files.</p></div></div></div>
        {recent.length > 0 && <section className="card" aria-label="Recent runs"><header className="section-title"><h2>Recent runs</h2></header>
          <ul className="pack-recent">{recent.map((item) => <li key={item.id}>
            <button type="button" className="text-button" disabled={busy} onClick={() => act(`runs/${item.id}`)}>{item.filename}</button>
            <small>{new Date(item.created_at).toLocaleString()} · {titles[item.status]}</small>
            {!working.has(item.status) && <button type="button" className="icon-button" aria-label={`Delete run ${item.filename}`}
              onClick={() => remove(item.id)}><Trash2 size={16} /></button>}
          </li>)}</ul></section>}
      </aside>
    </div>
    {run && <RunCard run={run} busy={busy} act={act} resultRef={resultRef} />}
  </section>;
}
