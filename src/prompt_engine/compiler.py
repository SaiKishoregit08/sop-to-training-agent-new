"""Deterministic compiler rendering POWERPOINT_TRAINING_PROMPT.md from validated JSON."""

import re
from pathlib import Path

from typing import Any

from src.core.instructional_evidence import AnnexureFormSpec
from src.core.numerical_semantics import format_labeled_quantities
from src.core.schemas import (
    AnnexureItem,
    IntermediateJSONPackage,
    RequirementItem,
    SourceCitation,
)
from src.prompt_engine.paginator import (
    AnnexureSlide,
    ModuleSlide,
    SlidePlan,
    _parse_table_fields,
)

DEFAULT_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2] / "templates" / "prompts" / "ppt_prompt_template.md"
)

_MODULE_LOOP_RE = re.compile(
    r"<!--\s*BEGIN_MODULE_SLIDES_LOOP\s*-->(.*?)<!--\s*END_MODULE_SLIDES_LOOP\s*-->",
    flags=re.DOTALL,
)
_ANNEXURE_LOOP_RE = re.compile(
    r"<!--\s*BEGIN_ANNEXURE_SLIDES_LOOP\s*-->(.*?)<!--\s*END_ANNEXURE_SLIDES_LOOP\s*-->",
    flags=re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"\s*<!--.*?-->", flags=re.DOTALL)
_UNREPLACED_TOKEN_RE = re.compile(r"\{\{[^{}]+\}\}")
_GUARDRAIL_4_RE = re.compile(r"^4\.\s+\*\*Watermark Enforcement:\*\*.*$", flags=re.MULTILINE)


def format_page_citation(source: SourceCitation) -> str:
    """Format a 1-based SourceCitation page or page range consistently."""
    if source.page_end is None or source.page_end == source.page:
        return f"p. {source.page}"
    return f"p. {source.page}-{source.page_end}"


def _replace_tokens(template_text: str, mapping: dict[str, str]) -> str:
    """Apply exact placeholder substitutions to a template string."""
    result = template_text
    for key, value in mapping.items():
        result = result.replace(f"{{{{{key}}}}}", value)
    return result


def _format_requirement_block(
    requirements: list[RequirementItem],
    *,
    include_internal_traceability: bool = True,
) -> str:
    """Render slide content, optionally retaining internal audit identifiers."""
    lines: list[str] = []
    for req in requirements:
        limits_text = "; ".join(req.verbatim_limits) if req.verbatim_limits else "None"
        exceptions_text = "; ".join(req.exceptions) if req.exceptions else "None"
        if include_internal_traceability:
            citation = f"[{req.req_id} | {req.source.section} | {format_page_citation(req.source)}]"
            lines.extend(
                [
                    f"- **Internal audit metadata (do not render):** `req_id={req.req_id}` *(Group: {req.group_label} | Layout: {req.presentation})*",
                    f"  - **Requirement:** {req.statement}",
                    f"  - **Verbatim Limits:** {limits_text}",
                    f"  - **Exceptions:** {exceptions_text}",
                    f"  - **Internal source-traceability metadata (do not render with req_id):** `{citation}` *(show only source section/page citation on the slide)*",
                ]
            )
        else:
            source_citation = f"{req.source.section} | {format_page_citation(req.source)}"
            lines.extend(
                [
                    f"- **Group:** {req.group_label} | **Layout:** {req.presentation}",
                    f"  - **Requirement:** {req.statement}",
                    f"  - **Verbatim Limits:** {limits_text}",
                    f"  - **Exceptions:** {exceptions_text}",
                    f"  - **Source citation:** {source_citation}",
                ]
            )
    return "\n".join(lines)


def format_markdown_requirement_table(slide: ModuleSlide) -> str | None:
    """Return the table body, or None when this slide must use requirement bullets."""
    if slide.slide_archetype != "data_table" or not slide.requirements:
        return None
    if slide.teaching_points:
        table_tps = [tp for tp in slide.teaching_points if tp.is_table_row]
        if not table_tps:
            return None
        parsed = [_parse_table_fields(" ".join(tp.training_text)) for tp in table_tps]
        citations = ["; ".join(tp.source_citations) for tp in table_tps]
    else:
        table_reqs = (
            [req for req in slide.requirements if _parse_table_fields(req.statement)]
            if slide.layout_directive
            else slide.requirements
        )
        if not table_reqs:
            return None
        parsed = [_parse_table_fields(req.statement) for req in table_reqs]
        citations = [f"{req.source.section} | {format_page_citation(req.source)}" for req in table_reqs]

    headers = [header for header, _ in parsed[0]]
    if not headers or len(set(headers)) != len(headers):
        return None
    if any(
        len(fields) != len(headers)
        or {header for header, _ in fields} != set(headers)
        or any("\n" in cell or "\r" in cell for pair in fields for cell in pair)
        for fields in parsed
    ):
        return None

    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", r"\|") for cell in cells) + " |"

    lines = [row([*headers, "Source"]), row(["---"] * (len(headers) + 1))]
    for citation, fields in zip(citations, parsed):
        values = dict(fields)
        if "\n" in citation or "\r" in citation:
            return None
        lines.append(row([*(values[header] for header in headers), citation]))
    return "\n".join(lines)


def _append_non_empty_notes(
    lines: list[str],
    req: RequirementItem,
    citation: str,
    *,
    indent: str = "  ",
) -> None:
    """Append semantically labeled quantities and exceptions only when populated, plus source citation."""
    if req.verbatim_limits:
        for lbl, joined in format_labeled_quantities(
            req.verbatim_limits, req.statement, group_label=req.group_label, section=req.source.section
        ):
            lines.append(f"{indent}- **{lbl}:** {joined}")
    if req.exceptions:
        lines.append(f"{indent}- **Exceptions:** {'; '.join(req.exceptions)}")
    lines.append(f"{indent}- **Source citation:** {citation}")


def _render_simple_table(
    headers: list[str],
    rows: list[tuple[RequirementItem, list[str]]],
) -> str | None:
    """Render a plain Markdown table while keeping all non-citation cells verbatim and single-line."""
    if not rows:
        return None
    for _, cells in rows:
        if len(cells) != len(headers):
            return None
        if any("\n" in cell or "\r" in cell for cell in cells):
            return None
        # Keep non-citation cells free of raw pipes so verbatim substring checks remain exact.
        if any("|" in cell for cell in cells[:-1]):
            return None

    def format_cell(idx: int, cell: str) -> str:
        return cell.replace("|", r"\|") if idx == len(headers) - 1 else cell

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
        *(
            "| " + " | ".join(format_cell(i, c) for i, c in enumerate(cells)) + " |"
            for _, cells in rows
        ),
    ]
    limits = dict.fromkeys(
        value
        for req, _ in rows
        for value in req.verbatim_limits
        if value.strip()
    )
    exceptions = dict.fromkeys(
        value
        for req, _ in rows
        for value in req.exceptions
        if value.strip()
    )
    out = ["", "\n".join(lines), ""]
    if limits:
        ctx_all = " ".join(req.statement for req, _ in rows)
        sec_all = " ".join(dict.fromkeys(req.source.section for req, _ in rows))
        for lbl, joined in format_labeled_quantities(list(limits), ctx_all, section=sec_all):
            out.append(f"- **{lbl}:** {joined}")
    if exceptions:
        out.append("- **Exceptions:** " + "; ".join(exceptions))
    return "\n".join(out)


def _format_structured_training_block(slide: ModuleSlide) -> str:
    """Render clean, layout-consistent external slide content for training arrangement slides."""
    requirements = slide.requirements
    if slide.slide_archetype == "data_table":
        table = format_markdown_requirement_table(slide)
        if table is not None:
            lines: list[str] = []
            prose_reqs = [req for req in requirements if not _parse_table_fields(req.statement)]
            table_reqs = [req for req in requirements if _parse_table_fields(req.statement)]
            for req in prose_reqs:
                citation = f"{req.source.section} | {format_page_citation(req.source)}"
                lines.append(f"- **Governing Requirement ({req.group_label}):** {req.statement}")
                _append_non_empty_notes(lines, req, citation)
            if lines:
                lines.append("")
            lines.extend([table, ""])
            limits = dict.fromkeys(
                value for req in table_reqs for value in req.verbatim_limits if value.strip()
            )
            exceptions = dict.fromkeys(
                value for req in table_reqs for value in req.exceptions if value.strip()
            )
            if limits:
                lines.append("- **Verbatim Limits:** " + "; ".join(limits))
            if exceptions:
                lines.append("- **Exceptions:** " + "; ".join(exceptions))
            return "\n".join(lines).strip()

    if slide.slide_kind == "purpose_scope" or slide.slide_archetype == "two_column_scope":
        left_items: list[RequirementItem] = []
        right_items: list[RequirementItem] = []
        for req in requirements:
            combined = f"{req.source.section} {req.group_label}".lower()
            if "scope" in combined or "applicab" in combined:
                right_items.append(req)
            elif "purpose" in combined or "objective" in combined:
                left_items.append(req)
            else:
                (right_items if left_items else left_items).append(req)
        if not left_items and len(right_items) > 1:
            left_items.append(right_items.pop(0))
        elif not right_items and len(left_items) > 1:
            right_items.append(left_items.pop())

        lines = [""]
        if left_items:
            lines.append("**Left Column — Purpose & Objectives**")
            for req in left_items:
                citation = f"{req.source.section} | {format_page_citation(req.source)}"
                lines.append(f"- **{req.group_label}:** {req.statement}")
                if req.verbatim_limits:
                    lines.append(f"  - **Verbatim Limits:** {'; '.join(req.verbatim_limits)}")
                if req.exceptions:
                    lines.append(f"  - **Explicit Exclusions:** {'; '.join(req.exceptions)}")
                lines.append(f"  - **Source citation:** {citation}")
        if right_items:
            if lines:
                lines.append("")
            lines.append("**Right Column — Scope & Exclusions**")
            for req in right_items:
                citation = f"{req.source.section} | {format_page_citation(req.source)}"
                lines.append(f"- **{req.group_label}:** {req.statement}")
                if req.verbatim_limits:
                    lines.append(f"  - **Verbatim Limits:** {'; '.join(req.verbatim_limits)}")
                if req.exceptions:
                    lines.append(f"  - **Explicit Exclusions:** {'; '.join(req.exceptions)}")
                lines.append(f"  - **Source citation:** {citation}")
        return "\n".join(lines)

    if slide.slide_kind == "roles" or slide.slide_archetype == "role_grid":
        rows = [
            (
                req,
                [
                    req.group_label,
                    req.statement,
                    f"{req.source.section} | {format_page_citation(req.source)}",
                ],
            )
            for req in requirements
        ]
        rendered_table = _render_simple_table(["Role", "Responsibilities", "Source"], rows)
        if rendered_table is not None:
            return rendered_table

    if slide.slide_kind == "definitions":
        rows = [
            (
                req,
                [
                    req.group_label,
                    req.statement,
                    f"{req.source.section} | {format_page_citation(req.source)}",
                ],
            )
            for req in requirements
        ]
        rendered_table = _render_simple_table(["Term / Topic", "Definition", "Source"], rows)
        if rendered_table is not None:
            return rendered_table

    if slide.slide_kind == "documentation_records":
        rows = [
            (
                req,
                [
                    req.group_label,
                    req.statement,
                    f"{req.source.section} | {format_page_citation(req.source)}",
                ],
            )
            for req in requirements
        ]
        rendered_table = _render_simple_table(["Record / Control", "Requirement", "Source"], rows)
        if rendered_table is not None:
            return rendered_table

    lines = []
    for index, req in enumerate(requirements, start=1):
        citation = f"{req.source.section} | {format_page_citation(req.source)}"
        if slide.slide_archetype == "numbered_steps":
            lines.append(f"{index}. **{req.group_label}:** {req.statement}")
            _append_non_empty_notes(lines, req, citation, indent="   ")
        elif slide.slide_archetype == "warning_plus_controls":
            lines.append(f"- **WARNING — {req.group_label}:** {req.statement}")
            _append_non_empty_notes(lines, req, citation)
        elif slide.slide_kind == "pre_checks":
            lines.append(f"- [ ] **{req.group_label}:** {req.statement}")
            _append_non_empty_notes(lines, req, citation)
        elif slide.slide_archetype == "escalation_cards":
            lines.append(f"- **Trigger / Action ({req.group_label}):** {req.statement}")
            _append_non_empty_notes(lines, req, citation)
        else:
            lines.append(f"- **{req.group_label}:** {req.statement}")
            _append_non_empty_notes(lines, req, citation)
    return "\n".join(lines)


def _render_tp_simple_table(
    headers: list[str],
    teaching_points: list[Any],
    *,
    join_sep: str = " ",
) -> str | None:
    """Render a concise Markdown table from finalized TeachingPoints if cell text stays unescaped."""
    if not teaching_points:
        return None
    rows: list[tuple[Any, list[str]]] = []
    for tp in teaching_points:
        citation = "; ".join(tp.source_citations)
        body = join_sep.join(tp.training_text)
        cells = [tp.group_label, body, citation]
        if len(cells) != len(headers) or any("\n" in c or "\r" in c for c in cells) or any(
            "|" in c for c in cells[:-1]
        ):
            return None
        rows.append((tp, cells))

    def fmt(idx: int, cell: str) -> str:
        return cell.replace("|", r"\|") if idx == len(headers) - 1 else cell

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
        *(
            "| " + " | ".join(fmt(i, c) for i, c in enumerate(cells)) + " |"
            for _, cells in rows
        ),
    ]
    limits = dict.fromkeys(v for tp, _ in rows for v in tp.verbatim_limits if v.strip())
    exceptions = dict.fromkeys(v for tp, _ in rows for v in tp.exceptions if v.strip())
    out = ["", "\n".join(lines), ""]
    if limits:
        ctx_all = " ".join(" ".join(tp.training_text) for tp, _ in rows)
        sec_all = " ".join(dict.fromkeys(tp.section_name for tp, _ in rows))
        for lbl, joined in format_labeled_quantities(list(limits), ctx_all, section=sec_all):
            out.append(f"- **{lbl}:** {joined}")
    if exceptions:
        out.append("- **Exceptions:** " + "; ".join(exceptions))
    return "\n".join(out)


def _append_tp_points_and_citation(
    lines: list[str],
    tp: Any,
    heading: str,
    *,
    indent: str = "  ",
) -> None:
    """Render 1+ concise training bullets cleanly under a scannable heading."""
    citation = "; ".join(tp.source_citations)
    if len(tp.training_text) == 1:
        lines.append(f"{heading} {tp.training_text[0]}")
    else:
        lines.append(heading)
        for point in tp.training_text:
            lines.append(f"{indent}- {point}")
    if tp.verbatim_limits:
        # Surface limits explicitly if not already verbatim in concise text or for emphasis.
        missing_emph = [
            lim for lim in tp.verbatim_limits
            if lim.strip() and lim not in " ".join(tp.training_text)
        ]
        if missing_emph:
            lines.append(f"{indent}- **Verbatim Limits:** {'; '.join(missing_emph)}")
    if tp.exceptions:
        missing_exc = [
            exc for exc in tp.exceptions
            if not _exclusion_already_rendered(exc, tp.training_text)
        ]
        if missing_exc:
            lines.append(f"{indent}- **Exceptions:** {'; '.join(missing_exc)}")
    lines.append(f"{indent}- **Source citation:** {citation}")


def _exclusion_already_rendered(exc: str, training_lines: list[str]) -> bool:
    """Return True only if an explicit exclusion (minus standard preamble) is already rendered verbatim."""
    joined = re.sub(r"\s+", " ", " ".join(training_lines).casefold())
    exc_norm = re.sub(r"\s+", " ", exc.casefold()).strip()
    if exc_norm and exc_norm in joined:
        return True
    core = re.sub(
        r"^(?:this\s+(?:sop|procedure|document)\s+does\s+not\s+(?:govern|cover|apply\s+to)|excludes?:)\s*",
        "",
        exc_norm,
    ).strip().rstrip(".")
    return bool(
        core
        and core in joined
        and any(
            ln.lstrip("- ").casefold().startswith(("excludes:", "this procedure does not", "this sop does not"))
            for ln in training_lines
        )
    )


def _format_phase2_teaching_block(slide: ModuleSlide) -> str:
    """Render finalized Phase 2 TeachingPoints using the slide's unified visual layout."""
    tps = slide.teaching_points
    if slide.slide_archetype == "data_table":
        table = format_markdown_requirement_table(slide)
        if table is not None:
            lines: list[str] = []
            prose_tps = [tp for tp in tps if not tp.is_table_row]
            table_tps = [tp for tp in tps if tp.is_table_row]
            for tp in prose_tps:
                _append_tp_points_and_citation(
                    lines,
                    tp,
                    f"- **Governing Control ({tp.group_label}):**",
                )
            if lines:
                lines.append("")
            lines.extend([table, ""])
            limits = dict.fromkeys(v for tp in table_tps for v in tp.verbatim_limits if v.strip())
            exceptions = dict.fromkeys(v for tp in table_tps for v in tp.exceptions if v.strip())
            if limits:
                ctx_all = " ".join(" ".join(tp.training_text) for tp in table_tps)
                sec_all = " ".join(dict.fromkeys(tp.section_name for tp in table_tps))
                for lbl, joined in format_labeled_quantities(list(limits), ctx_all, section=sec_all):
                    lines.append(f"- **{lbl}:** {joined}")
            if exceptions:
                lines.append("- **Exceptions:** " + "; ".join(exceptions))
            return "\n".join(lines).strip()

    if slide.slide_kind == "purpose_scope" or slide.slide_archetype == "two_column_scope":
        left_tps: list[Any] = []
        right_tps: list[Any] = []
        for tp in tps:
            combined = f"{tp.section_name} {tp.group_label}".lower()
            if "scope" in combined or "applicab" in combined:
                right_tps.append(tp)
            elif "purpose" in combined or "objective" in combined:
                left_tps.append(tp)
            else:
                (right_tps if left_tps else left_tps).append(tp)
        if not left_tps and len(right_tps) > 1:
            left_tps.append(right_tps.pop(0))
        elif not right_tps and len(left_tps) > 1:
            right_tps.append(left_tps.pop())

        lines = [""]
        if left_tps:
            lines.append("**Left Column — Purpose & Objectives**")
            for tp in left_tps:
                for line in tp.training_text:
                    lines.append(f"- {line}")
                if tp.exceptions:
                    missing_exc = [
                        exc for exc in tp.exceptions
                        if not _exclusion_already_rendered(exc, tp.training_text)
                    ]
                    if missing_exc:
                        lines.append(f"  - **Explicit Exclusions:** {'; '.join(missing_exc)}")
                lines.append(f"  - **Source citation:** {'; '.join(tp.source_citations)}")
        if right_tps:
            if len(lines) > 1:
                lines.append("")
            lines.append("**Right Column — Scope & Exclusions**")
            for tp in right_tps:
                for line in tp.training_text:
                    lines.append(f"- {line}")
                if tp.exceptions:
                    missing_exc = [
                        exc for exc in tp.exceptions
                        if not _exclusion_already_rendered(exc, tp.training_text)
                    ]
                    if missing_exc:
                        lines.append(f"  - **Explicit Exclusions:** {'; '.join(missing_exc)}")
                lines.append(f"  - **Source citation:** {'; '.join(tp.source_citations)}")
        return "\n".join(lines)

    if slide.slide_kind == "roles" or slide.slide_archetype == "role_grid":
        tbl = _render_tp_simple_table(["Role", "Key Responsibilities", "Source"], tps, join_sep="; ")
        if tbl is not None:
            return tbl

    if slide.slide_kind == "definitions":
        tbl = _render_tp_simple_table(["Term / Topic", "Key Meaning", "Source"], tps)
        if tbl is not None:
            return tbl

    if slide.slide_kind == "documentation_records":
        tbl = _render_tp_simple_table(["Record / Control", "Mandatory Action & Timing", "Source"], tps)
        if tbl is not None:
            return tbl

    lines = []
    for index, tp in enumerate(tps, start=1):
        if slide.slide_archetype == "numbered_steps":
            _append_tp_points_and_citation(lines, tp, f"{index}. **{tp.group_label}:**", indent="   ")
        elif slide.slide_archetype == "warning_plus_controls":
            _append_tp_points_and_citation(lines, tp, f"- **WARNING — {tp.group_label}:**")
        elif slide.slide_kind == "pre_checks":
            _append_tp_points_and_citation(lines, tp, f"- [ ] **{tp.group_label}:**")
        elif slide.slide_archetype == "escalation_cards":
            _append_tp_points_and_citation(lines, tp, f"- **Trigger & Response ({tp.group_label}):**")
        else:
            _append_tp_points_and_citation(lines, tp, f"- **{tp.group_label}:**")
    return "\n".join(lines)


def _format_external_archetype_block(slide: ModuleSlide) -> str:
    """Render complete external requirement content using the slide archetype."""
    if slide.teaching_points:
        return _format_phase2_teaching_block(slide)
    if slide.layout_directive:
        return _format_structured_training_block(slide)

    requirements = slide.requirements
    if slide.slide_archetype == "data_table":
        table = format_markdown_requirement_table(slide)
        if table is not None:
            lines = ["", table, ""]
            limits = dict.fromkeys(
                value for req in requirements for value in req.verbatim_limits if value.strip()
            )
            if limits:
                lines.append("- **Verbatim Limits:** " + "; ".join(limits))
            for req in requirements:
                if req.exceptions:
                    lines.append("- **Exceptions:** " + "; ".join(req.exceptions))
            return "\n".join(lines)
        return _format_requirement_block(requirements, include_internal_traceability=False)

    lines: list[str] = []
    for index, req in enumerate(requirements, start=1):
        citation = f"{req.source.section} | {format_page_citation(req.source)}"
        if slide.slide_archetype == "two_column_scope":
            lines.extend([
                f"- **Purpose & Applicability:** {req.statement}",
                f"  - **Verbatim Limits:** {'; '.join(req.verbatim_limits) if req.verbatim_limits else 'None'}",
                f"  - **Explicit Exclusions:** {'; '.join(req.exceptions) if req.exceptions else 'None'}",
                f"  - **Source citation:** {citation}",
            ])
        elif slide.slide_archetype == "numbered_steps":
            lines.extend([
                f"{index}. **Requirement:** {req.statement}",
                f"   - **Verbatim Limits:** {'; '.join(req.verbatim_limits) if req.verbatim_limits else 'None'}",
                f"   - **Exceptions:** {'; '.join(req.exceptions) if req.exceptions else 'None'}",
                f"   - **Source citation:** {citation}",
            ])
        else:
            label = req.group_label if slide.slide_archetype == "role_grid" else "Requirement"
            lines.extend([
                f"- **{label}:** {req.statement}",
                f"  - **Verbatim Limits:** {'; '.join(req.verbatim_limits) if req.verbatim_limits else 'None'}",
                f"  - **Exceptions:** {'; '.join(req.exceptions) if req.exceptions else 'None'}",
                f"  - **Source citation:** {citation}",
            ])
    return "\n".join(lines)


def _format_annexure_block(
    annexures: list[AnnexureItem],
    *,
    include_internal_traceability: bool = True,
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
) -> str:
    """Render indexed annexures with internal or slide-facing source citations and optional form structure."""
    forms_by_id = {f.annexure_id.upper(): f for f in annexure_forms}
    lines: list[str] = []
    for item in annexures:
        related = ", ".join(item.related_module_ids) if item.related_module_ids else "None"
        citation = (
            f"[{item.annexure_id} | {item.source.section} | {format_page_citation(item.source)}]"
            if include_internal_traceability
            else f"{item.source.section} | {format_page_citation(item.source)}"
        )
        citation_label = "Traceability" if include_internal_traceability else "Source citation"
        lines.extend(
            [
                f"- **[{item.annexure_id}]** ({item.annexure_type}) — {item.title}",
                f"  - **Purpose:** {item.purpose}",
                *([f"  - **Related Modules:** {related}"] if include_internal_traceability else []),
                f"  - **{citation_label}:** `{citation}`",
            ]
        )
        form = forms_by_id.get(item.annexure_id.upper())
        if form is not None:
            if form.header_fields:
                lines.append("  - **Form Header Fields:** " + "; ".join(form.header_fields))
            if form.column_headings:
                lines.append("  - **Column Headings:** " + " | ".join(form.column_headings))
            if form.criteria_rows:
                lines.append("  - **Mandatory Acceptance Criteria:**")
                for cr in form.criteria_rows:
                    lines.append(f"    - Step {cr.row}: {cr.activity} — {cr.criterion}")
            if form.recording_rules:
                lines.append("  - **Recording Rules:** " + " ".join(form.recording_rules[:3]))
            if form.example_rows and form.column_headings:
                lines.append(f"  - **Worked Example ({form.example_label}):**")
                lines.append("    | " + " | ".join(form.column_headings) + " |")
                lines.append("    | " + " | ".join(["---"] * len(form.column_headings)) + " |")
                for er in form.example_rows:
                    lines.append("    | " + " | ".join(er) + " |")
    return "\n".join(lines)


def _build_slide_metadata_block(
    slide: ModuleSlide,
    watermark_text: str,
    include_internal_traceability: bool,
) -> str:
    """Build clean slide metadata lines, separating audit tracking from Gamma layout cues."""
    group_context = "; ".join(slide.group_labels) if slide.group_labels else "General"
    assets_text = "; ".join(slide.visual_asset_refs) if slide.visual_asset_refs else ""
    lines: list[str] = []

    if include_internal_traceability:
        lines.append(f"- **Module:** `{slide.module_id}` (`{slide.module_key}`)")
        lines.append(f"- **Slide Archetype:** `{slide.slide_archetype}`")
        if slide.layout_directive:
            lines.append(f"- **Layout:** {slide.layout_directive}")
        lines.append(f"- **Part:** `{slide.part_indicator}`")
        lines.append(f"- **Topic Group Context:** {group_context}")
        lines.append(f"- **Presentation Layout:** `{slide.primary_presentation_hint}`")
        lines.append(f"- **Watermark:** `{watermark_text}`")
        lines.append(f"- **Visual Assets:** {assets_text or 'None'}")
        return "\n".join(lines)

    if slide.layout_directive:
        lines.append(f"- **Layout:** {slide.layout_directive}")
        if slide.visual_guidance:
            lines.append(f"- **Visual Guidance:** {slide.visual_guidance}")
        if not slide.part_indicator.startswith("Single"):
            lines.append(f"- **Part:** {slide.part_indicator}")
        if watermark_text != "NONE":
            lines.append(f"- **Watermark:** `{watermark_text}`")
        if assets_text:
            lines.append(f"- **Visual Assets:** {assets_text}")
    else:
        lines.append(f"- **Slide Archetype:** `{slide.slide_archetype}`")
        lines.append(f"- **Part:** `{slide.part_indicator}`")
        lines.append(f"- **Topic Group Context:** {group_context}")
        lines.append(f"- **Presentation Layout:** `{slide.primary_presentation_hint}`")
        if watermark_text != "NONE":
            lines.append(f"- **Watermark:** `{watermark_text}`")
        lines.append(f"- **Visual Assets:** {assets_text or 'None'}")
    return "\n".join(lines)


def _build_annexure_metadata_block(
    slide: AnnexureSlide,
    watermark_text: str,
    include_internal_traceability: bool,
) -> str:
    """Build clean metadata lines for annexure/reference form slides."""
    lines: list[str] = []
    if include_internal_traceability:
        lines.append("- **Slide Archetype:** `annexure_reference`")
        lines.append(f"- **Part:** `{slide.part_indicator}`")
        lines.append(f"- **Watermark:** `{watermark_text}`")
        return "\n".join(lines)

    lines.append("- **Layout:** Structured Forms & Annexures Table")
    lines.append(
        "- **Visual Guidance:** Render referenced forms, annexures, and document IDs in a clean scannable reference layout without omitting form numbers or revision controls."
    )
    if not slide.part_indicator.startswith("Single"):
        lines.append(f"- **Part:** {slide.part_indicator}")
    if watermark_text != "NONE":
        lines.append(f"- **Watermark:** `{watermark_text}`")
    return "\n".join(lines)


def _render_module_slides(
    loop_template: str,
    module_slides: list[ModuleSlide],
    watermark_text: str,
    include_internal_traceability: bool,
) -> str:
    """Expand module loop template for every paginated ModuleSlide."""
    clean_block = _HTML_COMMENT_RE.sub("", loop_template).strip()
    rendered_blocks: list[str] = []
    for slide in module_slides:
        group_context = "; ".join(slide.group_labels) if slide.group_labels else "General"
        assets_text = "; ".join(slide.visual_asset_refs) if slide.visual_asset_refs else "None"
        display_title = slide.slide_title
        module_metadata_line = f"- **Module:** `{slide.module_id}` (`{slide.module_key}`)"
        if not include_internal_traceability:
            display_title = re.sub(
                rf"^{re.escape(slide.module_id)}:\s*", "", slide.slide_title
            )
            module_metadata_line = ""
        block = _replace_tokens(
            clean_block,
            {
                "SLIDE_NUMBER": str(slide.slide_number),
                "SLIDE_TITLE": display_title,
                "SLIDE_ARCHETYPE": slide.slide_archetype,
                "FOOTER_CITATION": slide.footer_citation,
                "MODULE_ID": slide.module_id,
                "MODULE_KEY": slide.module_key,
                "PART_INDICATOR": slide.part_indicator,
                "GROUP_LABELS": group_context,
                "PRIMARY_PRESENTATION_HINT": slide.primary_presentation_hint,
                "WATERMARK_BANNER": watermark_text,
                "SLIDE_WATERMARK_LINE": (
                    f"- **Watermark:** `{watermark_text}`"
                    if include_internal_traceability or watermark_text != "NONE"
                    else ""
                ),
                "VISUAL_ASSET_REFS": assets_text,
                "MODULE_METADATA_LINE": module_metadata_line,
                "SLIDE_METADATA_BLOCK": _build_slide_metadata_block(
                    slide,
                    watermark_text,
                    include_internal_traceability,
                ),
                "REQUIREMENTS_BULLET_BLOCK": (
                    _format_requirement_block(
                        slide.requirements,
                        include_internal_traceability=True,
                    )
                    if include_internal_traceability
                    else _format_external_archetype_block(slide)
                ),
            },
        )
        rendered_blocks.append(block)
    if not rendered_blocks:
        return ""
    return "---\n\n" + "\n\n---\n\n".join(rendered_blocks)


def _render_annexure_slides(
    loop_template: str,
    annexure_slides: list[AnnexureSlide],
    watermark_text: str,
    include_internal_traceability: bool,
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
) -> str:
    """Expand annexure loop template for every paginated AnnexureSlide."""
    if not annexure_slides:
        return ""
    clean_block = _HTML_COMMENT_RE.sub("", loop_template).strip()
    rendered_blocks: list[str] = []
    for slide in annexure_slides:
        block = _replace_tokens(
            clean_block,
            {
                "SLIDE_NUMBER": str(slide.slide_number),
                "SLIDE_TITLE": slide.slide_title,
                "FOOTER_CITATION": slide.footer_citation,
                "PART_INDICATOR": slide.part_indicator,
                "WATERMARK_BANNER": watermark_text,
                "ANNEXURE_WATERMARK_LINE": (
                    f"- **Watermark:** `{watermark_text}`"
                    if include_internal_traceability or watermark_text != "NONE"
                    else ""
                ),
                "ANNEXURE_METADATA_BLOCK": _build_annexure_metadata_block(
                    slide,
                    watermark_text,
                    include_internal_traceability,
                ),
                "ANNEXURES_BULLET_BLOCK": _format_annexure_block(
                    slide.annexures,
                    include_internal_traceability=include_internal_traceability,
                    annexure_forms=annexure_forms,
                ),
            },
        )
        rendered_blocks.append(block)
    return "---\n\n" + "\n\n---\n\n".join(rendered_blocks)


def compile_powerpoint_prompt(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    template_path: Path | None = None,
    *,
    include_internal_traceability: bool = True,
    branding_section: str = "",
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
) -> str:
    """Compile a deterministic POWERPOINT_TRAINING_PROMPT.md string from validated JSON."""
    resolved_path = template_path or DEFAULT_TEMPLATE_PATH
    template_text = resolved_path.read_text(encoding="utf-8")
    branding = branding_section if not include_internal_traceability else ""
    marker = "{{OPTIONAL_BRANDING_SECTION}}"
    if branding and template_text.count(marker) != 1:
        raise ValueError("The prompt template requires one branding insertion point.")
    template_text = template_text.replace(marker, branding, 1)

    module_match = _MODULE_LOOP_RE.search(template_text)
    annexure_match = _ANNEXURE_LOOP_RE.search(template_text)
    if module_match is None or annexure_match is None:
        raise ValueError(
            "Prompt template is missing required module or annexure loop markers."
        )

    watermark_text = slide_plan.watermark_banner or "NONE"
    rendered_modules = _render_module_slides(
        module_match.group(1),
        slide_plan.module_slides,
        watermark_text,
        include_internal_traceability,
    )
    if include_internal_traceability and slide_plan.relocated_audit_requirements:
        rendered_modules += (
            "\n\n#### Internal Relocated Reference Traceability (Audit Only)\n"
            + _format_requirement_block(
                slide_plan.relocated_audit_requirements,
                include_internal_traceability=True,
            )
        )
    rendered_annexures = _render_annexure_slides(
        annexure_match.group(1),
        slide_plan.annexure_slides,
        watermark_text,
        include_internal_traceability,
        annexure_forms=annexure_forms,
    )

    compiled = _MODULE_LOOP_RE.sub(lambda _: rendered_modules, template_text, count=1)
    compiled = _ANNEXURE_LOOP_RE.sub(lambda _: rendered_annexures, compiled, count=1)
    compiled = _HTML_COMMENT_RE.sub("", compiled)

    if slide_plan.watermark_banner:
        guardrail_4_line = (
            "4. **Watermark Enforcement:** MANDATORY WATERMARK: Render "
            f'"{slide_plan.watermark_banner}" prominently on the Title Slide '
            "and in the header of every subsequent slide."
        )
    else:
        guardrail_4_line = (
            "4. **Watermark Enforcement:** Document status is APPROVED; "
            "do NOT render any draft or internal-review watermark banner."
        )
    compiled = _GUARDRAIL_4_RE.sub(lambda _: guardrail_4_line, compiled, count=1)

    meta = package.document_metadata
    cls = package.classification
    rev = package.review_status
    has_teaching_points = any(bool(s.teaching_points) for s in slide_plan.module_slides)
    top_mapping = {
        "CONTENT_FIDELITY_RULE": (
            "1. **Verified Training Content Fidelity:** Render ONLY the finalized training content, "
            "protected numerical values, operators, limits, deadlines, conditions, and exceptions supplied "
            "in Section 3. Do NOT summarize further, omit protected facts, alter comparison operators, or invent instructions not supplied below."
            if has_teaching_points
            else "1. **Zero Fabrication & Verbatim Fidelity:** Render ONLY the requirements, numeric limits, "
            "tolerances, time SLAs, and exceptions supplied in each slide block. Never invent, extrapolate, or paraphrase away quantitative limits."
        ),
        "VISIBLE_CONTENT_DESIGN_RULE": (
            "Keep all finalized instructional points, protected numerical limits, conditions, exceptions, "
            "and source section/page citations visible on the slide; never drop required facts, summarize further, "
            "invent background material, or hide required content in speaker notes or click-to-reveal controls."
            if has_teaching_points
            else "Visuals must complement the complete, readable requirement text. Keep all required wording, "
            "numerical limits, conditions, exceptions, and source section/page citations visible on the slide; "
            "never replace them with an image, shorten them, or hide them in speaker notes or click-to-reveal controls."
        ),
        "SOP_ID": meta.sop_id,
        "SOP_TITLE": meta.title,
        "SOP_VERSION": meta.version,
        "EFFECTIVE_DATE": meta.effective_date or "Unassigned",
        "DEPARTMENT": meta.department,
        "CATEGORY_CODE": cls.category_code,
        "SUBCATEGORY_CODE": cls.subcategory_code,
        "SUBCATEGORY_NAME": cls.subcategory_name,
        "TRAINING_RIGOR": cls.training_rigor or "Unspecified",
        "APPROVAL_STATUS": rev.approval_status,
        "APPROVED_BY": ", ".join(rev.approved_by) if rev.approved_by else "None Listed",
        "WATERMARK_BANNER": watermark_text,
        "SOURCE_FILENAME": meta.source_filename,
        "TOTAL_PAGES": str(meta.total_pages),
        "SOURCE_SHA256": meta.source_sha256,
        "TOTAL_SLIDES": str(slide_plan.total_slides),
        "CLASSIFICATION_HEADER_LINE": (
            f"- **Classification:** `{cls.category_code}` / `{cls.subcategory_code}` — {cls.subcategory_name}"
            + (
                f" *(Source Category: {cls.category_name})*"
                if cls.category_name and cls.category_name != "Manufacturing and Laboratory"
                else ""
            )
            if include_internal_traceability
            else (
                f"- **SOP Category:** {cls.category_name}"
                if cls.category_name and cls.category_name != "Manufacturing and Laboratory"
                else (
                    f"- **SOP Category:** {cls.subcategory_name}"
                    if cls.confidence >= 0.7
                    else "- **SOP Category:** General / Cross-Functional (Review Recommended)"
                )
            )
        ),
        "TRAINING_RIGOR_HEADER_LINE": (
            f"- **Training Rigor:** `{cls.training_rigor or 'Unspecified'}`"
            if include_internal_traceability
            else ""
        ),
        "SOURCE_PDF_HEADER_LINE": (
            f"- **Source PDF:** `{meta.source_filename}` ({meta.total_pages} pages, SHA-256: `{meta.source_sha256}`)"
            if include_internal_traceability
            else ""
        ),
        "TITLE_SUBTITLE": (
            f"- **Subtitle:** `{cls.subcategory_code} — {cls.category_name if cls.category_name and cls.category_name != 'Manufacturing and Laboratory' else cls.subcategory_name} | Version {meta.version} | Effective: {meta.effective_date or 'Unassigned'}`"
            if include_internal_traceability
            else f"- **Subtitle:** `{cls.category_name if cls.category_name and cls.category_name != 'Manufacturing and Laboratory' else (cls.subcategory_name if cls.confidence >= 0.7 else 'General / Cross-Functional')} | Version {meta.version} | Effective: {meta.effective_date or 'Unassigned'}`"
        ),
        "DOCUMENT_REFERENCE_LINE": (
            f"- Source Reference: `{meta.source_filename}` ({meta.total_pages} pages)"
            if include_internal_traceability
            else ""
        ),
        "WATERMARK_HEADER_LINE": (
            f"- **Watermark Banner:** `{watermark_text}`"
            if include_internal_traceability or watermark_text != "NONE"
            else ""
        ),
        "TITLE_WATERMARK_LINE": (
            f"- **Banner / Watermark:** `{watermark_text}`"
            if include_internal_traceability or watermark_text != "NONE"
            else ""
        ),
    }
    compiled = _replace_tokens(compiled, top_mapping)
    compiled = re.sub(r"\n{3,}", "\n\n", compiled).strip() + "\n"

    remaining = _UNREPLACED_TOKEN_RE.findall(compiled)
    if remaining:
        raise ValueError(f"Unreplaced template placeholders detected: {sorted(set(remaining))}")
    return compiled


def compile_supporting_references_markdown(
    package: IntermediateJSONPackage,
    training_content: Any,
) -> str:
    """Compile relocated Category C references, blank-form indexes, and full-wording audit notes."""
    meta = package.document_metadata
    lines: list[str] = [
        f"# {meta.sop_id} — Supporting References & Controlled Form Index",
        "",
        f"- **SOP Title:** {meta.title}",
        f"- **Version:** `{meta.version}` | **Effective Date:** `{meta.effective_date or 'Unassigned'}`",
        f"- **Department:** {meta.department}",
        "- **Purpose of Artifact:** Preserves non-operational regulatory references and controlled blank form indexes relocated out of the main training slide deck so slides stay focused on operational training.",
        "",
        "---",
        "",
        "## 1. Relocated Reference & Regulatory Citations (Priority C)",
        "",
    ]
    req_refs = [r for r in training_content.relocated_references if r.item_kind == "requirement"]
    if req_refs:
        for item in req_refs:
            lines.extend(
                [
                    f"### {item.title} (`{item.source_id}`)",
                    f"- **Disposition:** {item.disposition}",
                    f"- **Classification Reason:** {item.classification_reason}",
                    f"- **Source Citation:** {item.citation}",
                    f"- **Reference Detail:** {item.content}",
                    "",
                ]
            )
    else:
        lines.extend(["No standalone reference requirements were relocated from SOP modules.", ""])

    lines.extend(["## 2. Controlled Blank Forms & Annexures Index", ""])
    annex_refs = [r for r in training_content.relocated_references if r.item_kind == "annexure"]
    if annex_refs:
        lines.extend(
            [
                "| Form / Annexure ID | Title & Control Type | Source Citation |",
                "| --- | --- | --- |",
            ]
        )
        for item in annex_refs:
            cit = item.citation.replace("|", r"\|")
            lines.append(f"| `{item.source_id}` | {item.title} | {cit} |")
        lines.append("")
    else:
        lines.extend(["No annexures were indexed in the Intermediate JSON.", ""])

    lines.extend(
        [
            "## 3. Original SOP Statements & Protected Facts Traceability Index",
            "",
            "| Teaching Point ID | Priority | Source Req ID(s) | Topic | Disposition | Source Citation(s) |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for tp in training_content.teaching_points:
        cits = "; ".join(c.replace("|", r"\|") for c in tp.source_citations)
        rids = ", ".join(tp.source_requirement_ids)
        lines.append(
            f"| `{tp.teaching_point_id}` | {tp.priority} | `{rids}` | {tp.topic} | {tp.disposition} | {cits} |"
        )
    lines.append("")
    return "\n".join(lines)
