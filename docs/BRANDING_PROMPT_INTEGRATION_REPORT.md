# SCRUM-841 PowerPoint prompt branding

## Integration

The workbench builds its PowerPoint prompt from a validated Intermediate JSON package and an approved slide plan. The shared prompt pipeline creates an internal audit Markdown document first and runs the existing traceability gate. It then renders the external Markdown and submits it to the existing external validation and instructional content checks.

Branding adds an opt-in settings snapshot at the external rendering step. The compiler fills one optional marker after **Visual Design Direction** and before **Slide-by-Slide Generation Plan**. The internal audit render resolves the marker to an empty value. The external validator receives the complete final Markdown. The same response field supplies the prompt preview, clipboard, Markdown download, disk save, raw Markdown endpoint, and external PowerPoint adapter.

Branding works from validated settings and available document metadata. The builder makes zero model calls. The existing slide plan controls the slide count, sequence, titles, and layouts. Requirements, source citations, safety distinctions, watermarks, and approval controls take precedence over every branding preference.

## Workbench settings

Open **Settings** and enter a configuration name. Configure the company identity, optional logo, colours, typography, template, layout preference, header, and footer. The illustrative 16:9 preview includes cover, content, process flow, technical table, and warning examples. **Preview branding instructions** uses the backend builder to display the generated Markdown and warnings.

Use **Save changes** to create or update a profile. **Save as new configuration** uses the current draft. **Duplicate configuration** copies the saved profile. Use **Load configuration** to edit an existing profile. **Restore application defaults** clears the default selection and disables automatic branding while keeping saved profiles available.

To apply a profile automatically, use **Set as default** and turn on **Apply branding settings to PowerPoint prompts**. On **Generate training**, choose **PowerPoint prompt** or **External PowerPoint service**. The branding controls allow a per-run profile selection and preview. For an Intermediate JSON upload, the preview can resolve metadata from the package. For a new PDF upload, the preview describes metadata placement and resolves the actual values after normal extraction and validation.

Saved profiles use a server-local SQLite database at `output/branding/settings.sqlite3`. The current workbench has no account system. An HTTP-only workspace cookie scopes settings and logo access to the browser profile that created them. Settings persist across refreshes and restarts when the cookie and database are retained. Different browser profiles have independent settings. A request resolves one immutable profile and logo snapshot. Updates and deletions use optimistic versions to detect stale edits.

Existing API clients can submit their usual PDF form or Intermediate JSON body. Clients using branding establish the browser scope with `GET /api/v1/branding/workspace` and pass `apply_branding=true` with an optional `branding_profile_id` on the existing prompt route. An explicit profile must exist in that workspace. A request without an explicit profile can use that workspace's enabled default. Requests without opt-in keep the original compilation behavior.

## Logo assets and compatibility

The upload accepts verified, static PNG, JPEG, and WebP files up to 4 MB, 4096 pixels per side, and 12 megapixels. Assets receive a stable download filename based on the decoded format and are stored as private SQLite blobs. Profile edits point to immutable uploads so downloads continue to match the generated prompt after a profile is edited or deleted.

When a logo applies, use **Download logo** or **Download prompt package** from the result. The package contains the exact Markdown and logo. Attach both files to the external generator. The logo instruction applies only when the file is supplied and can fit without obstructing mandatory content.

The configured external API accepts Markdown and existing SOP visual references. Its adapter offers no authorized logo attachment mechanism. It receives the same complete prompt with the conditional logo instruction and keeps `fetch_images=false`. The result explains the manual attachment option.

Colour warnings identify preferences omitted for poor contrast or conflicts with reserved safety colours. Footer branding uses its own area so mandatory citations keep their dedicated footer. SOP metadata labels use permitted cover controls. A requested total slide count in display text is omitted with a warning. Optional headers make room for required review watermarks.

## Comparison evidence

The pre-implementation baseline was captured before modifying the compiler. Each case in [the evidence directory](../output/branding-prompt-validation/) includes the original Markdown, branded Markdown, exact inserted section, unified diff, saved profile, validation records, and a ZIP with the branded prompt and a synthetic logo.

| Fixture | Slides | Profile and template | Validation |
| --- | ---: | --- | --- |
| SOP-ENG-047 | 20 | Sciagen Engineering, Professional Training | Exact single insertion |
| SOP-WH-082 | 22 | Warehouse Operations, Corporate | Exact single insertion |
| Approved material template fixture | 8 | Materials Quality, Minimal | Exact single insertion |
| Synthetic maintenance template fixture | 8 | Demonstration Lab, Modern | Exact single insertion |
| 180-page synthetic fixture | 187 | Technical Training, Existing Default | Exact single insertion |

Each unbranded compilation matched its captured baseline byte for byte. Removing Section 2A and its following blank line restored that baseline byte for byte. The validated slide plan and Section 3 matched in every comparison. The traceability and instructional content gates passed for all five branded cases.

## Regression results

The pre-implementation regression run passed 42 prompt engine, pagination, traceability, and API tests. The full backend run passed 1,012 tests. The final focused run passed 120 tests, including the additional branding input and workspace isolation checks. The final Playwright run passed all 25 branding, workbench, and voice tests. The production build and Git whitespace check passed. See [the test record](../output/branding-prompt-validation/07_REGRESSION_TEST_RESULTS.txt) for the complete runs.
