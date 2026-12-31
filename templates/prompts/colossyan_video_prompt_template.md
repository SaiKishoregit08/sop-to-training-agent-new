# COLOSSYAN_VIDEO_PROMPT — Deterministic Scene Generation Specification

## 1. Video Settings & GxP Guardrails

- **SOP ID:** `{{SOP_ID}}`
- **Video Title:** `{{SOP_TITLE}}`
- **SOP Title:** `{{SOP_TITLE}}`
- **Version:** `{{SOP_VERSION}}`
- **Effective Date:** `{{EFFECTIVE_DATE}}`
- **Department:** `{{DEPARTMENT}}`
- **Category:** `{{SUBCATEGORY_NAME}}`
- **Approval Status:** `{{APPROVAL_STATUS}}`
- **Watermark Rule:** {{WATERMARK_RULE}}
- **Maximum Spoken Narration:** {{MAX_SCENE_CHARS}} characters per scene.
- **Pronunciation Guide:**
{{PRONUNCIATION_GUIDE}}

### Avatar & Presenter Configuration
{{AVATAR_INSTRUCTIONS}}

### Voice & Narration Configuration
{{VOICE_INSTRUCTIONS}}

### Text Theme, Typography & Layout Configuration
{{THEME_AND_TYPOGRAPHY_INSTRUCTIONS}}

### Lip-Sync & Subtitle Configuration
{{LIP_SYNC_AND_SUBTITLE_INSTRUCTIONS}}

### Consistency & Grounding Rules
{{FINAL_CONSISTENCY_INSTRUCTIONS}}

Generate exactly `{{TOTAL_SCENES}}` scenes matching Section 2. Do NOT add filler intro/outro scenes, stock B-roll, or quizzes. Use only the validated SOP content below. Do not invent facts, steps, roles, equipment, records, logbooks, or exceptions. Preserve every supplied limit, tolerance, duration, frequency, condition, and exception verbatim in the scene text. Do not add learner questions, quizzes, polls, reflection prompts, or assessment content. Do not expose internal tracking IDs. Keep spoken narration within the stated character budget. Display the exact source section and page citation in the footer of every scene that has a source citation. For a title scene with no section/page citation, do not invent one.

Keep on-screen points scannable and readable without duplicating information across multiple layouts. Use only the listed visual asset descriptions; do not request generic stock footage or unsupported equipment demonstrations. Keep all exact limits and exceptions visible on screen as well as in narration when they fit the narration. Ensure text and presenter never overlap. The watermark rule is mandatory for every scene.

## 2. Scene-by-Scene Script & Visual Plan

<!-- BEGIN_VIDEO_SCENES_LOOP -->
### Scene {{SCENE_NUMBER}} — {{SCENE_TITLE}}
- **Scene Type:** {{SCENE_TYPE}}
- **Part Indicator:** {{PART_INDICATOR}}
- **Scene Objective:** {{SCENE_OBJECTIVE}}
- **Scene Layout:** {{SCENE_LAYOUT}}
- **Visual Theme & Typography:** {{SCENE_THEME_AND_TYPOGRAPHY}}
- **Avatar & Visual Layout:** {{AVATAR_AND_LAYOUT}}
{{SCENE_AVATAR_BLOCK}}
- **Visual Description:** {{VISUAL_DESCRIPTION}}
- **Visual Assets:**
{{VISUAL_ASSET_REFS}}
- **On-Screen Text:**
{{ON_SCREEN_POINTS}}
- **Verbatim Limits:**
{{VERBATIM_LIMITS}}
- **Exceptions:**
{{EXCEPTIONS}}
- **Voice Direction:** {{VOICE_DIRECTION}}
- **Spoken Narration:**
{{SPOKEN_NARRATION}}
- **Subtitle Timing & Style:** {{SUBTITLE_TIMING_NOTE}}
- **Subtitles:**
{{SUBTITLE_SEGMENTS}}
- **Scene Transition:** {{SCENE_TRANSITION}}
- **Source Citation Footer:** {{SOURCE_CITATIONS}}
- **Watermark:** {{SCENE_WATERMARK}}
<!-- END_VIDEO_SCENES_LOOP -->
