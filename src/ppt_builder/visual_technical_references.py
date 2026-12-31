"""Physical native table layout for verified technical storyboard cards."""

from dataclasses import dataclass
from statistics import mean

from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.layouts import Layout, Row, line_count, line_height, row_height
from src.ppt_builder.rendering import _render_table
from src.ppt_builder.visual_spec import VisualComponent

TABLE_LAYOUT = "Editable technical table"
TABLE_NAME = "Technical_Table"


@dataclass(frozen=True)
class NativeTable:
    layout: Layout
    header_height: float
    rows: tuple[Row, ...]

    @property
    def height(self) -> float:
        return self.header_height + sum(row_height(row, self.layout) for row in self.rows)


def native_table(components: tuple[VisualComponent, ...], citations: dict) -> NativeTable:
    fields = tuple(f.label for f in components[0].fields)
    rows = []
    for comp in components:
        ref = comp.evidence[0]
        citation = citations[ref.unit_id, ref.evidence_id]
        source = str(citation.page)
        if citation.page_end:
            source += f"–{citation.page_end}"
        rows.append(Row(cells=(*(field.text for field in comp.fields), f"p. {source}"), audit=comp.component_id,
                        highlights=tuple(p.source_expression for p in comp.parameters)))
    available = styles.SLIDE_WIDTH - 2 * styles.LEFT
    weights = [max(22, min(140, mean(len(row.cells[i]) for row in rows))) ** 0.54 for i in range(len(fields))]
    widths = tuple((available - 1.05) * value / sum(weights) for value in weights) + (1.05,)
    layout = Layout(TABLE_LAYOUT, widths, (*fields, "Source"), kind="table", font_size=16)
    h = max(line_count(text, width, 13, True) for text, width in zip(layout.headers, widths, strict=True))
    return NativeTable(layout, max(h * line_height(13) + .20, .56), tuple(rows))


def draw_native_table(slide, table: NativeTable, top: float) -> None:
    _render_table(slide, list(table.rows), table.layout, top=top, header_height=table.header_height)


def saved_table_integrity(shape, table: NativeTable, top: float, bottom: float) -> str | None:
    if (not shape or not shape.has_table or abs(shape.left - Inches(styles.LEFT)) > Inches(.01)
            or abs(shape.top - Inches(top)) > Inches(.01) or shape.top + shape.height > Inches(bottom + .01)):
        return "The native table is absent or outside its verified body bounds."
    actual = shape.table
    expected_rows = (table.layout.headers, *(row.cells for row in table.rows))
    heights = (table.header_height, *(row_height(row, table.layout) for row in table.rows))
    if (len(actual.rows) != len(expected_rows) or len(actual.columns) != len(table.layout.headers)
            or any(abs(c.width - Inches(w)) > Inches(.01) for c, w in zip(actual.columns, table.layout.widths, strict=True))):
        return "The expected table columns or row count changed."
    for i, (values, height) in enumerate(zip(expected_rows, heights, strict=True)):
        if abs(actual.rows[i].height - Inches(height)) > Inches(.01):
            return f"Table row {i} changed its text allocation."
        for j, value in enumerate(values):
            cell = actual.cell(i, j)
            floor = 13 if i == 0 else 11 if j == len(values) - 1 else 16
            if (cell.text != value or cell.is_spanned or cell.is_merge_origin
                    or cell._tc.xpath(".//a:alpha | .//a:rPr/a:noFill | .//a:defRPr/a:noFill")
                    or any(p.font.size is None or p.font.size.pt < floor or any(
                        run.font.size is not None and run.font.size.pt < floor for run in p.runs
                    ) for p in cell.text_frame.paragraphs)):
                return f"Table row {i}, column {j} lost its verified value, scope, editable text or readable size."
    return None
