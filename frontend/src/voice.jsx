import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowDownToLine, Check, ChevronDown, LoaderCircle, TriangleAlert, Volume2 } from "lucide-react";
import { fetchJson, jsonBody, request, textDownload } from "./api.js";

const api = "/api/v1/voice";
const modes = [["powerpoint", "Upload PowerPoint"], ["text", "Plain text demo"], ["narration", "Narration JSON"], ["blueprint", "Slide Blueprint JSON"]];
const providerNames = { kokoro_onnx: "Kokoro ONNX", piper_tts: "Piper TTS" };
const evidenceNames = { text: "Slide text", table: "Table row", notes: "Speaker notes", visual: "Visual",
  chart: "Chart value", diagram: "Diagram connection" };
const deckStatuses = {
  pending: "Pending", processing: "Processing", ready: "Ready", skipped: "Skipped",
  needs_attention: "Needs attention", failed: "Failed",
};
const statusText = (status) => status?.replaceAll("_", " ") ?? "unavailable";
const narrationFindings = {
  PROVIDER_TIMEOUT: "The narration model timed out. Retry this slide.",
  PROVIDER_FAILURE: "The narration model was temporarily unavailable. Retry this slide.",
  INVALID_STRUCTURED_RESPONSE: "The narration model returned an unusable response. Retry this slide.",
  SLIDE_PROCESSING_FAILED: "The narration service could not process this slide. Retry it.",
  NO_QUESTION_RULE_VIOLATION: "This slide contains assessment content that cannot be narrated.",
  EMPTY_SLIDE: "There is not enough readable information to write narration for this slide.",
};

function ActionFeedback({ feedback, id }) {
  const Icon = feedback?.kind === "working" ? LoaderCircle : feedback?.kind === "success" ? Check : TriangleAlert;
  return <div id={id} className="voice-feedback" aria-live="polite" aria-atomic="true">
    {feedback && <div className={`notice ${feedback.kind}`} role={feedback.kind === "error" ? "alert" : undefined}>
      <Icon size={16} aria-hidden="true" className={feedback.kind === "working" ? "spin" : undefined} />
      <span>{feedback.message}</span>
    </div>}
  </div>;
}

function parseSource(text, mode) {
  if (mode === "text" || !text.trim()) return null;
  try {
    const value = JSON.parse(text.replace(/^\uFEFF/, ""));
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    return mode === "blueprint" && !("blueprint" in value) ? { blueprint: value } : value;
  } catch {
    return null;
  }
}

function useVoiceResource(url, active) {
  const [state, setState] = useState({});
  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    fetchJson(url, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setState({ url, data });
    }).catch((error) => {
      if (!controller.signal.aborted) setState({ url, error: error.message });
    });
    return () => controller.abort();
  }, [url, active]);
  return state.url === url ? state : {};
}

function AudioTrack({ base, asset, wav, mp3, version }) {
  const [feedback, setFeedback] = useState(null);
  const url = `${base}/audio/${encodeURIComponent(asset)}`;
  const wavUrl = `${url}?fmt=wav&version=${version}`;
  const requestDownload = (format) => setFeedback({ kind: "success", message: `${format} download requested.` });
  return <><div className="voice-audio">
    <audio controls preload="none" src={wavUrl} aria-label={asset === "combined" ? "Combined narration" : `Audio for ${asset}`}
      onPlay={() => setFeedback(null)} onError={() => setFeedback({ kind: "error", message: "Audio could not be played. Try the WAV download or generate the audio again." })} />
    <div className="download-actions">
      <a className="button secondary" href={wavUrl} download={wav?.split("/").at(-1) || `${asset}.wav`} onClick={() => requestDownload("WAV")}>WAV</a>
      {mp3 && <a className="button secondary" href={`${url}?fmt=mp3&version=${version}`}
        download={mp3.split("/").at(-1)} onClick={() => requestDownload("MP3")}>MP3</a>}
    </div>
  </div><ActionFeedback feedback={feedback} /></>;
}

function Issues({ report }) {
  return <>
    {report?.issues?.length > 0 && <ul className="findings">{report.issues.map((issue, index) =>
      <li key={index}>{issue.message}</li>)}</ul>}
    {report?.limitations?.filter((item) => !report.issues?.some((issue) => issue.message === item))
      .map((item) => <p key={item}>{item}</p>)}
  </>;
}

function SourceDetails({ segment }) {
  return <>
    {segment.req_ids?.length > 0 && <p>Requirements · {segment.req_ids.join(", ")}</p>}
    {segment.source_citations?.length > 0 && <p>{segment.source_citations.map((source) =>
      `${source.section}, p. ${source.page}${source.page_end && source.page_end !== source.page ? `–${source.page_end}` : ""}`).join(" · ")}</p>}
  </>;
}

function Segment({ segment, title, base, voices, version, busy, canEncodeMp3, includeMp3, regenerate, feedback, scriptLocked }) {
  const [script, setScript] = useState(segment.script_raw);
  const [voice, setVoice] = useState(segment.voice_id);
  const [speed, setSpeed] = useState("");
  const [mp3, setMp3] = useState(includeMp3);
  return <details className="result-details">
    <summary>Slide {segment.slide_number} · {title || segment.segment_id} · {(segment.duration_ms / 1000).toFixed(2)} s <ChevronDown size={16} /></summary>
    <AudioTrack key={version} base={base} asset={segment.segment_id} wav={segment.audio_wav_path} mp3={segment.audio_mp3_path} version={version} />
    <label className="field">Segment script<textarea rows="3" value={script} readOnly={scriptLocked} onChange={(event) => setScript(event.target.value)} /></label>
    {scriptLocked && <p className="voice-help">Review wording changes in the presenter preview before generating audio.</p>}
    <details className="result-details">
      <summary>Spoken text preview</summary>
      <p className="voice-script">{segment.script_spoken}</p>
    </details>
    <SourceDetails segment={segment} />
    <div className="field-row">
      <label className="field">Segment voice<select value={voice} onChange={(event) => setVoice(event.target.value)}>
        {!voices.some((item) => item.voice_id === segment.voice_id) && <option>{segment.voice_id}</option>}
        {voices.map((item) => <option key={item.voice_id} value={item.voice_id}>{item.display_name}</option>)}
      </select></label>
      <label className="field">Segment speed<input type="number" min="0.5" max="2" step="0.05"
        value={speed} placeholder="Previous speed" onChange={(event) => setSpeed(event.target.value)} /></label>
    </div>
    {canEncodeMp3 && <label className="toggle"><input type="checkbox" checked={mp3}
      onChange={(event) => setMp3(event.target.checked)} /> Include MP3</label>}
    <button className="button secondary" type="button" disabled={busy || !script.trim() || (speed !== "" && (+speed < 0.5 || +speed > 2))}
      aria-busy={feedback?.kind === "working"} aria-describedby={`voice-feedback-${segment.segment_id}`}
      onClick={() => regenerate(segment.segment_id, {
        new_script: script, voice_id: voice, speed: speed === "" ? null : Number(speed), include_mp3: canEncodeMp3 && mp3,
      })}>{feedback?.kind === "working" ? "Regenerating audio…" : title ? "Regenerate slide audio" : "Regenerate segment"}</button>
    {!script.trim() && <p className="voice-help">Enter a segment script to regenerate audio.</p>}
    {speed !== "" && (+speed < 0.5 || +speed > 2) && <p className="voice-help">Set segment speed between 0.5 and 2.</p>}
    <ActionFeedback id={`voice-feedback-${segment.segment_id}`} feedback={feedback} />
  </details>;
}

function VoiceResult({ result, voices, canEncodeMp3, busy, regenerate, version, statusFor, downloadText, announce,
  resultRef, downloadNarratedDeck, exportingDeck }) {
  const manifest = result.narration_manifest;
  const report = manifest.validation_report;
  const powerpoint = manifest.input_mode === "powerpoint";
  const titles = powerpoint ? new Map(result.slide_blueprint.slides.map((slide) => [slide.slide_number, slide.slide_title])) : null;
  const omittedSlides = report?.issues.filter((issue) => issue.code === "SLIDE_AUDIO_OMITTED").length ?? 0;
  const reviewedScriptSlides = new Set(manifest.presenter_plans?.filter((plan) => plan.verification_status === "independently_reviewed"
    || plan.manual_review_findings?.length)
    .map((plan) => plan.slide_id));
  const voiceNames = [...new Set(manifest.segments.map((segment) => segment.voice_id))].join(", ");
  const base = `${api}/jobs/${encodeURIComponent(result.job_id)}`;
  return <section ref={resultRef} tabIndex={-1} className="card result-card" aria-label="Voice result">
    <div className="result-heading">
      <header className="section-title"><h2>Generated narration</h2>
        <p>{powerpoint ? result.slide_blueprint.slides.length : manifest.segments.length} {powerpoint ? "slides" : "segments"} · {(manifest.total_duration_ms / 1000).toFixed(2)} s · {voiceNames}</p></header>
      {report && <span className={`badge ${report.validation_status === "PASS" ? "positive" : "warning"}`}>
        {report.validation_status.replaceAll("_", " ")}</span>}
    </div>
    {(manifest.content_notice || manifest.watermark_banner) &&
      <p className="notice warning">{manifest.content_notice || manifest.watermark_banner}</p>}
    {omittedSlides > 0 && <p className="notice warning" role="status">Partial narration. {omittedSlides} {omittedSlides === 1 ? "unfinished slide stays" : "unfinished slides stay"} silent.</p>}
    <AudioTrack key={version} base={base} asset="combined" wav={manifest.combined_wav_path} mp3={manifest.combined_mp3_path} version={version} />
    <div className="download-actions">
      {powerpoint && downloadNarratedDeck && <button type="button" className="button primary" disabled={busy}
        onClick={() => downloadNarratedDeck()}><ArrowDownToLine size={16} />
        {exportingDeck ? "Preparing narrated PowerPoint…" : "Download narrated PowerPoint"}</button>}
      {powerpoint && downloadNarratedDeck && <button type="button" className="button secondary" disabled={busy}
        onClick={() => downloadNarratedDeck(true)}><ArrowDownToLine size={16} /> Download PowerPoint with Back controls</button>}
      <a className="button primary" href={`${base}/bundle`} download onClick={() => announce("result", "Voice bundle download requested.")}><ArrowDownToLine size={16} /> Download voice bundle</a>
      <button type="button" className="button secondary" onClick={() => downloadText("result", result.slide_blueprint, "SLIDE_BLUEPRINT.json")}>Slide blueprint</button>
      <button type="button" className="button secondary" onClick={() => downloadText("result", manifest, "NARRATION_MANIFEST.json")}>Narration manifest</button>
      <button type="button" className="button secondary" onClick={() => downloadText("result", result.audio_timing_manifest, "AUDIO_TIMING_MANIFEST.json")}>Timing manifest</button>
    </div>
    {powerpoint && downloadNarratedDeck && <p className="voice-help">In PowerPoint Slide Show, use the on-slide Back button in the Back controls export to return with narration. Keep Use Timings enabled.</p>}
    <ActionFeedback feedback={statusFor("result")} />
    <Issues report={report} />
    <details className="result-details"><summary>Segments and timing <ChevronDown size={16} /></summary>
      {manifest.segments.map((segment) => <Segment key={segment.segment_id} {...{
        segment, title: titles?.get(segment.slide_number), base, voices, version, busy, canEncodeMp3, regenerate,
        feedback: statusFor(`segment:${segment.segment_id}`),
        scriptLocked: reviewedScriptSlides.has(segment.slide_id),
        includeMp3: Boolean(manifest.combined_mp3_path),
      }} />)}
    </details>
    <details className="result-details"><summary>Pronunciation and provider license <ChevronDown size={16} /></summary>
      <p>{manifest.license_spdx}</p>
      {manifest.pronunciation_lexicon_applied.map((entry, index) =>
        <p key={index}>{entry.token} → {entry.spoken_form}</p>)}
    </details>
  </section>;
}

function narrationExport(filename, rows, watermark, partial) {
  const seconds = rows.reduce((sum, row) => sum + (row.status === "ready" ? row.slide.plan.estimated_duration_seconds : 0), 0);
  const header = [
    watermark, ...(partial ? ["PARTIAL EXPORT — COMPLETED SCRIPTS ONLY"] : []),
    filename, `Total slides: ${rows.length}`, `Total estimated duration: ${seconds} seconds`,
  ].join("\n");
  const body = rows.map(({ slide, status }) => [
    `SLIDE ${slide.slide_number}`, slide.title || "Untitled",
    status === "ready" ? `\n${slide.script}\n\nEstimated duration: ${slide.plan.estimated_duration_seconds} seconds` :
      status === "skipped" ? "\nSkipped — No narration required.\n\nEstimated duration: 0 seconds" : "\nScript unavailable in this export.",
  ].join("\n"));
  return [header, ...body].join("\n\n--------------------------------------------------\n\n") + "\n";
}

async function readNarrationEvents(response, accept) {
  if (!response.body) throw new Error("The narration service did not return a progress stream.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let done = false;
  try {
    while (!done) {
      const chunk = await reader.read();
      done = chunk.done;
      buffer += decoder.decode(chunk.value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      if (done && buffer.trim()) lines.push(buffer);
      for (const line of lines) if (line.trim()) accept(JSON.parse(line));
    }
  } finally {
    if (!done) void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

function PowerPointSlideResult({ slide, status, description, draft, canWrite, describe, edit, restore, validate,
  regenerate, useSourceReadback, writingFeedback, validationFeedback }) {
  const number = slide.slide_number;
  const verified = status === "ready";
  const diagnostics = slide.diagnostics;
  const finding = slide.configuration_error ? "AI narration stopped because of a provider configuration error."
    : slide.needs_description ? "Add a description for the visual, then regenerate this slide."
    : diagnostics?.issue_summary ?? narrationFindings[diagnostics?.reason_code] ?? (diagnostics
      ? "This script needs more work to pass source or delivery checks." : "");
  return <details className="result-details voice-deck-slide">
    <summary><span>Slide {number} · {slide.title || "Untitled"}</span>
      <span className={verified ? "badge positive" : "badge"}>{deckStatuses[status]}</span>
      <ChevronDown size={16} aria-hidden="true" /></summary>
    {status === "skipped" && <p>No narration required · 0s</p>}
    {verified && <p className="voice-help">About {slide.plan.estimated_duration_seconds}s · {
      slide.plan.source_basis === "linked_approved_sop" ? "Linked to approved SOP" : "PowerPoint-grounded"}</p>}
    {verified && slide.plan.source_readback_approved && <p className="voice-help">
      Source readback selected. Review this script before confirming audio.
      {slide.needs_description && " Undescribed visuals are left out of the narration."}
    </p>}
    {draft === undefined && slide.script && <p className="voice-script">{verified ? slide.script :
      <><strong>{slide.draft_review_receipt ? "Draft — review before generating audio" : "Draft — verification required"}</strong>
        {slide.plan?.estimated_duration_seconds > 0 && ` · About ${slide.plan.estimated_duration_seconds}s`}
        <br />{slide.script}</>}</p>}
    {verified && slide.plan.script_spoken && slide.plan.script_spoken !== slide.script && <details className="result-details">
      <summary>Spoken text preview</summary>
      <p className="voice-script">{slide.plan.script_spoken}</p>
    </details>}
    {draft !== undefined && <label className="field">Slide {number} script
      <textarea rows="6" value={draft} onChange={(event) => edit(event.target.value)} /></label>}
    {status !== "ready" && status !== "skipped" && finding && <p className="voice-help">{finding}</p>}
    {slide.evidence.some((item) => item.kind === "visual" && !item.text) && <label className="field voice-visual-description">
      Slide {number} visual description<textarea rows="3" value={description} onChange={(event) => describe(event.target.value)} />
    </label>}
    {status !== "skipped" && <div className="form-actions voice-actions">
      {draft === undefined && slide.script && <button type="button" className="button secondary" onClick={() => edit(slide.script)}>
        Edit slide {number} script</button>}
      {draft !== undefined && <>
        <button type="button" className="button secondary" disabled={!canWrite || !draft.trim()} onClick={validate}>
          Validate slide {number} edits</button>
        <button type="button" className="button secondary" onClick={restore}>Restore saved script</button>
      </>}
      <button type="button" className="button secondary" disabled={!canWrite} onClick={regenerate}>
        Regenerate slide {number}</button>
      {draft === undefined && ["needs_attention", "failed"].includes(status) && !slide.extraction_failed
        && slide.diagnostics?.reason_code !== "NO_QUESTION_RULE_VIOLATION" &&
        <button type="button" className="button secondary" onClick={useSourceReadback}>
          Use source readback for slide {number}</button>}
    </div>}
    <ActionFeedback feedback={writingFeedback} />
    <ActionFeedback feedback={validationFeedback} />
    {(diagnostics || slide.evidence.length > 0 || slide.audit_references.length > 0) && <details className="result-details">
      <summary>Diagnostics</summary>
      {diagnostics && <div aria-label="Slide generation diagnostics">
        <p>Script source · {statusText(diagnostics.script_origin)}</p>
        {diagnostics.llm_model && <p>Model · {diagnostics.llm_provider} / {diagnostics.llm_model}</p>}
        <p>Draft attempts · {diagnostics.generation_attempts} · Source reviews · {diagnostics.review_attempts}
          {" · "}Delivery reviews · {diagnostics.quality_review_attempts}</p>
        {slide.plan?.writing_plan && <p>Teaching points · {slide.plan.metrics?.teaching_point_count ?? 0}
          {" · "}Planning calls · {diagnostics.planning_calls ?? 0}</p>}
        <p>Accuracy · {statusText(diagnostics.accuracy_status)} · Delivery · {statusText(diagnostics.presenter_quality_status)}</p>
        {diagnostics.candidate_count > 1 && <p>Reviewed candidates · {diagnostics.candidate_count}
          {" · "}Local repairs · {diagnostics.local_repair_attempts}</p>}
        <Issues report={{ issues: diagnostics.rejections }} />
        {slide.latestAttempt && <p>Latest retry · {statusText(slide.latestAttempt.reason_code)}</p>}
      </div>}
      <Issues report={{ issues: slide.issues }} />
      {slide.evidence.map((item) => <p key={item.evidence_id}>{evidenceNames[item.kind]} · {item.text || "Description needed"}</p>)}
      {slide.audit_references.map((reference, index) => <p key={index}>{reference}</p>)}
      {slide.ai_draft && <details className="result-details"><summary>Latest rejected AI wording</summary><p>{slide.ai_draft}</p></details>}
    </details>}
  </details>;
}

export default function VoiceGenerator({ show, handoff }) {
  const [mode, setMode] = useState("powerpoint");
  const [sources, setSources] = useState({});
  const [options, setOptions] = useState({});
  const [preview, setPreview] = useState(null);
  const [edits, setEdits] = useState({});
  const [review, setReview] = useState(null);
  const [powerPointFile, setPowerPointFile] = useState(null);
  const [approvedSop, setApprovedSop] = useState(null);
  const [powerPointOutline, setPowerPointOutline] = useState(null);
  const [powerPointSlides, setPowerPointSlides] = useState({});
  const [descriptions, setDescriptions] = useState({});
  const [previewedDescriptions, setPreviewedDescriptions] = useState({});
  const [deckConfirmed, setDeckConfirmed] = useState(false);
  const [deckStarted, setDeckStarted] = useState(false);
  const [deckProgress, setDeckProgress] = useState(null);
  const [processingSlide, setProcessingSlide] = useState(null);
  const [slideFilter, setSlideFilter] = useState("all");
  const [viewAllRequest, setViewAllRequest] = useState(0);
  const [result, setResult] = useState(null);
  const [version, setVersion] = useState(0);
  const [operation, setOperation] = useState(null);
  const [feedback, setFeedback] = useState({});
  const activeOperation = useRef(null);
  const powerPointInput = useRef(null);
  const scriptList = useRef(null);
  const voiceResult = useRef(null);
  const busy = Boolean(operation);
  const deckGenerating = operation?.scope === "deck";
  useEffect(() => () => activeOperation.current?.abort(), []);
  useEffect(() => {
    const list = scriptList.current;
    if (!viewAllRequest || !list) return;
    for (const card of list.querySelectorAll(":scope > .voice-deck-slide")) card.open = true;
    list.focus();
  }, [viewAllRequest]);

  const { data: health, error: healthError } = useVoiceResource(`${api}/health`, show);
  const source = sources[mode] ?? "";
  const parsed = useMemo(() => parseSource(source, mode), [source, mode]);
  const provider = options.provider_id || parsed?.provider_id || health?.default_provider || "kokoro_onnx";
  const { data: voiceOptions, error: voiceError } = useVoiceResource(`${api}/voices?provider_id=${provider}`, show);
  const voices = voiceOptions ?? [];
  const voice = options.voice_id ?? parsed?.voice_id ?? "";
  const providerDefault = provider === health?.default_provider ? health.default_voice
    : { kokoro_onnx: "af_heart", piper_tts: "en_US-joe-medium" }[provider];
  const selectedVoice = voice || (voices.some((item) => item.voice_id === providerDefault)
    ? providerDefault : voices[0]?.voice_id);
  const speed = options.speed ?? parsed?.speed ?? health?.default_speed ?? 1;
  const mp3 = options.include_mp3 ?? parsed?.include_mp3 ?? true;
  const granularity = options.granularity ?? parsed?.granularity ?? "slide";
  const narrationMode = options.narration_mode ?? parsed?.narration_mode ?? (mode === "powerpoint" ? "llm" : "deterministic");
  const allowLlm = options.allow_external_llm ?? false;
  const slideId = options.slide_id ?? parsed?.slide_id ?? "";
  const slides = Array.isArray(parsed?.blueprint?.slides) ? parsed.blueprint.slides : [];
  const canSubmit = mode === "text" ? Boolean(source.trim()) : Boolean(parsed);
  const isPowerPoint = mode === "powerpoint";
  const isBlueprint = mode === "blueprint";
  const usesNarrationSettings = isPowerPoint || isBlueprint;
  const presenterStyle = options.presenter_style ?? "presenter";
  const durationTarget = Number(options.duration_target) || null;
  const deckSlides = powerPointOutline?.slides ?? [];
  function slideStatus(slide, number = slide?.slide_number) {
    if (number === processingSlide) return "processing";
    if (!slide) return "pending";
    if (edits[number] !== undefined || (descriptions[number] ?? "").trim() !== (previewedDescriptions[number] ?? "").trim()
        || slide.plan?.style !== presenterStyle || slide.plan?.target_duration_seconds !== durationTarget) return "needs_attention";
    if (slide.narration_status !== "ready") return slide.narration_status;
    const readback = slide.plan.source_readback_approved && Boolean(slide.instructor_review);
    if (!slide.script || (slide.needs_description && !readback) || slide.issues.some((issue) => issue.severity === "error")
        || slide.diagnostics.review_eligibility !== "eligible") return "needs_attention";
    if (readback) return "ready";
    const verified = narrationMode === "llm"
      ? slide.ai_status === "written" && Boolean(slide.instructor_review) && slide.plan.presenter_quality_status === "PASS"
        && ["SOURCE_VERIFIED", "PPTX_GROUNDED_REVIEW_REQUIRED"].includes(slide.plan.accuracy_status)
      : slide.ai_status === "not_requested";
    return verified ? "ready" : "needs_attention";
  }

  const deckRows = deckSlides.map((outline) => {
    const slide = powerPointSlides[outline.slide_number];
    return { slide: slide ?? outline, status: slideStatus(slide, outline.slide_number) };
  });
  const scriptsReady = deckRows.filter((row) => row.status === "ready").length;
  const skippedSlides = deckRows.filter((row) => row.status === "skipped").length;
  const blankSlides = deckRows.filter((row) => row.status === "skipped"
    && row.slide.issues.some((issue) => issue.code === "BLANK_SLIDE")).length;
  const attentionSlides = deckRows.filter((row) => ["needs_attention", "failed"].includes(row.status)).length;
  const pendingSlides = deckRows.filter((row) => row.status === "pending").length;
  const unfinishedSlides = deckRows.filter(({ slide, status }) =>
    ["pending", "failed", "needs_attention"].includes(status) && edits[slide.slide_number] === undefined);
  const deckResolved = deckRows.length > 0 && scriptsReady + skippedSlides === deckRows.length;
  const draftAudioRows = deckRows.filter(({ slide, status }) => ["needs_attention", "failed"].includes(status)
    && slide.script && slide.draft_review_receipt && edits[slide.slide_number] === undefined
    && (descriptions[slide.slide_number] ?? "").trim() === (previewedDescriptions[slide.slide_number] ?? "").trim());
  const draftAudioNumbers = new Set(draftAudioRows.map(({ slide }) => slide.slide_number));
  const slidesWithAudio = scriptsReady + draftAudioRows.length;
  const slidesWithoutReviewedAudio = deckRows.length - slidesWithAudio - skippedSlides;

  function statusFor(scope) {
    return operation?.scope === scope ? { kind: "working", message: operation.message } : feedback[scope];
  }

  function announce(scope, message, kind = "success") {
    setFeedback((previous) => ({ ...previous, [scope]: message ? { kind, message } : null }));
  }

  function downloadText(scope, content, filename) {
    try {
      textDownload(content, filename);
      announce(scope, `Download started for ${filename}.`);
    } catch (error) {
      announce(scope, `Could not start the download for ${filename}. ${error.message}`, "error");
    }
  }

  function clearPreview() {
    setPreview(null);
    setEdits({});
    setReview(null);
  }
  useEffect(() => {
    if (!handoff) return;
    setMode("blueprint");
    setSources((previous) => ({ ...previous, blueprint: JSON.stringify({ blueprint: handoff }, null, 2) }));
    setOptions({});
    setFeedback({ json: { kind: "success", message: "Slide blueprint loaded from the training result." } });
    clearPreview();
  }, [handoff]);
  function updateSource(value) {
    setSources((previous) => ({ ...previous, [mode]: value }));
    setOptions({});
    clearPreview();
    announce("preview", "");
    announce("blueprint-edits", "");
    announce("audio", "");
  }
  function clearDeckResults() {
    setPowerPointSlides({});
    setDeckConfirmed(false);
    setDeckStarted(false);
    setDeckProgress(null);
    setProcessingSlide(null);
    setPreviewedDescriptions({});
    setEdits({});
    setSlideFilter("all");
    setResult(null);
  }

  function stopOperation() {
    activeOperation.current?.abort();
    activeOperation.current = null;
    setProcessingSlide(null);
    setOperation(null);
  }

  function selectPowerPoint(file, sop = approvedSop, resetConsent = true) {
    stopOperation();
    setPowerPointFile(file);
    setPowerPointOutline(null);
    setDescriptions({});
    setResult(null);
    setFeedback({});
    clearDeckResults();
    if (!file) return;
    if (resetConsent) setOptions((previous) => ({ ...previous, allow_external_llm: false }));
    run("outline", "Reading the PowerPoint and loading its slide list…", async (_, signal) => {
      const outline = await postPowerPoint(file, "outline", {}, sop, signal);
      if (signal.aborted) return;
      if (!outline.slides?.length) throw new Error("The PowerPoint contains no slides. Choose a deck with slides.");
      setPowerPointOutline(outline);
      return `${outline.slides.length} ${outline.slides.length === 1 ? "slide loaded" : "slides loaded"}.`;
    });
  }

  function changeOption(name, value) {
    setOptions((previous) => ({
      ...previous, [name]: value,
      ...(name === "provider_id" ? { voice_id: "" } : {}),
      ...(name === "narration_mode" ? { allow_external_llm: false } : {}),
    }));
    announce("audio", "");
    if (isPowerPoint && ["narration_mode", "presenter_style", "duration_target"].includes(name)) {
      clearDeckResults();
      announce("deck", "");
    } else if (!isPowerPoint && ["granularity", "narration_mode", "allow_external_llm", "slide_id",
      "presenter_style", "duration_target"].includes(name)) {
      clearPreview();
      announce("preview", "");
      announce("blueprint-edits", "");
    }
  }

  async function run(scope, message, action) {
    if (activeOperation.current) return;
    const controller = new AbortController();
    activeOperation.current = controller;
    announce(scope, "");
    const report = (nextMessage) => {
      if (!controller.signal.aborted) setOperation({ scope, message: nextMessage });
    };
    report(message);
    try {
      const outcome = await action(report, controller.signal);
      if (controller.signal.aborted) return;
      if (typeof outcome === "string") announce(scope, outcome);
      else if (outcome) announce(scope, outcome.message, outcome.kind);
    } catch (failure) {
      if (!controller.signal.aborted) announce(scope, failure.message, "error");
    } finally {
      if (activeOperation.current === controller) {
        activeOperation.current = null;
        setOperation(null);
      }
    }
  }

  function loadJson(name, read) {
    run("json", `Loading ${name}…`, async () => {
      const value = await read();
      if (!parseSource(value, mode)) throw new Error("Choose a file with a valid JSON object.");
      updateSource(value);
      return `${name} loaded.`;
    });
  }
  function payload({ useReviews = false, reviewConfirmed = false } = {}) {
    const data = {
      ...(mode === "text" ? { text: source.trim() } : parsed),
      provider_id: provider, voice_id: selectedVoice || null, speed: Number(speed), include_mp3: Boolean(health?.ffmpeg_available && mp3),
    };
    if (mode === "blueprint") Object.assign(data, {
      granularity, narration_mode: narrationMode, allow_external_llm: allowLlm, slide_id: slideId || null,
      presenter_style: options.presenter_style ?? parsed?.presenter_style ?? "presenter",
      target_duration_seconds: Number(options.duration_target ?? parsed?.target_duration_seconds) || null,
      edited_scripts: { ...parsed?.edited_scripts, ...edits },
      instructor_reviews: useReviews ? Object.fromEntries((preview?.segments ?? [])
        .filter((segment) => segment.instructor_review).map((segment) => [segment.segment_id, segment.instructor_review])) : {},
      review_confirmed: reviewConfirmed,
    });
    return data;
  }
  const narrationBlock = usesNarrationSettings && narrationMode === "llm" && (
    healthError ? "The voice service is unavailable." : !health ? "Waiting for the voice service." :
    !health.llm_configured ? "Configure an AI model or choose local narration." :
    !allowLlm ? "Check the box to allow sending slide content to the AI model." : ""
  );
  const narrationAllowed = !narrationBlock;
  function powerPointRequest(file, previewOptions, sop = approvedSop, signal) {
    const data = new FormData();
    data.append("file", file);
    data.append("options", JSON.stringify(previewOptions));
    if (sop) data.append("approved_sop", sop);
    return { method: "POST", body: data, signal };
  }

  function postPowerPoint(file, path, previewOptions, sop, signal) {
    return fetchJson(`${api}/presentations/${path}`, powerPointRequest(file, previewOptions, sop, signal));
  }

  function narrationOptions() {
    return {
      narration_mode: narrationMode, allow_external_llm: allowLlm,
      source_sha256: powerPointOutline.source_sha256, visual_descriptions: descriptions,
      style: presenterStyle, target_duration_seconds: durationTarget,
    };
  }

  function saveSlide(slide) {
    const number = slide.slide_number;
    setPowerPointSlides((previous) => ({ ...previous, [number]: slide }));
    setPreviewedDescriptions((previous) => ({ ...previous, [number]: descriptions[number] }));
    setDeckConfirmed(false);
    setResult(null);
  }

  function generateDeck(retry = false) {
    if (!powerPointOutline || !narrationAllowed || activeOperation.current) return;
    const selected = retry ? unfinishedSlides : deckRows;
    if (!selected.length) return;
    const numbers = selected.map(({ slide }) => slide.slide_number);
    const selectedNumbers = new Set(numbers);
    setDeckStarted(true);
    setDeckProgress({ target: numbers.length, arrived: 0, unresolved: 0 });
    run("deck", "Preparing the presentation…", async (_, signal) => {
      let started = false;
      let completed = false;
      let deckError = "";
      const received = new Set();
      try {
        const response = await request(`${api}/presentations/preview-stream`, powerPointRequest(powerPointFile, {
          ...narrationOptions(), ...(retry ? { slide_numbers: numbers } : {}),
        }, approvedSop, signal));
        await readNarrationEvents(response, (event) => {
          if (signal.aborted) return;
          if (event.type === "start") {
            if (started || event.source_sha256 !== powerPointOutline.source_sha256 || event.total !== deckSlides.length) {
              throw new Error("The narration stream belongs to a different PowerPoint. Reload the file and try again.");
            }
            started = true;
          } else if (started && event.type === "writing" && selectedNumbers.has(event.slide_number) && !received.has(event.slide_number)) {
            setProcessingSlide(event.slide_number);
          } else if (started && event.type === "slide" && selectedNumbers.has(event.slide?.slide_number) && !received.has(event.slide.slide_number)) {
            received.add(event.slide.slide_number);
            saveSlide(event.slide);
            setDeckProgress((counts) => ({
              ...counts, arrived: counts.arrived + 1,
              unresolved: counts.unresolved + (["ready", "skipped"].includes(event.slide.narration_status) ? 0 : 1),
            }));
            setProcessingSlide(null);
          } else if (started && event.type === "error") {
            deckError = event.message;
          } else if (started && event.type === "complete") {
            completed = true;
          }
        });
      } catch (error) {
        if (signal.aborted) return;
        if (started && !deckError) throw new Error("Narration was interrupted. Completed scripts were kept. Retry unfinished slides.");
        if (!deckError) throw error;
      } finally {
        if (!signal.aborted) setProcessingSlide(null);
      }
      if (signal.aborted) return;
      if (deckError) return { kind: "error", message: deckError };
      if (!completed || received.size !== numbers.length) {
        throw new Error("Narration was interrupted. Completed scripts were kept. Retry unfinished slides.");
      }
      return "Narration processing finished.";
    });
  }

  function previewSlide(number, editedScript = null, useSourceReadback = false) {
    if ((!narrationAllowed && !useSourceReadback) || activeOperation.current) return;
    const writing = editedScript === null;
    const scope = `${writing ? "write" : "edit"}:${number}`;
    announce(`${writing ? "edit" : "write"}:${number}`, "");
    setDeckStarted(true);
    run(scope, writing ? `Writing and checking slide ${number}…` : `Validating slide ${number} edits…`, async (_, signal) => {
      const response = await postPowerPoint(powerPointFile, "slide", {
        ...narrationOptions(), slide_number: number, edited_script: editedScript,
        ...(useSourceReadback ? { narration_mode: "deterministic", allow_external_llm: false, use_source_readback: true } : {}),
        include_rejected_draft: Boolean(options.include_rejected_draft),
      }, approvedSop, signal);
      if (signal.aborted) return;
      const [slide] = response.slides;
      if (response.source_sha256 !== powerPointOutline.source_sha256 || slide?.slide_number !== number) {
        throw new Error("The returned script belongs to a different PowerPoint or slide. Reload the deck.");
      }
      const previous = powerPointSlides[number];
      if (slide.narration_status !== "ready" && slideStatus(previous) === "ready") {
        setPowerPointSlides((old) => ({ ...old, [number]: {
          ...previous, ai_draft: slide.ai_draft, latestAttempt: slide.diagnostics,
        } }));
        return { kind: "warning", message: `Kept the verified script for slide ${number}.` };
      }
      saveSlide(slide);
      setEdits(({ [number]: discarded, ...remaining }) => remaining);
      if (slide.narration_status === "ready") return writing ? `Slide ${number} is ready.` : `Slide ${number} edits passed validation.`;
      if (slide.narration_status === "skipped") return "No narration required.";
      return { kind: "warning", message: slide.configuration_error || "This slide needs attention." };
    });
  }

  function downloadDeck() {
    const stem = powerPointFile.name.replace(/\.pptx$/i, "").replace(/[<>:"/\\|?*\x00-\x1f]/g, "_")
      .replace(/^[ .]+|[ .]+$/g, "").slice(0, 120) || "PRESENTATION";
    const partial = scriptsReady + skippedSlides !== deckRows.length;
    downloadText("download-all", narrationExport(powerPointFile.name, deckRows, powerPointOutline.watermark_banner, partial),
      `${stem}${partial ? "_COMPLETED" : ""}_NARRATION_SCRIPT.txt`);
  }

  function generate(event) {
    event.preventDefault();
    if (audioBlock) return;
    run("audio", "Submitting audio generation…", async (report, signal) => {
      const includedSlides = deckRows.filter(({ slide, status }) => status === "ready" || status === "skipped"
        || draftAudioNumbers.has(slide.slide_number));
      const includeWholeDeck = includedSlides.length === deckRows.length;
      let job = isPowerPoint ? await postPowerPoint(powerPointFile, "synthesize?async_job=true", {
        provider_id: provider, voice_id: selectedVoice || null, speed: Number(speed),
        include_mp3: Boolean(health?.ffmpeg_available && mp3),
        source_sha256: powerPointOutline.source_sha256, review_confirmed: deckConfirmed,
        require_complete_narration: includeWholeDeck, allow_partial_narration: !includeWholeDeck,
        narration_mode: narrationMode,
        style: presenterStyle, target_duration_seconds: durationTarget,
        segment_granularity: options.presenter_segments ?? "slide",
        scripts: Object.fromEntries(includedSlides.map(({ slide }) => [slide.slide_number, slide.script])),
        instructor_reviews: Object.fromEntries(includedSlides.map(({ slide }) => slide)
          .filter((slide) => slide.instructor_review && !draftAudioNumbers.has(slide.slide_number))
          .map((slide) => [slide.slide_number, slide.instructor_review])),
        draft_review_receipts: Object.fromEntries(draftAudioRows.map(({ slide }) => [slide.slide_number, slide.draft_review_receipt])),
        visual_descriptions: descriptions,
      }, approvedSop, signal) : await fetchJson(`${api}/synthesize/${mode}?async_job=true`, jsonBody(payload({
        useReviews: isBlueprint && granularity === "slide", reviewConfirmed: review?.approved === true,
      })));
      while (job.status === "queued" || job.status === "running") {
        report(job.status === "queued" ? "Voice job queued. Waiting for a speech worker…" : "Generating audio…");
        await new Promise((done) => setTimeout(done, 700));
        if (signal.aborted) return;
        job = await fetchJson(`${api}/jobs/${encodeURIComponent(job.job_id)}`, { signal });
      }
      if (signal.aborted) return;
      if (job.status !== "completed" || !job.result) throw new Error(job.error || "Voice generation failed.");
      setResult(job.result);
      setVersion(0);
      announce("result", "");
      return "Audio is ready to play and download.";
    });
  }
  function downloadNarratedDeck(backControls = false) {
    run("result", "Preparing the narrated PowerPoint…", async (_, signal) => {
      const body = new FormData();
      body.append("file", powerPointFile);
      const url = `${api}/jobs/${encodeURIComponent(result.job_id)}/narrated-powerpoint`;
      const query = new URLSearchParams({ prepare: "true", back_controls: String(backControls) });
      const response = await request(`${url}?${query}`, { method: "POST", body, signal });
      if (!response.headers.get("content-type")?.includes("application/json")) {
        await response.body?.cancel();
        throw new Error("Restart the Workbench backend to use the updated PowerPoint download.");
      }
      const { download_id: downloadId, filename } = await response.json();
      if (signal.aborted) return;
      const link = document.createElement("a");
      link.href = `${url}/${encodeURIComponent(downloadId)}`;
      link.download = filename;
      link.click();
      return "Narrated PowerPoint download started.";
    });
  }
  const previewScripts = preview && Object.fromEntries(preview.segments.map((segment) => [segment.segment_id, segment.script_raw]));
  const voiceReady = Boolean(voices.length);
  let audioBlock = isPowerPoint ? "" : narrationBlock;
  if (!audioBlock) {
    if (isPowerPoint && !powerPointOutline) audioBlock = "Load a PowerPoint first.";
    else if (isPowerPoint && !slidesWithAudio) audioBlock = "Generate at least one script available for review before generating audio.";
    else if (isPowerPoint && !deckConfirmed) audioBlock = "Confirm review of the displayed scripts to generate audio.";
    else if (!isPowerPoint && !canSubmit) audioBlock = mode === "text" ? "Enter text to generate audio." : "Load or enter valid request JSON first.";
    else if (review?.valid === false) audioBlock = "Correct the validation findings before generating audio.";
    else if (isBlueprint && granularity === "slide" && review?.approved !== true) {
      audioBlock = "Preview and review the blueprint slide scripts to generate audio.";
    } else if (!voiceReady) {
      audioBlock = healthError || voiceError ? "Voice settings could not be loaded." :
        voiceOptions ? "Choose a speech provider with an available voice." : "Waiting for the voice service.";
    }
  }

  return <section hidden={!show}>
    <header className="page-heading"><h1>Voice generation</h1>
      <p>Turn a PowerPoint or training script into narration, audio tracks, and slide timings.</p></header>
    <form className="workspace-grid" onSubmit={generate}>
      <fieldset className="work-form" disabled={!isPowerPoint && busy}>
        <section className="card">
          <header className="section-title"><h2>Narration source</h2></header>
          <div className="segmented" role="group" aria-label="Voice input mode">{modes.map(([value, label]) =>
            <button key={value} type="button" disabled={busy} aria-pressed={mode === value} onClick={() => {
              if (mode !== value) {
                setMode(value); setOptions({}); clearPreview(); clearDeckResults(); setFeedback({});
              }
            }}>{label}</button>)}</div>
          {isPowerPoint && <>
            <input ref={powerPointInput} hidden aria-label="PowerPoint file" type="file"
              accept=".pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation"
              onChange={(event) => {
                const file = event.target.files[0];
                if (file) selectPowerPoint(file);
                event.target.value = "";
              }} />
            <div className="file-selection voice-actions">
              <button type="button" className="button secondary" aria-describedby="voice-outline-feedback" aria-busy={operation?.scope === "outline"}
                onClick={() => powerPointInput.current?.click()}>
                {operation?.scope === "outline" ? "Loading PowerPoint…" : powerPointFile ? "Replace PowerPoint" : "Choose PowerPoint"}
              </button>
              {powerPointFile && <><span>{powerPointFile.name}</span>
                <button type="button" className="text-button" onClick={() => selectPowerPoint(null)}>Remove file</button></>}
            </div>
            {!powerPointFile && <p className="voice-help">Choose a .pptx to load its slide list.</p>}
            <ActionFeedback id="voice-outline-feedback" feedback={statusFor("outline")} />
            {powerPointFile && !powerPointOutline && statusFor("outline")?.kind === "error" &&
              <button type="button" className="button secondary voice-actions" onClick={() => selectPowerPoint(powerPointFile, approvedSop, false)}>Retry loading PowerPoint</button>}
            <label className="field voice-actions">Approved Intermediate JSON (optional)
              <input type="file" accept=".json,application/json" onChange={(event) => {
                const sop = event.target.files[0];
                if (sop) {
                  setApprovedSop(sop);
                  if (powerPointFile) selectPowerPoint(powerPointFile, sop);
                }
                event.target.value = "";
              }} />
            </label>
            {approvedSop && <div className="file-selection"><span>{approvedSop.name}</span>
              <button type="button" className="text-button" onClick={() => {
                setApprovedSop(null);
                if (powerPointFile) selectPowerPoint(powerPointFile, null);
              }}>Remove Intermediate JSON</button>
            </div>}
          </>}
          {!isPowerPoint && mode !== "text" && <div className="voice-source-actions">
            <label className="field">Upload {mode === "narration" ? "Narration" : "Slide Blueprint"} JSON
              <input key={mode} type="file" accept=".json,application/json" onChange={(event) => {
                const file = event.target.files[0];
                if (file) loadJson(file.name, () => file.text());
                event.target.value = "";
              }} /></label>
            <div className="form-actions">
              <button type="button" className="button secondary" onClick={() => loadJson("Sample JSON", async () =>
                JSON.stringify(await fetchJson(`${api}/samples/${mode}`), null, 2))}>Load sample</button>
              {mode === "blueprint" && <button type="button" className="button secondary" onClick={() =>
                loadJson("Visual sample", async () => JSON.stringify(await fetchJson(`${api}/samples/visual-blueprint`), null, 2))
              }>Load visual sample</button>}
            </div>
            <ActionFeedback feedback={statusFor("json")} />
          </div>}
          {!isPowerPoint && <label className="field">{mode === "text" ? "Text to speak" : "Request JSON"}
            <textarea className={mode === "text" ? undefined : "voice-json"} rows={mode === "text" ? 5 : 9}
              spellCheck={mode === "text"} value={source} onChange={(event) => updateSource(event.target.value)} /></label>}
          {mode === "text" && <p className="voice-help">Plain text produces demonstration audio for review.</p>}
          {mode !== "text" && source.trim() && !parsed && <p className="voice-help">Enter a valid JSON object.</p>}
        </section>
        {usesNarrationSettings && <fieldset className="card voice-flow-fieldset" disabled={busy}>
          <header className="section-title"><h2>Narration settings</h2></header>
          <div className="field-row">
            {isBlueprint && <label className="field">Segments<select value={granularity} onChange={(event) => changeOption("granularity", event.target.value)}>
              <option value="element">One per element</option><option value="slide">One per slide</option>
            </select></label>}
            <label className="field">{isPowerPoint ? "Narration style" : "Narration mode"}<select value={narrationMode} onChange={(event) => changeOption("narration_mode", event.target.value)}>
              <option value="deterministic">{isPowerPoint ? "Source readback (offline)" : "Local deterministic"}</option>
              <option value="llm">{isPowerPoint ? "AI presenter narration" : "Configured AI model"}</option>
            </select></label>
          </div>
          {narrationMode === "llm" && <label className="toggle"><input type="checkbox" checked={allowLlm}
            disabled={!health?.llm_configured} onChange={(event) => changeOption("allow_external_llm", event.target.checked)} />
            <span>Allow sending slide content to the configured AI model
              {narrationBlock && <small id="voice-narration-block">{narrationBlock}</small>}</span></label>}
          {slides.length > 0 && <label className="field">Slides to narrate<select value={slideId}
            onChange={(event) => changeOption("slide_id", event.target.value)}>
            <option value="">All slides</option>
            {slides.filter((slide) => slide?.slide_id).map((slide, index) => <option key={index} value={slide.slide_id}>
              {slide.slide_number} · {slide.slide_title}</option>)}
          </select></label>}
          {isPowerPoint ? <>
            <div className="field-row voice-actions">
              <label className="field">Explanation depth<select value={presenterStyle} onChange={(event) => changeOption("presenter_style", event.target.value)}>
                <option value="brief">Brief Explanation</option>
                <option value="presenter">Presenter Narration</option>
                <option value="detailed">Detailed Trainer Explanation</option>
              </select></label>
              <label className="field">Target seconds per slide<input type="number" min="10" max="900"
                placeholder="Automatic" value={options.duration_target ?? ""}
                onChange={(event) => changeOption("duration_target", event.target.value)} /></label>
            </div>
            <label className="field voice-actions">Audio segments<select value={options.presenter_segments ?? "slide"}
              onChange={(event) => changeOption("presenter_segments", event.target.value)}>
              <option value="slide">One track per slide</option><option value="section">Separate presenter sections</option>
            </select></label>
            {narrationMode === "llm" && <details className="result-details"><summary>Diagnostics options</summary>
              <label className="toggle"><input type="checkbox" checked={Boolean(options.include_rejected_draft)}
                onChange={(event) => changeOption("include_rejected_draft", event.target.checked)} />
                Include rejected AI wording for individual retries</label>
            </details>}
            <div className="form-actions voice-actions">
              <button type="button" className="button primary" disabled={!powerPointOutline || !narrationAllowed || deckStarted}
                onClick={() => generateDeck()}>Generate Narration</button>
            </div>
          </> : <><div className="form-actions voice-actions">
            <button type="button" className="button secondary" disabled={!canSubmit || !narrationAllowed} aria-busy={operation?.scope === "preview"}
              onClick={() => run("preview", "Preparing the narration preview…", async () => {
                setReview(null);
                announce("blueprint-edits", "");
                const next = await fetchJson(`${api}/narration/generate`, jsonBody(payload()));
                setPreview(next);
                return next.validation_report.validation_status === "BLOCKED"
                  ? { kind: "warning", message: "Narration preview has validation findings. Review the details below." }
                  : `Narration preview ready for ${next.segments.length} ${next.segments.length === 1 ? "segment" : "segments"}.`;
              })}>{operation?.scope === "preview" ? "Preparing preview…" : "Preview narration"}</button>
            {preview && <button type="button" className="button secondary" disabled={!narrationAllowed}
              aria-busy={operation?.scope === "blueprint-edits"} onClick={() => run("blueprint-edits", "Validating narration edits…", async () => {
              let checked;
              if (granularity === "slide") {
                const next = await fetchJson(`${api}/narration/generate`, jsonBody(payload({ useReviews: true })));
                checked = { valid: next.validation_report.validation_status !== "BLOCKED", issues: next.validation_report.issues };
                if (checked.valid) {
                  setPreview(next);
                  setEdits({});
                }
              } else {
                checked = await fetchJson(`${api}/narration/revalidate`, jsonBody({
                  original_scripts: previewScripts, edited_scripts: edits, is_sop_training: parsed.blueprint?.is_training_sop ?? true,
                }));
              }
              setReview(checked);
              return checked.valid ? "Narration edits passed validation." :
                { kind: "warning", message: "Narration edits need changes. Review the findings below." };
            })}>{operation?.scope === "blueprint-edits" ? "Validating edits…" : "Validate edits"}</button>}
          </div>
          {!canSubmit && <p className="voice-help">Load or enter a valid slide blueprint to preview narration.</p>}
          <ActionFeedback feedback={statusFor("preview")} />
          <ActionFeedback feedback={statusFor("blueprint-edits")} />
          {granularity === "slide" && <div className="field-row voice-actions">
            <label className="field">Presenter style<select value={options.presenter_style ?? parsed?.presenter_style ?? "presenter"}
              onChange={(event) => changeOption("presenter_style", event.target.value)}>
              <option value="brief">Brief presenter</option><option value="presenter">Standard presenter</option>
              <option value="detailed">Detailed trainer</option>
            </select></label>
            <label className="field">Target seconds per slide<input type="number" min="10" max="900" placeholder="Automatic"
              value={options.duration_target ?? parsed?.target_duration_seconds ?? ""} onChange={(event) => changeOption("duration_target", event.target.value)} /></label>
          </div>}
          {preview && <div className="result-details">
            {preview.watermark_banner && <p className="notice warning">{preview.watermark_banner}</p>}
            <Issues report={preview.validation_report} />
            {review?.valid === false && <Issues report={review} />}
            {preview.segments.map((segment) => <details key={segment.segment_id} className="result-details">
              <summary>Slide {segment.slide_number} · {segment.segment_id} <ChevronDown size={16} /></summary>
              <label className="field">Edit narration<textarea rows="3" value={edits[segment.segment_id] ?? segment.script_raw}
                onChange={(event) => {
                  setEdits({ ...edits, [segment.segment_id]: event.target.value }); setReview(null); announce("blueprint-edits", "");
                }} /></label>
              <p>Spoken preview · {segment.script_spoken}</p>
              {segment.presenter_plan && <p>{segment.presenter_plan.metrics.word_count} words · About {segment.presenter_plan.estimated_duration_seconds}s ·
                {" "}{statusText(segment.presenter_plan.accuracy_status)} · Presenter quality {statusText(segment.presenter_plan.presenter_quality_status)}</p>}
              <SourceDetails segment={segment} />
            </details>)}
            {granularity === "slide" && <label className="toggle voice-actions"><input type="checkbox"
              checked={review?.approved === true}
              disabled={!preview.segments.length || preview.segments.some((segment) => !segment.instructor_review)
                || Object.keys(edits).length > 0 || preview.validation_report.validation_status === "BLOCKED"}
              onChange={(event) => setReview((checked) => ({ ...checked, approved: event.target.checked }))} />
              I reviewed the blueprint slide scripts
            </label>}
          </div>}</>}
        </fieldset>}
        {isPowerPoint && deckGenerating && deckProgress && <section className="card" aria-label="Narration progress">
          <header className="section-title"><h2>Generating narration</h2></header>
          <p role="status">{processingSlide ? `Processing slide ${processingSlide} of ${deckRows.length}` : "Preparing the next slide…"}</p>
          <progress className="voice-deck-progress" aria-label="Slides processed" value={deckProgress.arrived} max={deckProgress.target} />
          <dl className="voice-deck-counts">
            <div><dt>Completed</dt><dd>{deckProgress.arrived - deckProgress.unresolved}</dd></div>
            <div><dt>Processing</dt><dd>{processingSlide ? 1 : 0}</dd></div>
            <div><dt>Remaining</dt><dd>{deckProgress.target - deckProgress.arrived - (processingSlide ? 1 : 0)}</dd></div>
            <div><dt>Needs attention</dt><dd>{deckProgress.unresolved}</dd></div>
          </dl>
          <button type="button" className="button secondary" onClick={() => {
            stopOperation();
            announce("deck", "Narration stopped. Completed scripts were kept.", "warning");
          }}>Stop generation</button>
        </section>}
        {isPowerPoint && powerPointOutline && deckStarted && <section className="card" aria-label="Narration results">
          <header className="section-title"><h2>Narration results</h2></header>
          <p className="notice warning">{powerPointOutline.watermark_banner}</p>
          <dl className="voice-deck-counts">
            <div><dt>Total slides</dt><dd>{deckRows.length}</dd></div>
            <div><dt>Scripts ready</dt><dd>{scriptsReady}</dd></div>
            <div><dt>Blank slides skipped</dt><dd>{blankSlides}</dd></div>
            {skippedSlides > blankSlides && <div><dt>Metadata slides skipped</dt><dd>{skippedSlides - blankSlides}</dd></div>}
            <div><dt>Needs attention</dt><dd>{attentionSlides}</dd></div>
            {pendingSlides > 0 && <div><dt>Pending</dt><dd>{pendingSlides}</dd></div>}
          </dl>
          {!deckGenerating && <ActionFeedback feedback={statusFor("deck")} />}
          <div className="form-actions voice-actions">
            <button type="button" className="button secondary" onClick={() => {
              setSlideFilter("all");
              setViewAllRequest((requestNumber) => requestNumber + 1);
            }}>View all scripts</button>
            <button type="button" className="button secondary" disabled={!scriptsReady && !deckResolved} onClick={downloadDeck}>
              <ArrowDownToLine size={16} aria-hidden="true" /> {deckResolved ? "Download scripts" : "Download completed scripts"}
            </button>
            <button type="button" className="button secondary" disabled={busy || !unfinishedSlides.length || !narrationAllowed}
              onClick={() => generateDeck(true)}>Retry Unfinished Slides</button>
          </div>
          <ActionFeedback feedback={statusFor("download-all")} />
          <label className="field voice-actions">Filter slides<select value={slideFilter} onChange={(event) => setSlideFilter(event.target.value)}>
            <option value="all">All slides</option><option value="ready">Ready</option>
            <option value="needs_attention">Needs attention</option><option value="skipped">Skipped</option>
          </select></label>
          <fieldset ref={scriptList} tabIndex={-1} aria-label="Slide scripts" className="voice-flow-fieldset" disabled={busy}>
            {deckRows.filter(({ status }) => slideFilter === "all" || slideFilter === status ||
              (slideFilter === "needs_attention" && status === "failed")).map(({ slide, status }) => {
              const number = slide.slide_number;
              return <PowerPointSlideResult key={number} {...{ slide, status }}
                description={descriptions[number] ?? ""} draft={edits[number]} canWrite={narrationAllowed}
                writingFeedback={statusFor(`write:${number}`)} validationFeedback={statusFor(`edit:${number}`)}
                edit={(value) => {
                  setEdits((old) => ({ ...old, [number]: value }));
                  setDeckConfirmed(false);
                  setResult(null);
                  announce("audio", "");
                  announce(`edit:${number}`, "");
                }}
                restore={() => setEdits(({ [number]: discarded, ...remaining }) => remaining)}
                describe={(value) => {
                  setDescriptions((old) => ({ ...old, [number]: value }));
                  setDeckConfirmed(false);
                  setResult(null);
                  announce("audio", "");
                  announce(`write:${number}`, "");
                }}
                validate={() => previewSlide(number, edits[number])} regenerate={() => previewSlide(number)}
                useSourceReadback={() => previewSlide(number, null, true)} />;
            })}
          </fieldset>
          {draftAudioRows.length > 0 && <p className="voice-help">
            Confirming review includes {draftAudioRows.length} {draftAudioRows.length === 1 ? "draft on a slide marked" : "drafts on slides marked"} Needs attention or Failed.
          </p>}
          {slidesWithAudio > 0 && slidesWithoutReviewedAudio > 0 && <p className="voice-help">
            {slidesWithoutReviewedAudio} {slidesWithoutReviewedAudio === 1 ? "slide has no script available for review and will be silent" : "slides have no scripts available for review and will be silent"}.
          </p>}
          <label className="toggle voice-actions"><input type="checkbox" checked={deckConfirmed} disabled={!slidesWithAudio || busy}
            onChange={(event) => setDeckConfirmed(event.target.checked)} />
            I reviewed the deck scripts for internal-review audio
          </label>
        </section>}
        <div className="form-actions">
          <button type="submit" className="button primary"
            disabled={busy || Boolean(audioBlock)} aria-busy={operation?.scope === "audio"} aria-describedby="voice-audio-feedback voice-audio-help">
            <Volume2 size={16} aria-hidden="true" /> {operation?.scope === "audio" ? "Generating audio…" : "Generate audio"}
          </button>
          {result && <button type="button" className="button secondary" onClick={() => voiceResult.current?.focus()}>
            {feedback.audio?.kind === "success" ? "View audio result" : "View previous audio result"}
          </button>}
        </div>
        {audioBlock && <p id="voice-audio-help" className="voice-help">{audioBlock}</p>}
        <ActionFeedback id="voice-audio-feedback" feedback={statusFor("audio")} />
      </fieldset>
      <fieldset className="work-form" disabled={Boolean(busy)}>
        <section className="card voice-settings">
          <header className="section-title"><h2>Voice settings</h2></header>
          <label className="field">Speech provider<select value={provider} onChange={(event) => changeOption("provider_id", event.target.value)}>
            {Object.entries(providerNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></label>
          <label className="field">Voice<select value={voice} disabled={!voiceReady} onChange={(event) => changeOption("voice_id", event.target.value)}>
            <option value="">Default{!voice && selectedVoice ? ` · ${selectedVoice}` : ""}</option>
            {voice && !voices.some((item) => item.voice_id === voice) && <option value={voice}>{voice}</option>}
            {voices.map((item) => <option key={item.voice_id} value={item.voice_id}>{item.display_name}</option>)}
          </select></label>
          <label className="field">Speaking speed<input type="number" min="0.5" max="2" step="0.05" required
            value={speed} onChange={(event) => changeOption("speed", event.target.value)} /></label>
          <label className="toggle"><input type="checkbox" checked={Boolean(health?.ffmpeg_available && mp3)}
            disabled={!health?.ffmpeg_available} onChange={(event) => changeOption("include_mp3", event.target.checked)} />
            <span>Include MP3{health && !health.ffmpeg_available && <small>Install ffmpeg to add MP3 downloads.</small>}</span></label>
          {(healthError || voiceError) && <p className="notice warning" role="status">{healthError || voiceError}</p>}
          {!healthError && !voiceError && !voiceReady && <p className="voice-help" role="status">
            {voiceOptions ? "No voices are available for this provider." : health ? "Loading voices for this provider…" : "Connecting to the voice service…"}
          </p>}
        </section>
      </fieldset>
    </form>
    {result && <VoiceResult key={result.job_id} result={result} resultRef={voiceResult} version={version} busy={busy} canEncodeMp3={health?.ffmpeg_available}
      exportingDeck={operation?.scope === "result"} downloadNarratedDeck={powerPointFile && downloadNarratedDeck}
      statusFor={statusFor} downloadText={downloadText} announce={announce}
      voices={provider === result.narration_manifest.provider_id ? voices : []} regenerate={(segment, data) =>
        run(`segment:${segment}`, "Regenerating this audio segment…", async () => {
          const path = `${api}/jobs/${encodeURIComponent(result.job_id)}/segments/${encodeURIComponent(segment)}/regenerate`;
          setResult(await fetchJson(path, jsonBody(data)));
          setVersion((previous) => previous + 1);
          return "Segment audio and the combined track were updated.";
        })} />}
  </section>;
}
