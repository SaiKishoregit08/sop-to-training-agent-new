import React, { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine, ChevronLeft, ChevronRight, ClipboardCheck, Eye, Info,
  LoaderCircle, RefreshCw, SlidersHorizontal, TriangleAlert, UserRound, Video, Volume2, VolumeX,
} from "lucide-react";
import { downloadVideoArtifact, getAvatarProfile, previewVideoScenes } from "./api.js";

function AvatarThumbnail({ avatar }) {
  const [failed, setFailed] = useState(false);
  if (!avatar) return <UserRound size={24} aria-hidden="true" />;
  if (avatar.avatar_enabled === false && (!avatar.preview_asset || failed)) {
    return <VolumeX size={24} aria-hidden="true" />;
  }
  if (!avatar.preview_asset || failed) {
    return <UserRound size={24} aria-hidden="true" />;
  }
  return <img src={avatar.preview_asset} alt={avatar.name} onError={() => setFailed(true)} />;
}

export function VideoPresentationConfigurator({
  catalog,
  settings,
  onChange,
  scenes = [],
  disabled = false,
  canPreviewJson = false,
  previewRunning = false,
  onPreviewJson,
}) {
  const [inspectedAvatarId, setInspectedAvatarId] = useState("");
  const [inspectedProfile, setInspectedProfile] = useState(null);
  const [profileLoading, setProfileLoading] = useState(false);
  const [profileError, setProfileError] = useState("");

  useEffect(() => {
    if (!inspectedAvatarId) {
      setInspectedProfile(null);
      return;
    }
    let active = true;
    setProfileLoading(true);
    setProfileError("");
    getAvatarProfile(inspectedAvatarId)
      .then((res) => {
        if (active) setInspectedProfile(res.avatar_profile || null);
      })
      .catch((err) => {
        if (active) setProfileError(err.message);
      })
      .finally(() => {
        if (active) setProfileLoading(false);
      });
    return () => { active = false; };
  }, [inspectedAvatarId]);

  if (!catalog || !settings) {
    return (
      <section className="card video-custom-card">
        <p className="video-muted">Loading presentation catalog options…</p>
      </section>
    );
  }

  const avatars = catalog.avatars || [];
  const positions = catalog.avatar_positions || [];
  const sizes = catalog.avatar_sizes || [];
  const gestures = catalog.gesture_styles || [];
  const tones = catalog.presenter_tones || [];
  const speeds = catalog.speaking_speeds || [];
  const pauseStyles = catalog.pause_styles || [];
  const themes = catalog.text_themes || [];
  const typographyCatalog = catalog.typography || {};
  const layoutConfig = catalog.layouts || { modes: ["automatic", "manual"], options: [] };

  const avatar = settings.avatar || {};
  const textTheme = settings.text_theme || {};
  const typography = settings.typography || {};
  const sceneLayout = settings.scene_layout || { mode: "automatic", default_layout: null, scene_overrides: {}, scene_avatar_overrides: {} };

  const activeAvatar = avatars.find((item) => item.avatar_id === avatar.avatar_id) || avatars[0];
  const avatarEnabled = activeAvatar ? activeAvatar.avatar_enabled !== false : avatar.avatar_id !== "no_avatar";
  const activeTheme = themes.find((item) => item.theme_id === textTheme.theme_id) || themes[0];

  const updateAvatar = (patch) => onChange({ ...settings, avatar: { ...avatar, ...patch } });
  const updateTypography = (patch) => onChange({ ...settings, typography: { ...typography, ...patch } });
  const updateLayout = (patch) => onChange({ ...settings, scene_layout: { ...sceneLayout, ...patch } });
  const selectTheme = (theme) =>
    onChange({
      ...settings,
      text_theme: { theme_id: theme.theme_id },
      typography: {
        ...typography,
        heading_font: theme.heading_font || null,
        body_font: theme.body_font || null,
      },
    });

  return (
    <section className="card video-custom-card" aria-label="Colossyan presentation customization">
      <header className="section-title">
        <h2>Video presentation customization</h2>
        <p>Configure presenter avatar, gestures, voice tone, text theme, typography, and scene layouts from the catalog.</p>
      </header>

      <div className="video-custom-section">
        <h3>1. AI Avatar selection &amp; framing</h3>
        <div className="avatar-grid" role="radiogroup" aria-label="Avatar selection">
          {avatars.map((item) => {
            const selected = avatar.avatar_id === item.avatar_id;
            const inspecting = inspectedAvatarId === item.avatar_id;
            return (
              <div key={item.avatar_id} className={`avatar-card ${selected ? "selected" : ""}`} data-avatar-id={item.avatar_id}>
                <div className="avatar-card-head">
                  <span className="avatar-thumb">
                    <AvatarThumbnail avatar={item} />
                  </span>
                  <div className="avatar-card-title">
                    <strong>{item.name}</strong>
                    <small>{item.avatar_enabled === false ? "Voiceover only" : "Presenter avatar"}</small>
                  </div>
                  {selected && <span className="badge positive">Selected</span>}
                </div>
                <p className="avatar-desc">{item.description}</p>
                <div className="avatar-card-actions">
                  <button
                    type="button"
                    className="button secondary compact"
                    disabled={disabled}
                    onClick={() => setInspectedAvatarId(inspecting ? "" : item.avatar_id)}
                  >
                    <Eye size={14} /> {inspecting ? "Hide profile" : "Preview"}
                  </button>
                  <button
                    type="button"
                    className={`button compact ${selected ? "primary" : "secondary"}`}
                    disabled={disabled}
                    aria-pressed={selected}
                    onClick={() => updateAvatar({ avatar_id: item.avatar_id })}
                  >
                    {selected ? "Selected" : "Select"}
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        {inspectedAvatarId && (
          <div className="avatar-profile-box" aria-live="polite">
            {profileLoading && <p className="video-muted">Loading avatar profile…</p>}
            {profileError && <p className="notice error">{profileError}</p>}
            {inspectedProfile && !profileLoading && (
              <>
                <div className="avatar-profile-head">
                  <strong>{inspectedProfile.avatar_name} · Profile details</strong>
                  <span>{inspectedProfile.avatar_role}</span>
                </div>
                <dl className="avatar-profile-facts">
                  <div><dt>Appearance</dt><dd>{inspectedProfile.appearance?.presenter_persona}{inspectedProfile.appearance?.hairstyle ? ` · ${inspectedProfile.appearance.hairstyle}` : ""}</dd></div>
                  <div><dt>Attire</dt><dd>{inspectedProfile.clothing?.primary_attire}</dd></div>
                  <div><dt>Voice profile</dt><dd>{inspectedProfile.voice_profile?.voice_type} · {inspectedProfile.voice_profile?.speaking_speed}</dd></div>
                  <div><dt>Expressions &amp; posture</dt><dd>{inspectedProfile.facial_expressions?.default} · {inspectedProfile.body_language?.posture}</dd></div>
                </dl>
              </>
            )}
          </div>
        )}

        <div className="video-subgrid">
          <label className="field">
            <span>Avatar position</span>
            <select
              disabled={disabled || !avatarEnabled}
              value={avatar.position || "right"}
              onChange={(event) => updateAvatar({ position: event.target.value })}
            >
              {positions.map((pos) => (
                <option key={pos.id} value={pos.id}>{pos.label}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Avatar size</span>
            <select
              disabled={disabled || !avatarEnabled}
              value={avatar.size || "medium"}
              onChange={(event) => updateAvatar({ size: event.target.value })}
            >
              {sizes.map((sz) => (
                <option key={sz.id} value={sz.id}>{sz.label}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Gesture style</span>
            <select
              disabled={disabled || !avatarEnabled}
              value={avatar.gesture_style || "natural"}
              onChange={(event) => updateAvatar({ gesture_style: event.target.value })}
            >
              {gestures.map((g) => (
                <option key={g.id} value={g.id}>{g.label}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>{avatarEnabled ? "Presenter tone" : "Voiceover tone"}</span>
            <select
              disabled={disabled}
              value={avatar.presenter_tone || "professional"}
              onChange={(event) => updateAvatar({ presenter_tone: event.target.value })}
            >
              {tones.map((tone) => (
                <option key={tone.id} value={tone.id}>{tone.label}</option>
              ))}
            </select>
          </label>
          {speeds.length > 0 && (
            <label className="field">
              <span>Speaking speed</span>
              <select
                disabled={disabled}
                value={avatar.speaking_speed || ""}
                onChange={(event) => updateAvatar({ speaking_speed: event.target.value || null })}
              >
                <option value="">Avatar profile default</option>
                {speeds.map((sp) => (
                  <option key={sp.id} value={sp.id}>{sp.label}</option>
                ))}
              </select>
            </label>
          )}
          {pauseStyles.length > 0 && (
            <label className="field">
              <span>Narration pauses</span>
              <select
                disabled={disabled}
                value={avatar.pauses || ""}
                onChange={(event) => updateAvatar({ pauses: event.target.value || null })}
              >
                <option value="">Avatar profile default</option>
                {pauseStyles.map((ps) => (
                  <option key={ps.id} value={ps.id}>{ps.label}</option>
                ))}
              </select>
            </label>
          )}
        </div>
        {!avatarEnabled && (
          <div className="notice info">
            <Info size={16} aria-hidden="true" />
            <div>No-avatar mode active: on-screen presenter cues and lip-sync instructions are omitted; voiceover narration, subtitles, and SOP visuals remain active.</div>
          </div>
        )}
      </div>

      <div className="video-custom-section">
        <h3>2. Text theme &amp; typography</h3>
        <div className="theme-grid" role="group" aria-label="Text theme">
          {themes.map((theme) => {
            const selected = activeTheme?.theme_id === theme.theme_id;
            return (
              <button
                key={theme.theme_id}
                type="button"
                disabled={disabled}
                aria-pressed={selected}
                className={`theme-card ${selected ? "selected" : ""}`}
                onClick={() => selectTheme(theme)}
              >
                <div className="theme-swatches" aria-hidden="true">
                  <span style={{ background: theme.background_color }} title="Background" />
                  <span style={{ background: theme.heading_color }} title="Heading" />
                  <span style={{ background: theme.body_text_color }} title="Body" />
                  <span style={{ background: theme.highlight_color }} title="Highlight" />
                </div>
                <strong>{theme.theme_name}</strong>
                <small>{theme.heading_font} / {theme.body_font}</small>
              </button>
            );
          })}
        </div>

        <div className="video-subgrid">
          <label className="field">
            <span>Heading font</span>
            <select
              disabled={disabled}
              value={typography.heading_font || ""}
              onChange={(event) => updateTypography({ heading_font: event.target.value || null })}
            >
              <option value="">Theme default ({activeTheme?.heading_font || "Arial"})</option>
              {(typographyCatalog.font_families || []).map((font) => (
                <option key={font} value={font}>{font}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Body font</span>
            <select
              disabled={disabled}
              value={typography.body_font || ""}
              onChange={(event) => updateTypography({ body_font: event.target.value || null })}
            >
              <option value="">Theme default ({activeTheme?.body_font || "Open Sans"})</option>
              {(typographyCatalog.font_families || []).map((font) => (
                <option key={font} value={font}>{font}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Font size</span>
            <select
              disabled={disabled}
              value={typography.font_size || ""}
              onChange={(event) => updateTypography({ font_size: event.target.value || null })}
            >
              <option value="">Theme default ({activeTheme?.default_body_size || "medium"})</option>
              {(typographyCatalog.font_sizes || []).map((sz) => (
                <option key={sz} value={sz}>{sz}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Font weight</span>
            <select
              disabled={disabled}
              value={typography.font_weight || "regular"}
              onChange={(event) => updateTypography({ font_weight: event.target.value })}
            >
              {(typographyCatalog.font_weights || []).map((w) => (
                <option key={w} value={w}>{w}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Text alignment</span>
            <select
              disabled={disabled}
              value={typography.alignment || "left"}
              onChange={(event) => updateTypography({ alignment: event.target.value })}
            >
              {(typographyCatalog.alignments || []).map((align) => (
                <option key={align} value={align}>{align}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Subtitle style</span>
            <select
              disabled={disabled}
              value={typography.subtitle_style || "highlighted"}
              onChange={(event) => updateTypography({ subtitle_style: event.target.value })}
            >
              {(typographyCatalog.subtitle_styles || []).map((sub) => (
                <option key={sub.id} value={sub.id}>{sub.label}</option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="video-custom-section">
        <h3>3. Text layout mode &amp; default layout</h3>
        <div className="segmented" role="group" aria-label="Layout selection mode">
          {(layoutConfig.modes || ["automatic", "manual"]).map((mode) => (
            <button
              key={mode}
              type="button"
              disabled={disabled}
              aria-pressed={sceneLayout.mode === mode}
              onClick={() =>
                updateLayout({
                  mode,
                  default_layout:
                    mode === "manual"
                      ? sceneLayout.default_layout || layoutConfig.options?.[0]?.layout_id || "bullet_points"
                      : null,
                })
              }
            >
              <SlidersHorizontal size={14} />
              {mode === "automatic" ? "Automatic (Content-Driven)" : "Manual Default"}
            </button>
          ))}
        </div>
        <div className="layout-grid">
          {(layoutConfig.options || []).map((opt) => {
            const selected = sceneLayout.mode === "manual" && sceneLayout.default_layout === opt.layout_id;
            return (
              <button
                key={opt.layout_id}
                type="button"
                disabled={disabled}
                aria-pressed={selected}
                className={`layout-card ${selected ? "selected" : ""}`}
                onClick={() => updateLayout({ mode: "manual", default_layout: opt.layout_id })}
              >
                <strong>{opt.name}</strong>
                <small>{opt.description}</small>
              </button>
            );
          })}
        </div>
        {Object.keys(sceneLayout.scene_overrides || {}).length > 0 && (
          <p className="video-muted">
            Scene-specific layout overrides active: {Object.keys(sceneLayout.scene_overrides || {}).length}.{" "}
            <button
              type="button"
              className="text-button"
              disabled={disabled}
              onClick={() => updateLayout({ scene_overrides: {}, scene_avatar_overrides: {} })}
            >
              Reset scene overrides
            </button>
          </p>
        )}
        {canPreviewJson && (
          <div className="form-actions">
            <button
              type="button"
              className="button secondary"
              disabled={disabled || previewRunning}
              onClick={onPreviewJson}
            >
              {previewRunning ? <><LoaderCircle size={15} className="spin" /> Loading scene preview…</> : <><Eye size={15} /> Preview scenes before compile</>}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}

function SceneStageMockup({ scene, catalog, presentationSummary }) {
  const theme = presentationSummary?.text_theme || catalog?.text_themes?.[0] || {
    background_color: "#F2F7FB",
    heading_color: "#0F3D5E",
    body_text_color: "#1E293B",
    highlight_color: "#1B7188",
    heading_font: "Arial",
    body_font: "Open Sans",
  };
  const typo = presentationSummary?.typography || {};
  const avatars = catalog?.avatars || [];
  const avatarEntry = avatars.find((a) => a.avatar_id === scene.avatar_id);

  const headingFont = typo.heading_font || theme.heading_font || "Arial";
  const bodyFont = typo.body_font || theme.body_font || "Open Sans";
  const size = typo.font_size || theme.default_body_size || "medium";
  const fontPx = size === "small" ? "12px" : size === "large" ? "15px" : "13.5px";
  const headPx = size === "small" ? "16px" : size === "large" ? "21px" : "18px";
  const weight = typo.font_weight === "bold" ? 650 : 450;
  const align = typo.alignment || "left";
  const effectiveLayout = scene.safe_effective_layout || scene.layout_id || "bullet_points";
  const points = (scene.on_screen_points || []).slice(0, 4);

  return (
    <div
      className="scene-stage"
      style={{
        backgroundColor: theme.background_color,
        color: theme.body_text_color,
        fontFamily: bodyFont,
        fontSize: fontPx,
        fontWeight: weight,
        textAlign: align,
        borderColor: theme.highlight_color,
      }}
    >
      <div className="scene-stage-top">
        <span className="scene-layout-tag" style={{ backgroundColor: theme.highlight_color, color: theme.background_color }}>
          {scene.layout_name}
        </span>
        <span className="scene-meta-tag">{scene.scene_id || `SCENE_${String(scene.scene_number).padStart(3, "0")}`} · {scene.part_indicator}</span>
      </div>

      <div className={`scene-stage-body pos-${scene.avatar_enabled ? (scene.avatar_position || "right") : "none"}`}>
        <div className="scene-stage-content">
          <h4 style={{ color: theme.heading_color, fontFamily: headingFont, fontSize: headPx, textAlign: align }}>
            {scene.scene_title}
          </h4>
          {effectiveLayout === "title" && (
            <p className="scene-stage-lead">{points.join(" · ") || scene.spoken_narration}</p>
          )}
          {effectiveLayout === "bullet_points" && (
            <ul className="scene-stage-list">
              {points.map((pt, idx) => <li key={idx}>{pt}</li>)}
            </ul>
          )}
          {effectiveLayout === "step_by_step" && (
            <ol className="scene-stage-list">
              {points.map((pt, idx) => <li key={idx}>{pt}</li>)}
            </ol>
          )}
          {effectiveLayout === "highlight" && (
            <div className="scene-stage-highlight" style={{ borderLeftColor: theme.highlight_color }}>
              <strong>Key SOP Control</strong>
              {points.map((pt, idx) => <p key={idx}>{pt}</p>)}
            </div>
          )}
          {effectiveLayout === "info_cards" && (
            <div className="scene-stage-cards">
              {points.map((pt, idx) => (
                <div key={idx} className="scene-stage-mini-card" style={{ borderColor: theme.highlight_color }}>
                  <span>Item {idx + 1}</span>
                  <p>{pt}</p>
                </div>
              ))}
            </div>
          )}
          {effectiveLayout === "table" && (
            <table className="scene-stage-table" style={{ borderColor: theme.highlight_color }}>
              <thead>
                <tr>
                  <th style={{ borderColor: theme.highlight_color }}>SOP Requirement / Parameter</th>
                  <th style={{ borderColor: theme.highlight_color }}>Limits / Source</th>
                </tr>
              </thead>
              <tbody>
                {points.map((pt, idx) => (
                  <tr key={idx}>
                    <td style={{ borderColor: theme.highlight_color }}>{pt}</td>
                    <td style={{ borderColor: theme.highlight_color }}>
                      {scene.verbatim_limits?.[idx] || scene.source_citations?.[idx] || scene.source_citations?.[0] || "Validated SOP"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {scene.avatar_enabled && (
          <div className={`scene-stage-avatar size-${scene.avatar_size || "medium"}`} style={{ borderColor: theme.highlight_color }}>
            <span className="stage-avatar-img">
              <AvatarThumbnail avatar={avatarEntry} />
            </span>
            <strong>{scene.avatar_name}</strong>
            <small>{scene.avatar_position} · {scene.avatar_size} · {scene.gesture_style}</small>
          </div>
        )}
      </div>

      <div className={`scene-stage-subtitles style-${scene.subtitle_style || "highlighted"}`} style={{ borderColor: theme.highlight_color }}>
        <span>{scene.subtitle_segments?.[0] || scene.spoken_narration}</span>
      </div>
    </div>
  );
}

export function ScenePreviewNavigator({
  plan,
  catalog,
  settings,
  onChangeSettings,
  previewBusy = false,
  title = "Scene-by-scene preview & customization",
}) {
  const [sceneIdx, setSceneIdx] = useState(0);
  const scenes = plan?.scenes || [];
  if (!scenes.length) return null;

  const safeIndex = Math.min(sceneIdx, scenes.length - 1);
  const scene = scenes[safeIndex];
  const sceneId = scene.scene_id || `SCENE_${String(scene.scene_number).padStart(3, "0")}`;
  const sceneLayout = settings?.scene_layout || { mode: "automatic", default_layout: null, scene_overrides: {}, scene_avatar_overrides: {} };
  const layoutOptions = catalog?.layouts?.options || [];
  const positions = catalog?.avatar_positions || [];
  const sizes = catalog?.avatar_sizes || [];
  const gestures = catalog?.gesture_styles || [];
  const avatarOverrides = sceneLayout.scene_avatar_overrides?.[sceneId] || {};
  const avatarEnabled = Boolean(plan.presentation_summary?.avatar_enabled ?? scene.avatar_enabled);

  function setLayoutOverride(layoutId) {
    const nextOverrides = { ...(sceneLayout.scene_overrides || {}) };
    if (!layoutId) delete nextOverrides[sceneId];
    else nextOverrides[sceneId] = layoutId;
    onChangeSettings({
      ...settings,
      scene_layout: { ...sceneLayout, scene_overrides: nextOverrides },
    });
  }

  function setAvatarOverride(field, value) {
    const nextAvOverrides = { ...(sceneLayout.scene_avatar_overrides || {}) };
    const current = { ...(nextAvOverrides[sceneId] || {}) };
    if (!value) delete current[field];
    else current[field] = value;
    if (Object.keys(current).length === 0) delete nextAvOverrides[sceneId];
    else nextAvOverrides[sceneId] = current;
    onChangeSettings({
      ...settings,
      scene_layout: { ...sceneLayout, scene_avatar_overrides: nextAvOverrides },
    });
  }

  return (
    <div className="scene-preview-panel" aria-label="Scene preview">
      <div className="scene-nav-bar">
        <div>
          <h3>{title}</h3>
          <small>
            Scene {safeIndex + 1} of {scenes.length} · {sceneId}
            {previewBusy && " · Updating preview…"}
          </small>
        </div>
        <div className="scene-nav-controls">
          <button
            type="button"
            className="button secondary compact"
            disabled={safeIndex === 0}
            aria-label="Previous scene"
            onClick={() => setSceneIdx((i) => Math.max(0, i - 1))}
          >
            <ChevronLeft size={16} /> Previous
          </button>
          <select
            aria-label="Select scene to preview"
            value={safeIndex}
            onChange={(event) => setSceneIdx(Number(event.target.value))}
          >
            {scenes.map((sc, idx) => (
              <option key={sc.scene_number} value={idx}>
                Scene {sc.scene_number} — {sc.scene_title}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="button secondary compact"
            disabled={safeIndex >= scenes.length - 1}
            aria-label="Next scene"
            onClick={() => setSceneIdx((i) => Math.min(scenes.length - 1, i + 1))}
          >
            Next <ChevronRight size={16} />
          </button>
        </div>
      </div>

      <SceneStageMockup scene={scene} catalog={catalog} presentationSummary={plan.presentation_summary} />

      <div className="scene-override-controls">
        <label className="field">
          <span>Scene layout override ({sceneId})</span>
          <select
            aria-label={`Scene layout override for ${sceneId}`}
            value={sceneLayout.scene_overrides?.[sceneId] || ""}
            onChange={(event) => setLayoutOverride(event.target.value)}
          >
            <option value="">
              {sceneLayout.mode === "manual"
                ? `Use manual default (${sceneLayout.default_layout || "bullet_points"})`
                : `Automatic (${scene.layout_name})`}
            </option>
            {layoutOptions.map((opt) => (
              <option key={opt.layout_id} value={opt.layout_id}>{opt.name}</option>
            ))}
          </select>
        </label>
        {avatarEnabled && (
          <>
            <label className="field">
              <span>Scene avatar position</span>
              <select
                aria-label={`Avatar position for ${sceneId}`}
                value={avatarOverrides.position || ""}
                onChange={(event) => setAvatarOverride("position", event.target.value)}
              >
                <option value="">Global default ({settings?.avatar?.position || "right"})</option>
                {positions.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Scene avatar size</span>
              <select
                aria-label={`Avatar size for ${sceneId}`}
                value={avatarOverrides.size || ""}
                onChange={(event) => setAvatarOverride("size", event.target.value)}
              >
                <option value="">Global default ({settings?.avatar?.size || "medium"})</option>
                {sizes.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Scene gesture style</span>
              <select
                aria-label={`Gesture style for ${sceneId}`}
                value={avatarOverrides.gesture_style || ""}
                onChange={(event) => setAvatarOverride("gesture_style", event.target.value)}
              >
                <option value="">Global default ({settings?.avatar?.gesture_style || "natural"})</option>
                {gestures.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}
              </select>
            </label>
          </>
        )}
      </div>

      {scene.layout_fallback_notice && (
        <div className="notice warning">
          <TriangleAlert size={16} aria-hidden="true" />
          <div>{scene.layout_fallback_notice}</div>
        </div>
      )}

      <div className="scene-details-grid">
        <div>
          <strong>Scene title &amp; objective</strong>
          <p>{scene.scene_title} ({scene.scene_type} · {scene.part_indicator})</p>
          {scene.scene_objective && <p className="video-muted">{scene.scene_objective}</p>}
        </div>
        <div>
          <strong>Resolved layout &amp; voice</strong>
          <p>{scene.layout_name} ({scene.layout_mode})</p>
          {scene.voice_direction && <p className="video-muted">{scene.voice_direction}</p>}
        </div>
        <div>
          <strong>On-screen text</strong>
          <ul className="scene-compact-list">
            {(scene.on_screen_points || []).map((pt, idx) => <li key={idx}>{pt}</li>)}
          </ul>
          {scene.verbatim_limits?.length > 0 && (
            <p className="video-muted"><strong>Limits:</strong> {scene.verbatim_limits.join("; ")}</p>
          )}
          {scene.exceptions?.length > 0 && (
            <p className="video-muted"><strong>Exceptions:</strong> {scene.exceptions.join("; ")}</p>
          )}
        </div>
        <div>
          <strong>Spoken narration ({scene.narration_char_count} / {plan.max_scene_chars} chars)</strong>
          <p>{scene.spoken_narration}</p>
        </div>
        <div>
          <strong>Scene subtitles (external timing sync required)</strong>
          <ul className="scene-compact-list">
            {(scene.subtitle_segments || []).map((seg, idx) => <li key={idx}>{seg}</li>)}
          </ul>
        </div>
        <div>
          <strong>Avatar &amp; visual direction</strong>
          {scene.avatar_enabled ? (
            <>
              <p>{scene.avatar_name} · position={scene.avatar_position}, size={scene.avatar_size}, gesture={scene.gesture_style}</p>
              {scene.avatar_actions?.length > 0 && <p className="video-muted">Actions: {scene.avatar_actions.join(" → ")}</p>}
              {scene.lip_sync_instruction && <p className="video-muted">Lip-sync: {scene.lip_sync_instruction}</p>}
            </>
          ) : (
            <p>No-avatar mode (voiceover narration + SOP visuals only).</p>
          )}
          {scene.source_citations?.length > 0 && (
            <p className="video-muted"><strong>Sources:</strong> {scene.source_citations.join("; ")}</p>
          )}
        </div>
      </div>
    </div>
  );
}

function normalizePresentationSettings(pres, catalogDefaults = {}) {
  const src = pres || catalogDefaults || {};
  const defAv = catalogDefaults?.avatar || {};
  const defTt = catalogDefaults?.text_theme || {};
  const defTy = catalogDefaults?.typography || {};
  const defSl = catalogDefaults?.scene_layout || {};
  const av = src.avatar || {};
  const tt = src.text_theme || {};
  const ty = src.typography || {};
  const sl = src.scene_layout || {};

  const normalizedOverrides = {};
  for (const key of Object.keys(sl.scene_overrides || {}).sort()) {
    if (sl.scene_overrides[key]) normalizedOverrides[key] = sl.scene_overrides[key];
  }
  const normalizedAvatarOverrides = {};
  for (const key of Object.keys(sl.scene_avatar_overrides || {}).sort()) {
    const entry = sl.scene_avatar_overrides[key] || {};
    const clean = {
      position: entry.position || null,
      size: entry.size || null,
      gesture_style: entry.gesture_style || null,
    };
    if (clean.position || clean.size || clean.gesture_style) {
      normalizedAvatarOverrides[key] = clean;
    }
  }

  return {
    avatar: {
      avatar_id: av.avatar_id || defAv.avatar_id || "professional_female",
      position: av.position || defAv.position || "right",
      size: av.size || defAv.size || "medium",
      gesture_style: av.gesture_style || defAv.gesture_style || "natural",
      presenter_tone: av.presenter_tone || defAv.presenter_tone || "professional",
      speaking_speed: av.speaking_speed || null,
      pauses: av.pauses || null,
    },
    text_theme: {
      theme_id: tt.theme_id || defTt.theme_id || "corporate_blue",
    },
    typography: {
      heading_font: ty.heading_font || null,
      body_font: ty.body_font || null,
      font_size: ty.font_size || null,
      font_weight: ty.font_weight || defTy.font_weight || "regular",
      alignment: ty.alignment || defTy.alignment || "left",
      subtitle_style: ty.subtitle_style || defTy.subtitle_style || "highlighted",
    },
    scene_layout: {
      mode: sl.mode || defSl.mode || "automatic",
      default_layout: sl.default_layout || null,
      scene_overrides: normalizedOverrides,
      scene_avatar_overrides: normalizedAvatarOverrides,
    },
  };
}

export function VideoResultSection({
  result,
  catalog,
  presentationSettings,
  onChangePresentationSettings,
  narrationConfig,
  onRegenerate,
  regenerating,
  onUsePackage,
  onUseVoice,
  UseVoiceButtonComponent,
  TextArtifactsComponent,
}) {
  const { data } = result;
  const [livePlan, setLivePlan] = useState(data.video_script_plan);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [downloadBusy, setDownloadBusy] = useState("");
  const [actionError, setActionError] = useState("");
  const promptRef = useRef(null);
  const [copyStatus, setCopyStatus] = useState("");

  useEffect(() => {
    setLivePlan(data.video_script_plan);
    setActionError("");
    setCopyStatus("");
  }, [data]);

  const normalizedCompiledPres = normalizePresentationSettings(data.presentation_settings, catalog?.defaults);
  const normalizedCurrentPres = normalizePresentationSettings(presentationSettings, catalog?.defaults);
  const compiledPresKey = JSON.stringify(normalizedCompiledPres);
  const currentPresKey = JSON.stringify(normalizedCurrentPres);

  const compiledSignature = JSON.stringify({
    pres: normalizedCompiledPres,
    narration: result.compiledNarration ?? narrationConfig.narration,
    sceneChars: String(result.compiledSceneChars ?? narrationConfig.sceneChars),
  });
  const currentSignature = JSON.stringify({
    pres: normalizedCurrentPres,
    narration: narrationConfig.narration,
    sceneChars: String(narrationConfig.sceneChars),
  });
  const isOutdated = compiledSignature !== currentSignature;

  useEffect(() => {
    if (!data?.intermediate_package || !presentationSettings) return;
    if (compiledPresKey === currentPresKey) {
      setLivePlan(data.video_script_plan);
      setPreviewBusy(false);
      return;
    }
    let active = true;
    setPreviewBusy(true);
    previewVideoScenes({
      intermediate_package: data.intermediate_package,
      presentation_settings: presentationSettings,
      narration_mode: narrationConfig.narration,
      max_scene_chars: Number(narrationConfig.sceneChars) || 950,
      existing_video_script_plan: data.video_script_plan,
      compiled_presentation_settings_sha256: data.presentation_settings_sha256,
    })
      .then((res) => {
        if (active && res.video_script_plan) {
          setLivePlan(res.video_script_plan);
        }
      })
      .catch((err) => {
        if (active) setActionError(err.message);
      })
      .finally(() => {
        if (active) setPreviewBusy(false);
      });
    return () => { active = false; };
  }, [presentationSettings, data, narrationConfig.narration, narrationConfig.sceneChars]);

  const prompt = data.compiled_video_prompt_markdown;
  async function triggerDownload(artifact, fallbackName) {
    setDownloadBusy(artifact);
    setActionError("");
    try {
      await downloadVideoArtifact(
        artifact,
        {
          intermediate_package: data.intermediate_package,
          presentation_settings: presentationSettings,
          video_script_plan: data.video_script_plan,
          compiled_video_prompt_markdown: prompt,
          expected_settings_sha256: data.presentation_settings_sha256,
        },
        fallbackName,
      );
    } catch (err) {
      setActionError(err.message);
    } finally {
      setDownloadBusy("");
    }
  }

  return (
    <section className="card result-card" aria-label="Prompt result">
      <div className="result-heading">
        <header className="section-title">
          <h2>Generated prompt</h2>
          <p>{data.sop_id} · {livePlan?.total_scenes ?? data.total_scenes} scenes</p>
        </header>
        <div className="result-badges">
          {isOutdated && <span className="badge warning">Outdated — regenerate required</span>}
          {data.watermark_banner && <span className="badge warning">{data.watermark_banner}</span>}
        </div>
      </div>

      <div className="result-facts">
        <span>Traceability <strong>{data.traceability_passed ? "Passed" : "Review required"}</strong></span>
        {data.grounding_report && <span>Source verification <strong>{data.grounding_report.status}</strong></span>}
        <span>Avatar <strong>{livePlan?.presentation_summary?.avatar_name || "Default"}</strong></span>
        <span>Theme <strong>{livePlan?.presentation_summary?.text_theme?.theme_name || "Default"}</strong></span>
      </div>

      {isOutdated && (
        <div className="notice warning" role="status">
          <TriangleAlert size={17} aria-hidden="true" />
          <div>
            <strong>Previously generated video prompt is outdated</strong>
            <div>Presentation or narration settings changed. Regenerate the Colossyan prompt before downloading or using it as final.</div>
            <div className="outdated-actions">
              <button type="button" className="button primary compact" disabled={regenerating} onClick={onRegenerate}>
                {regenerating ? <><LoaderCircle size={15} className="spin" /> Regenerating…</> : <><RefreshCw size={15} /> Regenerate Colossyan prompt</>}
              </button>
            </div>
          </div>
        </div>
      )}

      {actionError && (
        <div className="notice error" role="alert">
          <TriangleAlert size={17} aria-hidden="true" />
          <div>{actionError}</div>
        </div>
      )}

      <div className="download-actions">
        <button
          type="button"
          className="button primary"
          disabled={isOutdated || Boolean(downloadBusy)}
          onClick={() => triggerDownload("markdown", `${data.sop_id}_COLOSSYAN_VIDEO_PROMPT.md`)}
        >
          <ArrowDownToLine size={17} /> {downloadBusy === "markdown" ? "Preparing…" : "Download prompt"}
        </button>
        <button
          type="button"
          className="button secondary"
          disabled={isOutdated || Boolean(downloadBusy)}
          onClick={() => triggerDownload("scene-json", `${data.sop_id}_VIDEO_SCENES.json`)}
        >
          <ArrowDownToLine size={17} /> {downloadBusy === "scene-json" ? "Preparing…" : "Download Scene JSON"}
        </button>
        <button
          type="button"
          className="button secondary"
          disabled={isOutdated || Boolean(downloadBusy)}
          onClick={() => triggerDownload("subtitles", `${data.sop_id}_UNTIMED_SUBTITLES.txt`)}
        >
          <ArrowDownToLine size={17} /> {downloadBusy === "subtitles" ? "Preparing…" : "Download Subtitles"}
        </button>
        <button type="button" className="button secondary" onClick={() => onUsePackage(data.intermediate_package)}>
          <ClipboardCheck size={17} /> Use for assessment
        </button>
        {data.traceability_passed && (
          <UseVoiceButtonComponent packageData={data.intermediate_package} onUseVoice={onUseVoice} />
        )}
      </div>

      <details className="result-details" open>
        <summary>Final Colossyan Video Prompt preview</summary>
        <label className="field prompt-preview">Colossyan prompt Markdown
          <textarea ref={promptRef} readOnly spellCheck={false} value={prompt} />
        </label>
      </details>

      <ScenePreviewNavigator
        plan={livePlan}
        catalog={catalog}
        settings={presentationSettings}
        onChangeSettings={onChangePresentationSettings}
        previewBusy={previewBusy}
      />

      <TextArtifactsComponent
        artifacts={{
          "Prompt Markdown": prompt,
          "Intermediate JSON": data.intermediate_package,
          "Video scene plan": livePlan || data.video_script_plan,
          "Untimed subtitles": livePlan?.untimed_subtitles_text || data.untimed_subtitles_text,
          "Source grounding report": data.grounding_report,
        }}
      />

      <div className="copy-row">
        <button
          type="button"
          className="text-button"
          disabled={isOutdated}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(prompt);
              setCopyStatus("Prompt copied.");
            } catch {
              promptRef.current?.closest("details")?.setAttribute("open", "");
              promptRef.current?.focus();
              promptRef.current?.select();
              setCopyStatus("Prompt selected. Use your keyboard?s Copy command.");
            }
          }}
        >
          Copy prompt
        </button>
        <span role="status">{copyStatus}</span>
      </div>
    </section>
  );
}
