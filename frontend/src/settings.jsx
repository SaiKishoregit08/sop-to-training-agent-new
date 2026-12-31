import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDownToLine, FileArchive, ImagePlus, Settings as SettingsIcon } from "lucide-react";
import {
  brandingLogoUrl, brandingPath, downloadBrandedPromptPackage, fetchJson,
  jsonBody, previewBranding, request,
} from "./api.js";
import "./settings.css";

const colorFields = {
  primary: ["Primary colour", "#030460"],
  secondary: ["Secondary colour", "#0078B5"],
  accent: ["Accent colour", "#02B4D8"],
  background: ["Background colour", "#FFFFFF"],
  body_text: ["Body text colour", "#192B42"],
};
const fontFamilies = ["Aptos", "Arial", "Calibri", "DM Sans", "Museo Sans", "Open Sans", "Roboto", "Verdana"];
const alignments = { left: "Left", center: "Center", right: "Right" };
const layouts = {
  automatic: "Automatic", visual_first: "Visual-first", structured: "Structured",
  compact: "Compact", spacious: "Spacious",
};
const samples = {
  cover: "Cover", content: "Content", process: "Process flow", table: "Technical table", warning: "Warning",
};
const validHex = (color) => /^#[\da-f]{6}$/i.test(color || "");
const color = (settings, key) => validHex(settings.palette[key]) ? settings.palette[key] : colorFields[key][1];
const writeJson = (data, method) => ({ ...jsonBody(data), method });

export function useBrandingWorkspace() {
  const [state, setState] = useState({ data: null, error: "" });
  const pending = useRef(null);
  const reload = useCallback(() => {
    if (pending.current) return pending.current;
    pending.current = fetchJson(`${brandingPath}/workspace`).then((data) => {
      setState({ data, error: "" });
      return data;
    }).catch((error) => {
      setState((current) => ({ ...current, error: error.message }));
      return null;
    }).finally(() => { pending.current = null; });
    return pending.current;
  }, []);
  return { ...state, reload };
}

function Choice({ label, value, choices, onChange, empty }) {
  return <label className="field">{label}<select value={value ?? ""} onChange={(event) => onChange(event.target.value || null)}>
    {empty && <option value="">{empty}</option>}
    {Object.entries(choices).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
  </select></label>;
}

function TextField({ label, value, onChange, maxLength = 140, placeholder }) {
  return <label className="field">{label}<input value={value} maxLength={maxLength} placeholder={placeholder}
    onChange={(event) => onChange(event.target.value)} /></label>;
}

function Check({ label, value, onChange, disabled }) {
  return <label className="toggle"><input type="checkbox" checked={value} disabled={disabled}
    onChange={(event) => onChange(event.target.checked)} />{label}</label>;
}

function Instructions({ result }) {
  return result && <div className="branding-instructions">
    {result.warnings.length > 0 && <ul className="notice warning branding-warnings" role="status">
      {result.warnings.map((warning) => <li key={warning}>{warning}</li>)}
    </ul>}
    {result.markdown
      ? <label className="field prompt-preview">Branding instruction Markdown
        <textarea readOnly spellCheck={false} value={result.markdown} />
      </label>
      : <p className="branding-help">These settings produce no additional Markdown.</p>}
  </div>;
}

function PreviewSample({ settings, sample }) {
  const { identity, header, footer, typography, template, layout } = settings;
  const cover = sample === "cover";
  const ordinal = String(Object.keys(samples).indexOf(sample) + 1);
  const example = { company_name: identity.company_name, sop_number: "SOP-TRAINING-001",
    sop_title: "Equipment handling", sop_version: "1.0", slide_number: ordinal, total_slides: "" };
  const resolve = (text) => text.includes("{total_slides}") ? "" : text.replace(/\{([a-z_]+)\}/g, (_, key) => example[key] || "");
  const headerText = header.enabled && [
    header.company_name && identity.company_name, header.sop_number && cover && example.sop_number, resolve(header.custom_text),
  ].filter(Boolean).join(" · ");
  const footerText = footer.enabled && [
    resolve(footer.custom_text), footer.sop_version && cover && "Version 1.0",
    footer.slide_number && ordinal, resolve(footer.confidentiality),
  ].filter(Boolean).join(" · ");
  const showLogo = identity.logo_enabled && identity.logo_id &&
    (identity.logo_visibility === "all" || identity.logo_visibility === (cover ? "cover" : "content"));
  return <div className={`branding-slide template-${template} layout-${layout}`} style={{
    "--preview-primary": color(settings, "primary"), "--preview-secondary": color(settings, "secondary"),
    "--preview-accent": color(settings, "accent"), "--preview-bg": color(settings, "background"),
    "--preview-ink": color(settings, "body_text"), "--preview-title-size": typography.title_size || 34,
    "--preview-body-size": typography.body_size || 18, "--preview-heading-weight":
      ({ regular: 400, semibold: 600, bold: 700 })[typography.heading_style] || 700,
    fontFamily: typography.font_family ? `"${typography.font_family}", sans-serif` : undefined,
  }}>
    {showLogo && <img className={`branding-slide-logo ${identity.logo_position} ${identity.logo_size}`}
      src={brandingLogoUrl(identity.logo_id)} alt="Company logo in preview" />}
    {headerText && <div className="branding-slide-chrome" style={{ textAlign: header.alignment }}>{headerText}</div>}
    <div className="branding-slide-content">
      <h3>{({ cover: "Equipment handling", content: "Pre-use verification", process: "Preparation sequence",
        table: "Operating parameters", warning: "Stop and report" })[sample]}</h3>
      {cover && <p>Training overview · SOP-TRAINING-001</p>}
      {sample === "content" && <ul><li>Confirm the equipment is available.</li><li>Check the current operating status.</li></ul>}
      {sample === "process" && <ol className="branding-slide-flow"><li>Inspect</li><li>Prepare</li><li>Record</li></ol>}
      {sample === "table" && <table><thead><tr><th>Parameter</th><th>Example</th></tr></thead>
        <tbody><tr><td>Inspection window</td><td>15 minutes</td></tr></tbody></table>}
      {sample === "warning" && <p className="branding-slide-warning">Keep the equipment out of use when a defect is found.</p>}
    </div>
    {footerText && <div className="branding-slide-chrome" style={{ textAlign: footer.alignment }}>{footerText}</div>}
    {!cover && <div className="branding-slide-citation">Section 4.1 | p. 2</div>}
  </div>;
}

export default function BrandingSettings({ show, workspace }) {
  const { data, reload } = workspace;
  const [templates, setTemplates] = useState([]);
  const [profileId, setProfileId] = useState("");
  const [version, setVersion] = useState(0);
  const [name, setName] = useState("");
  const [settings, setSettings] = useState(null);
  const [sample, setSample] = useState("cover");
  const [instructions, setInstructions] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [paletteWarnings, setPaletteWarnings] = useState([]);
  const [pendingEnabled, setPendingEnabled] = useState(null);
  const palette = settings?.palette;

  useEffect(() => {
    if (!show) return;
    if (!data) reload();
    if (!templates.length) {
      fetchJson(`${brandingPath}/templates`).then(setTemplates).catch((problem) => setError(problem.message));
    }
  }, [show, data, reload, templates.length]);
  useEffect(() => {
    if (data) setSettings((previous) => previous || data.defaults);
  }, [data]);
  useEffect(() => {
    if (!show || !data || !palette || Object.values(palette).some((value) => value && !validHex(value))) {
      setPaletteWarnings([]);
      return;
    }
    let active = true;
    const timer = setTimeout(() => {
      previewBranding({ palette }).then((result) => {
        if (active) setPaletteWarnings(result.warnings);
      }).catch(() => { if (active) setPaletteWarnings([]); });
    }, 350);
    return () => { active = false; clearTimeout(timer); };
  }, [show, data, palette]);

  function load(profile, defaults = data.defaults) {
    setProfileId(profile?.id || "");
    setVersion(profile?.version || 0);
    setName(profile?.name || "");
    setSettings(profile?.settings || defaults);
    setInstructions(null);
  }
  function update(group, key, value) {
    setSettings((current) => ({ ...current, [group]: { ...current[group], [key]: value } }));
    setInstructions(null);
  }
  function replace(key, value) {
    setSettings((current) => ({ ...current, [key]: value }));
    setInstructions(null);
  }
  async function act(action) {
    setBusy(true);
    setError("");
    setMessage("");
    try { setMessage(await action() || ""); }
    catch (problem) { setError(problem.message); }
    finally { setBusy(false); }
  }
  async function save(asNew = false, duplicate = false) {
    await act(async () => {
      const selected = data.profiles.find((profile) => profile.id === profileId);
      const updateExisting = profileId && !asNew && !duplicate;
      const payload = duplicate
        ? { name: `${selected.name.slice(0, 75)} copy`, settings: selected.settings }
        : { name, settings };
      const saved = await fetchJson(updateExisting ? `${brandingPath}/profiles/${profileId}` : `${brandingPath}/profiles`,
        updateExisting ? writeJson({ ...payload, version }, "PUT") : jsonBody(payload));
      load(saved);
      await reload();
      return `Saved ${saved.name} (version ${saved.version}).`;
    });
  }
  async function preferences(value) {
    await fetchJson(`${brandingPath}/preferences`, writeJson(value, "PUT"));
    await reload();
  }
  async function uploadLogo(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    await act(async () => {
      const form = new FormData();
      form.append("file", file);
      const logo = await fetchJson(`${brandingPath}/logos`, { method: "POST", body: form });
      replace("identity", { ...settings.identity, logo_id: logo.id, logo_enabled: true });
      return "Logo added to this configuration. Save the configuration to reuse it.";
    });
  }
  const change = (group, key) => (value) => update(group, key, value);
  return <section hidden={!show}>
    <header className="page-heading"><h1>Settings</h1><p>Brand the PowerPoint prompts you send to an external presentation generator.</p></header>
    {workspace.error && <p role="alert" className="notice error">{workspace.error}</p>}
    {!data && !workspace.error && <p role="status">Loading branding settings…</p>}
    {data && settings && <div className="branding-workspace">
      <fieldset className="work-form" disabled={busy} aria-label="PowerPoint branding settings">
        <section className="card branding-settings-card">
          <h2>Saved configurations</h2>
          <Choice label="Load configuration" value={profileId} empty="New configuration"
            choices={Object.fromEntries(data.profiles.map((profile) => [profile.id, profile.name]))}
            onChange={(id) => { load(data.profiles.find((profile) => profile.id === id)); setError(""); setMessage(""); }} />
          <TextField label="Configuration name" value={name} onChange={setName} maxLength={80} />
          <div className="form-actions">
            <button type="button" className="button primary" disabled={!name.trim()} onClick={() => save()}>Save changes</button>
            <button type="button" className="button secondary" disabled={!name.trim()} onClick={() => save(true)}>Save as new configuration</button>
            <button type="button" className="button secondary" disabled={!profileId} onClick={() => save(false, true)}>Duplicate configuration</button>
            <button type="button" className="button secondary" disabled={!profileId} onClick={() => act(async () => {
              await preferences({ ...data.preferences, default_profile_id: profileId });
              return "Default configuration saved.";
            })}>Set as default</button>
            <button type="button" className="button secondary" disabled={!profileId} onClick={() => {
              if (!window.confirm("Delete this saved branding configuration?")) return;
              act(async () => {
                await request(`${brandingPath}/profiles/${profileId}?version=${version}`, { method: "DELETE" });
                load(null);
                await reload();
                return "Configuration deleted.";
              });
            }}>Delete configuration</button>
          </div>
          <Check label="Apply branding settings to PowerPoint prompts" value={pendingEnabled ?? data.preferences.enabled}
            disabled={!data.preferences.default_profile_id} onChange={(enabled) => {
              setPendingEnabled(enabled);
              act(async () => {
                try {
                  await preferences({ ...data.preferences, enabled });
                  return enabled ? "Default branding enabled." : "Default branding disabled.";
                } finally {
                  setPendingEnabled(null);
                }
              });
            }} />
          {!data.preferences.default_profile_id && <p className="branding-help">Save a configuration and set it as default to enable it automatically.</p>}
          <button type="button" className="text-button" onClick={() => act(async () => {
            await preferences({ enabled: false, default_profile_id: null });
            load(null);
            return "Application defaults restored. Saved configurations are still available.";
          })}>Restore application defaults</button>
          {message && <p role="status" className="notice">{message}</p>}
          {error && <p role="alert" className="notice error">{error}</p>}
        </section>

        <section className="card branding-settings-card">
          <h2>Brand identity</h2>
          <TextField label="Company name" value={settings.identity.company_name} onChange={change("identity", "company_name")} maxLength={100} />
          <div className="branding-logo-row">
            {settings.identity.logo_id
              ? <img src={brandingLogoUrl(settings.identity.logo_id)} alt="Uploaded company logo" />
              : <span className="option-icon"><ImagePlus size={19} aria-hidden="true" /></span>}
            <label className="field">{settings.identity.logo_id ? "Replace logo" : "Upload company logo"}
              <input type="file" accept="image/png,image/jpeg,image/webp" onChange={uploadLogo} />
            </label>
            {settings.identity.logo_id && <button type="button" className="button secondary"
              onClick={() => update("identity", "logo_id", null)}>Remove logo</button>}
          </div>
          <Check label="Enable logo on slides" value={settings.identity.logo_enabled} onChange={change("identity", "logo_enabled")} />
          <div className="branding-fields">
            <Choice label="Logo position" value={settings.identity.logo_position} onChange={change("identity", "logo_position")}
              choices={{ top_left: "Top left", top_right: "Top right", bottom_left: "Bottom left", bottom_right: "Bottom right" }} />
            <Choice label="Logo size" value={settings.identity.logo_size} onChange={change("identity", "logo_size")}
              choices={{ small: "Small", medium: "Medium", large: "Large" }} />
            <Choice label="Logo visibility" value={settings.identity.logo_visibility} onChange={change("identity", "logo_visibility")}
              choices={{ all: "All slides", cover: "Cover slide only", content: "Content slides only" }} />
          </div>
        </section>

        <section className="card branding-settings-card">
          <h2>Brand colours</h2>
          <div className="branding-colors">
            {Object.entries(colorFields).map(([key, [label, fallback]]) => <div className="branding-color" key={key}>
              <input type="color" aria-label={`Pick ${label.toLowerCase()}`} value={color(settings, key)}
                onChange={(event) => update("palette", key, event.target.value.toUpperCase())} />
              <TextField label={`${label} HEX`} value={palette[key] || ""} placeholder={fallback}
                maxLength={7} onChange={(value) => update("palette", key, value || null)} />
            </div>)}
          </div>
          {Object.values(palette).some((value) => value && !validHex(value)) &&
            <p role="alert" className="notice warning">Enter colours as six-digit HEX values such as #030460.</p>}
          {paletteWarnings.length > 0 && <ul className="notice warning branding-warnings">
            {paletteWarnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>}
          <button type="button" className="text-button" onClick={() => replace("palette", data.defaults.palette)}>Reset colours</button>
        </section>

        <section className="card branding-settings-card">
          <h2>Typography</h2>
          <div className="branding-fields">
            <Choice label="Font family" value={settings.typography.font_family} empty="Existing default"
              choices={Object.fromEntries(fontFamilies.map((font) => [font, font]))} onChange={change("typography", "font_family")} />
            <Choice label="Heading style" value={settings.typography.heading_style} empty="Existing default"
              choices={{ regular: "Regular", semibold: "Semibold", bold: "Bold" }} onChange={change("typography", "heading_style")} />
            {[[ "title_size", "Title font size", 24, 60 ], [ "body_size", "Body font size", 16, 32 ]].map(([key, label, min, max]) =>
              <label className="field" key={key}>{label} (pt)
                <input type="number" min={min} max={max} step="1" value={settings.typography[key] ?? ""}
                  placeholder="Existing default" onChange={(event) => update("typography", key,
                    event.target.value === "" ? null : Number(event.target.value))} />
              </label>)}
          </div>
          <button type="button" className="text-button" onClick={() => replace("typography", data.defaults.typography)}>Restore default typography</button>
        </section>

        <section className="card branding-settings-card">
          <h2>Presentation template</h2>
          <div className="branding-templates" role="radiogroup" aria-label="Presentation template">
            {templates.map((template) => <label className="branding-template" key={template.id}>
              <input type="radio" name="branding-template" checked={settings.template === template.id}
                onChange={() => replace("template", template.id)} />
              <span aria-hidden="true" className={`branding-template-preview template-${template.id}`}><i /><i /><i /></span>
              <strong>{template.name}</strong><small>{template.description}</small>
            </label>)}
          </div>
          <Choice label="Layout preference" value={settings.layout} choices={layouts} onChange={(value) => replace("layout", value)} />
        </section>

        {["header", "footer"].map((group) => <section className="card branding-settings-card" key={group}>
          <h2>{group === "header" ? "Header" : "Footer"} configuration</h2>
          <Check label={`Enable optional custom ${group}`} value={settings[group].enabled} onChange={change(group, "enabled")} />
          <fieldset className="branding-chrome-fields" disabled={!settings[group].enabled}>
            <TextField label={`Custom ${group} text`} value={settings[group].custom_text} onChange={change(group, "custom_text")} />
            {group === "header" ? <>
              <Check label="Show company name in header" value={settings.header.company_name} onChange={change("header", "company_name")} />
              <Check label="Show SOP number on cover" value={settings.header.sop_number} onChange={change("header", "sop_number")} />
            </> : <>
              <TextField label="Confidentiality text" value={settings.footer.confidentiality} onChange={change("footer", "confidentiality")} maxLength={100} />
              <Check label="Show SOP version on cover" value={settings.footer.sop_version} onChange={change("footer", "sop_version")} />
              <Check label="Show current slide number" value={settings.footer.slide_number} onChange={change("footer", "slide_number")} />
            </>}
            <Choice label={`${group === "header" ? "Header" : "Footer"} alignment`} value={settings[group].alignment}
              choices={alignments} onChange={change(group, "alignment")} />
          </fieldset>
          {group === "footer" && <p className="branding-help">The source citation footer stays separate. Total slide counts are excluded.</p>}
          {group === "header" && <p className="branding-help">Use {"{company_name}"}, {"{sop_number}"}, {"{sop_title}"}, {"{sop_version}"}, or {"{slide_number}"} in custom text.</p>}
        </section>)}
      </fieldset>
      <aside className="card branding-settings-card branding-preview" aria-label="Presentation preview">
        <h2>Presentation preview</h2>
        <p className="branding-help">Illustrative 16:9 preview. The external generator controls final rendering.</p>
        <Choice label="Sample slide" value={sample} choices={samples} onChange={setSample} />
        <PreviewSample settings={settings} sample={sample} />
        <button type="button" className="button secondary" disabled={busy} onClick={() => act(async () => {
          setInstructions(await previewBranding(settings));
        })}>Preview branding instructions</button>
        <Instructions result={instructions} />
        {error && <p className="branding-help">{error}</p>}
      </aside>
    </div>}
  </section>;
}

export function BrandingControls({ workspace, selection, source, onChange, getPackage }) {
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const previewRequest = useRef(0);
  const { data, reload } = workspace;
  const profile = data?.profiles.find((entry) => entry.id === selection.profileId);
  const missing = selection.profileId && data && !profile;
  useEffect(() => { if (!data) reload(); }, [data, reload]);
  useEffect(() => {
    previewRequest.current += 1;
    setPreview(null);
    setError("");
    setBusy(false);
  }, [selection.enabled, profile, source]);
  return <section className="card branding-settings-card" aria-label="Prompt branding">
    <h2>PowerPoint prompt branding</h2>
    <Check label="Apply branding settings" value={selection.enabled} disabled={!data?.profiles.length && !selection.enabled}
      onChange={(enabled) => onChange({ enabled, profileId: selection.profileId || data?.profiles[0]?.id || "" })} />
    {data?.profiles.length > 0 && <Choice label="Selected profile" value={selection.profileId} empty="Choose a configuration"
      choices={{ ...(missing ? { [selection.profileId]: "Unavailable configuration" } : {}),
        ...Object.fromEntries(data.profiles.map((entry) => [entry.id, entry.name])) }}
      onChange={(profileId) => onChange({ enabled: selection.enabled && Boolean(profileId), profileId: profileId || "" })} />}
    {workspace.error && <p className="notice error" role="alert">{workspace.error}</p>}
    {missing && selection.enabled && <p className="notice error" role="alert">The selected configuration is unavailable.</p>}
    <div className="form-actions">
      <button type="button" className="button secondary" disabled={!profile || !selection.enabled || busy}
        onClick={async () => {
          const id = ++previewRequest.current;
          setBusy(true);
          setError("");
          try {
            const result = await previewBranding(profile.settings, await getPackage());
            if (previewRequest.current === id) setPreview(result);
          } catch (problem) {
            if (previewRequest.current === id) setError(problem.message);
          } finally {
            if (previewRequest.current === id) setBusy(false);
          }
        }}>Preview branding instructions</button>
      <a className="button secondary" href="#settings"><SettingsIcon size={16} aria-hidden="true" /> Manage settings</a>
    </div>
    {error && <p role="alert" className="notice error">{error}</p>}
    <Instructions result={preview} />
  </section>;
}

export function BrandingDownloads({ branding, prompt, filename }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!branding?.logo && !branding?.warnings.length) return null;
  return <div className="branding-downloads">
    {branding.warnings.length > 0 && <ul className="notice warning branding-warnings">
      {branding.warnings.map((warning) => <li key={warning}>{warning}</li>)}
    </ul>}
    {branding.logo && <>
      <p className="branding-help">Attach the supplied logo along with the Markdown prompt in the external generator.</p>
      <div className="download-actions">
        <a className="button secondary" href={`${brandingLogoUrl(branding.logo.id)}?download=true`}>
          <ArrowDownToLine size={16} aria-hidden="true" /> Download logo
        </a>
        <button type="button" className="button secondary" disabled={busy} onClick={async () => {
          setBusy(true);
          setError("");
          try { await downloadBrandedPromptPackage(prompt, filename, branding.logo); }
          catch (problem) { setError(problem.message); }
          finally { setBusy(false); }
        }}><FileArchive size={16} aria-hidden="true" /> Download prompt package</button>
      </div>
    </>}
    {error && <p role="alert" className="notice error">{error}</p>}
  </div>;
}
