# Page selection and chapter suggestion for PowerPoint prompts

Version 1.0, 31 December 2026.

## What it does

On the **Generate training** page, with an SOP PDF and the output **PowerPoint prompt**, the workbench reads the SOP as
soon as it is chosen and shows an optional card, **Pages and chapters**.

- **Suggestion.** The card proposes a split into chapters, one presentation for each. "Create a prompt for each chapter" returns one prompt per chapter, each with its own download, plus one ZIP with all of them.
- **Choose pages.** The card lists every page with the sections on it. "Create prompt from pages ..." returns one prompt that contains only the statements on the chosen pages.
- **Otherwise nothing changes.** "Generate PowerPoint prompt" works exactly as before and creates one prompt from the whole SOP.

## How the suggestion is made

The suggestion comes from the headings of the SOP. No AI model is called for it, it costs nothing, and nothing is saved.
Purpose, scope, definitions and responsibilities form the first chapter. Safety sections form their own chapter. Each
procedure section is a chapter, and a long procedure is divided at its subsections. Deviations and records form the last
chapter. Forms and reference lists stay with the chapter before them. A section with fewer than three lines joins its
neighbour, so a short SOP gets no suggestion.

## What is guaranteed

- The SOP is extracted and checked once, exactly as the standard prompt route does it. Approval, grounding and traceability checks apply unchanged, and an unapproved SOP is refused.
- In a chapter split every statement goes into exactly one chapter, by its cited section and otherwise by its page.
- With chosen pages a statement is kept complete when any part of it stands on a chosen page. Citations keep the original page numbers.
- Each prompt starts with one line that states its scope. A chapter prompt asks for a separate presentation named after the chapter.
- If chosen pages leave out safety statements, the result says how many.
- The prompt settings on the page (prompt mode, vendor, summarization, branding) apply to every part.

## Limits

- Prompts by page or chapter are not saved on the server. Download them from the result.
- A chapter that holds only a reference list or a form can fail the traceability check. It is then reported as not created, and the other chapters are still returned.
- The suggestion follows the SOP's own headings. It is not a judgement about teaching quality, and the user can use page selection instead.

## Technical reference

| Item | Location |
|---|---|
| Outline, chapter rule and filters | `src/first_stage/scope.py` |
| Routes `POST /workbench/prompt-scope/outline` and `/prompts` | `src/api/prompt_scope.py` |
| Page controls and result view | `ScopeOptions`, `ScopedResult` in `frontend/src/main.jsx` |
| Tests | `tests/test_prompt_scope.py` (17), `frontend/tests/scope.spec.js` (3) |
