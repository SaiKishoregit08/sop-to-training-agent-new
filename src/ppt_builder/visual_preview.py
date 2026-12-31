"""Render a validated semantic storyboard as Markdown and Mermaid for review."""

from html import escape
from typing import Iterable

from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_spec import VisualEvidenceRef, VisualSlideSpec
from src.validation.visual_spec import require_verified_visual_spec, validate_visual_slide_spec

_EDGE_LABELS = {
    "next_step": "documented order",
    "prerequisite_for": "prerequisite",
    "applies_when": "applies when",
    "triggers_response": "documented response",
    "requires_verification": "verification required",
    "required_before_handover": "required before handover",
}


def _cell(text: str) -> str:
    return text.replace("|", r"\|").replace("\n", "<br>")


def _table(headers: tuple[str, ...], rows: Iterable[tuple[str, ...]]) -> str:
    header = "| " + " | ".join(headers) + " |"
    ruler = "| " + " | ".join("---" for _ in headers) + " |"
    values = ["| " + " | ".join(_cell(cell) for cell in row) + " |" for row in rows]
    return "\n".join((header, ruler, *values))


def render_visual_storyboard(
    spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan,
    inventory: SourceVisualInventory | None = None,
) -> str:
    """Except for source field labels, all example content comes from the validated spec."""
    verified = require_verified_visual_spec(validate_visual_slide_spec(spec, plan, baseline, inventory))
    sources = {(ref.unit_id, ref.evidence_id): ref for ref in verified.source_references}
    citations = {key: f"[S{i}](#s{i})" for i, key in enumerate(sources, 1)}

    def cite(refs: tuple[VisualEvidenceRef, ...]) -> str:
        return ", ".join(dict.fromkeys(citations[(ref.unit_id, ref.evidence_id)] for ref in refs))

    sections = [
        f"# {verified.sop_id} visual storyboard",
        f"**{verified.review_status}**{' · ' + verified.watermark if verified.watermark else ''}",
        "Mermaid arrows show documented relationships. Component tables retain the required wording and "
        "technical scope. Evidence links provide source section/page, complete witnesses and original-art references.",
    ]
    for i, slide in enumerate(verified.slides, 1):
        sections += [
            f"## {i}. {slide.title}",
            f"**Learning objective** {slide.learning_objective}",
            f"**Central message** {slide.central_message}",
        ]
        by_component = {component.component_id: component for component in slide.components}
        reading = [by_component[key] for key in slide.reading_order]
        if slide.nodes:
            names = {node.node_id: f"n{idx}" for idx, node in enumerate(slide.nodes, 1)}
            graph = ["flowchart TD"]
            for node in slide.nodes:
                component = by_component[node.component_id]
                label = escape(component.display_label, quote=True).replace("\n", " ")
                if component.kind == "decision_condition":
                    graph.append(f'  {names[node.node_id]}{{"{label}"}}')
                else:
                    graph.append(f'  {names[node.node_id]}["{label}"]')
            graph += [f"  {names[edge.from_node_id]} -->|{_EDGE_LABELS[edge.kind]}| {names[edge.to_node_id]}"
                      for edge in slide.edges]
            sections.append("~~~mermaid\n" + "\n".join(graph) + "\n~~~")
        sections.append(_table(
            ("Component", "Display label", "Detail / scope", "Source"),
            ((component.kind.replace("_", " "), component.display_label,
              "<br>".join(f"**{field.label}** {field.text}" for field in component.fields) or "—",
              cite(component.evidence)) for component in reading),
        ))
        if any(item.parameters for item in reading):
            sections.append(_table(
                ("Parameter display", "Exact source quantity", "Applies to", "Source"),
                ((f"**{p.display_value}**", p.source_expression, p.scope, cite((p.evidence,)))
                 for item in reading for p in item.parameters),
            ))
        if slide.edges:
            nodes = {node.node_id: by_component[node.component_id].display_label for node in slide.nodes}
            sections.append(_table(
                ("Relationship", "From", "To", "Edge evidence"),
                ((_EDGE_LABELS[e.kind], nodes[e.from_node_id], nodes[e.to_node_id], cite(e.evidence)) for e in slide.edges),
            ))
    sections.append("## Evidence register")
    for i, ref in enumerate(sources.values(), 1):
        c = ref.citation
        pages = str(c.page) if c.page_end is None else f"{c.page}–{c.page_end}"
        locator = f"{c.section} · p. {pages}"
        if row := ref.annexure_row:
            locator += f" · original form {row.annexure_id} · {row.table_id} row {row.row}"
        sections.extend((f"### S{i}\n\n**{ref.requirement_id or ref.evidence_id}** · {locator}",
                         "\n\n".join(f"> {span}" for span in ref.source_spans)))
    if verified.original_visual_references:
        sections.append("## Original visual references")
        sections.append(_table(
            ("Original asset", "Kind", "Locator", "Source"),
            ((asset.asset_id, asset.kind, f"{asset.source_section} · p. {asset.source_page}", cite(asset.evidence))
             for asset in verified.original_visual_references),
        ))
    return "\n\n".join(sections) + "\n"

