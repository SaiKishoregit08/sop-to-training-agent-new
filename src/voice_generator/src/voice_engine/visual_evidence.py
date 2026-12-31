"""Read native PowerPoint chart caches and explicit connector endpoints."""

from collections import Counter
from decimal import Decimal, InvalidOperation
import re
from hashlib import sha256

from pydantic import Field

from ..core.schemas import StrictContractModel
from .presenter import _UNIT_RE

_CHART_NS = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


class ChartPoint(StrictContractModel):
    category: str
    value: str | None
    displayed_value: str | None
    evidence_id: str | None = None


class ChartSeries(StrictContractModel):
    label: str
    number_format: str
    points: list[ChartPoint]


class NativeChart(StrictContractModel):
    shape_id: int
    title: str
    kinds: list[str] = Field(default_factory=list)
    category_axis: str = ""
    value_axis: str = ""
    value_unit: str = ""
    legend_position: str | None = None
    display_blanks_as: str | None = None
    series: list[ChartSeries] = Field(default_factory=list)
    unresolved_reason: str | None = None


class NativeConnection(StrictContractModel):
    shape_id: int
    source_shape_id: int
    target_shape_id: int
    source_label: str
    target_label: str
    direction: str
    connection_label: str = ""
    evidence_id: str | None = None
    condition: str | None = None
    relation: str = "connection"

    def instruction(self) -> str:
        if not self.condition:
            return self.source_statement()
        target = self.target_label.rstrip(".")
        if not _ACTION_NODE.match(target):
            return f"{self.condition}, the next stage is {target}."
        return f"{self.condition}, {target[:1].lower()}{target[1:]}."

    def source_statement(self) -> str:
        label = f" labeled {self.connection_label}" if self.connection_label else ""
        if self.direction == "forward":
            return f"The connector{label} points from {self.source_label} to {self.target_label}."
        if self.direction == "bidirectional":
            return f"The connector{label} points both ways between {self.source_label} and {self.target_label}."
        return f"The connector{label} links {self.source_label} and {self.target_label}."


class PictureEvidence(StrictContractModel):
    shape_id: int
    classification: str
    basis: str
    asset_sha256: str | None = None


_DECORATIVE_LABEL = re.compile(r"decorative(?: (?:background|image|illustration|icon|artwork|graphic|border))?", re.I)
_LOGO_LABEL = re.compile(r"(?:(?:company|corporate|brand|organization|organisation) )?logo", re.I)
_DEFAULT_ALT = re.compile(r"(?:[^\s]+\.(?:png|gif|jpe?g|webp|bmp|emf|wmf|svg|tiff?)|(?:picture|image|chart) \d+)", re.I)


def visual_labels(shape) -> tuple[str, ...]:
    nv = next(iter(shape._element.xpath("./*/p:cNvPr")), {})
    return tuple(value for attr in ("descr", "title") if (value := " ".join((nv.get(attr) or "").split()))
                 and not _DEFAULT_ALT.fullmatch(value))


def _picture_key(shape) -> tuple:
    return (sha256(shape.image.blob).hexdigest(),
            *(round(getattr(shape, f"crop_{edge}"), 6) for edge in ("left", "right", "top", "bottom")),
            shape.rotation, shape.left, shape.top, shape.width, shape.height,
            tuple(str(node.get("id")) for node in shape._element.xpath("ancestor::p:grpSp/p:nvGrpSpPr/p:cNvPr")),
            tuple((node.get("flipH"), node.get("flipV")) for node in shape._element.xpath("./p:spPr/a:xfrm")))


def picture_evidence(shapes, decorative_ids: set[int], width: int, height: int,
                     repeated_logos: set[tuple]) -> dict[int, PictureEvidence]:
    """Classify authored decoration and identical same-position visual evidence conservatively."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    assets = {}
    for shape in shapes:
        if shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
            continue
        try:
            assets[shape.shape_id] = _picture_key(shape)
        except (AttributeError, KeyError, ValueError, NotImplementedError):
            continue
    result = {}
    described = set()
    for shape in shapes:
        if shape.shape_id not in assets:
            continue
        key = assets[shape.shape_id]
        labels = visual_labels(shape)
        if shape.shape_id in decorative_ids or (labels and all(_DECORATIVE_LABEL.fullmatch(label) for label in labels)):
            classification, basis = "decorative", "author_declared_decorative"
        elif logo_key(shape, width, height) in repeated_logos:
            classification, basis = "decorative", "authored_logo_in_repeated_corner_slot"
        elif labels:
            classification, basis = "described", "embedded_accessibility_text"
            described.add(key)
        else:
            classification, basis = "unresolved", "embedded_pixels_without_supported_description"
        result[shape.shape_id] = PictureEvidence(shape_id=shape.shape_id, classification=classification,
                                                 basis=basis, asset_sha256=key[0])
    for key, item in result.items():
        if item.classification == "unresolved" and assets[key] in described:
            item.classification, item.basis = "duplicate", "identical_described_picture_same_crop_and_position"
    return result


def logo_key(shape, width: int, height: int) -> tuple | None:
    """Require an authored logo label, a chrome slot, and an exact repeated picture."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    if shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
        return None
    if shape._element.xpath("ancestor::p:grpSp"):
        return None
    labels = visual_labels(shape)
    if not labels or not all(_LOGO_LABEL.fullmatch(label) for label in labels):
        return None
    if (shape.width > width * .22 or shape.height > height * .15
            or not (shape.left <= width * .12 or shape.left + shape.width >= width * .88)
            or not (shape.top <= height * .10 or shape.top + shape.height >= height * .90)):
        return None
    try:
        return _picture_key(shape)
    except (AttributeError, KeyError, ValueError, NotImplementedError):
        return None


_ACTION_NODE = re.compile(
    r"^(?:accept|approve|archive|assign|check|close|confirm|create|escalate|file|hold|log|move|notify|"
    r"open|pause|publish|record|reject|release|request|return|save|send|sort|stop|submit|use|verify)\s+\S", re.I,
)


def _decision_conditions(edges: list[NativeConnection]) -> None:
    """Project explicit labeled fan-outs without inferring a branch from position."""
    sources = Counter(edge.source_shape_id for edge in edges)
    for edge in edges:
        if edge.direction != "forward":
            continue
        if not edge.connection_label:
            if sources[edge.source_shape_id] == 1 and _ACTION_NODE.match(edge.source_label) and _ACTION_NODE.match(edge.target_label):
                edge.relation = "sequence"
                edge.condition = f"After you {edge.source_label[:1].lower()}{edge.source_label[1:].rstrip('.')}"
            continue
        label = edge.connection_label.strip().rstrip(".")
        if re.fullmatch(r"in parallel|concurrently|simultaneously|at the same time", label, re.I) and _ACTION_NODE.match(edge.source_label):
            edge.relation = "concurrent"
            edge.condition = f"While you {edge.source_label[:1].lower()}{edge.source_label[1:].rstrip('.')}"
        elif re.fullmatch(r"(?:if|when|unless)\s+[^,;.!?]+", label, re.I):
            edge.condition = label[:1].upper() + label[1:]
            edge.relation = "decision"
        elif sources[edge.source_shape_id] > 1:
            peers = [other for other in edges if other.source_shape_id == edge.source_shape_id]
            if (any(peer.direction != "forward" or not re.fullmatch(r"[\w /-]+", peer.connection_label)
                    for peer in peers) or len({peer.connection_label.casefold() for peer in peers}) != len(peers)):
                continue
            subject, _, predicate = edge.source_label.rpartition(" ")
            states = {peer.connection_label.casefold() for peer in peers}
            # When the origin already names the entity and a branch state, retain the entity in every branch.
            if (subject and predicate.casefold() in states and re.fullmatch(r"[A-Za-z]+", predicate)
                    and not subject.casefold().endswith("s") and all(re.fullmatch(r"[A-Za-z]+", state) for state in states)):
                noun = subject if subject.isupper() else subject[:1].lower() + subject[1:]
                article = "" if noun.casefold().startswith(("the ", "a ", "an ")) else "the "
                edge.condition = f"If {article}{noun} is {label.lower() if label.istitle() else label}"
            else:
                edge.condition = f"If the outcome at {edge.source_label.rstrip('?')} is {label}"
            edge.relation = "decision"


def _text(nodes) -> str:
    return " ".join(" ".join(node.text.split()) for node in nodes if node.text)


def _cache_points(nodes) -> dict[int, str]:
    return {int(node.get("idx")): " ".join((node.findtext(_CHART_NS + "v") or "").split()) for node in nodes}


def _format_family(code: str) -> str | None:
    """Recognize unscaled plain values, percentages and explicit currencies."""
    code = code.strip()
    if not code or code.casefold() == "general":
        return "plain"
    basic = r"(?:#,##)?[0#]+(?:\.[0#]+)?"
    if re.fullmatch(basic, code):
        return "plain"
    if re.fullmatch(basic + "%", code):
        return "%"
    if match := re.fullmatch(r"([$\u20ac\u00a3\u20b9])" + basic, code):
        return match[1]
    return None


def _represented_value(raw: str, family: str) -> str:
    value = Decimal(raw)
    if not value.is_finite() or abs(value.adjusted()) > 100:
        raise ValueError("Unsupported chart numeric value")
    if family == "%":
        # A base-ten exponent shift preserves precision without arithmetic rounding.
        sign, digits, exponent = value.as_tuple()
        return f"{Decimal((sign, digits, exponent + 2)):f}%"
    if family != "plain":
        return ("-" if value.is_signed() else "") + family + format(value.copy_abs(), "f")
    return format(value, "f")


def _series(element, label_fallback: str, axis_family: str, value_unit: str) -> ChartSeries:
    label = _text(element.xpath("./c:tx/c:v|./c:tx/c:strRef/c:strCache/c:pt/c:v")) or label_fallback
    categories = _cache_points(element.xpath("./c:cat/c:strRef/c:strCache/c:pt|./c:cat/c:strLit/c:pt"))
    if not categories:
        numeric = element.xpath("./c:cat/c:numRef/c:numCache|./c:cat/c:numLit")
        if numeric and _format_family(numeric[0].findtext(_CHART_NS + "formatCode") or "") == "plain":
            categories = _cache_points(numeric[0].findall(_CHART_NS + "pt"))
    caches = element.xpath("./c:val/c:numRef/c:numCache|./c:val/c:numLit")
    if (not label or not categories or not all(categories.values())
            or len({value.casefold() for value in categories.values()}) != len(categories) or not caches):
        raise ValueError("Missing or ambiguous native chart labels or values")
    cache = caches[0]
    raw_values = _cache_points(cache.findall(_CHART_NS + "pt"))
    if set(raw_values) - categories.keys():
        raise ValueError("Chart points are missing their category labels")
    code = cache.findtext(_CHART_NS + "formatCode") or "General"
    family = _format_family(code)
    if family is None or (axis_family != "plain" and family not in {"plain", axis_family}):
        raise ValueError("The chart value format cannot be interpreted safely")
    family = axis_family if family == "plain" else family
    points = []
    for index, category in sorted(categories.items()):
        raw = raw_values.get(index) or None
        value = _represented_value(raw, family) if raw else None
        if value and family == "plain" and value_unit:
            value += " " + value_unit
        points.append(ChartPoint(category=category, value=raw, displayed_value=value))
    return ChartSeries(label=label, number_format=code, points=points)


def read_native_chart(shape) -> NativeChart:
    """Read only chart-local cached data. Workbook formulas and external links stay unopened."""
    space = shape.chart._chartSpace
    info = NativeChart(shape_id=shape.shape_id, title=_text(space.xpath("./c:chart/c:title//a:t")))
    try:
        info.category_axis = _text(space.xpath(".//c:plotArea/c:catAx/c:title//a:t"))
        info.value_axis = _text(space.xpath(".//c:plotArea/c:valAx/c:title//a:t"))
        if unit := re.search(rf"\(\s*({_UNIT_RE})\s*\)\s*$", info.value_axis, re.I):
            info.value_unit = unit[1]
        legend = space.xpath("./c:chart/c:legend/c:legendPos")
        info.legend_position = legend[0].get("val") if legend else None
        blanks = space.xpath("./c:chart/c:dispBlanksAs")
        info.display_blanks_as = blanks[0].get("val") if blanks else None
        if len(space.xpath(".//c:plotArea/c:valAx")) > 1:
            raise ValueError("Multiple value axes require a description")
        formats = space.xpath(".//c:valAx/c:numFmt|.//c:dLbls/c:numFmt")
        families = {_format_family(node.get("formatCode", "General")) for node in formats} - {"plain"}
        if None in families or len(families) > 1:
            raise ValueError("Unsupported or conflicting chart display format")
        axis_family = next(iter(families), "plain")
        plots = shape.chart.plots
        count = sum(len(plot.series) for plot in plots)
        for plot in plots:
            tag = plot._element.tag.rsplit("}", 1)[-1]
            if tag not in {"barChart", "lineChart", "pieChart", "doughnutChart"}:
                raise ValueError("Chart type requires a description")
            bar_direction = plot._element.xpath("./c:barDir")
            kind = ("column" if bar_direction and bar_direction[0].get("val") == "col" else "bar") if tag == "barChart" else tag.removesuffix("Chart")
            info.kinds.append(kind)
            fallback = (info.title or info.value_axis) if count == 1 else ""
            info.series.extend(_series(element, fallback, axis_family, info.value_unit) for element in plot._element.xpath("./c:ser"))
        if len({series.label.casefold() for series in info.series}) != len(info.series):
            raise ValueError("Chart series labels are ambiguous")
        if not any(point.value is not None for series in info.series for point in series.points):
            raise ValueError("The chart has no readable values")
    except (ValueError, AttributeError, KeyError, TypeError, NotImplementedError, InvalidOperation) as exc:
        info.unresolved_reason = str(exc) if type(exc) is ValueError else "Native chart could not be read"
    return info


def read_native_connections(shapes) -> list[NativeConnection]:
    """Read explicit connector endpoints and arrowheads from the same slide."""
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    labels = {shape.shape_id: " ".join(shape.text.split()) for shape in shapes if shape.has_text_frame and shape.text.strip()}
    result = []
    for shape in shapes:
        if shape.shape_type != MSO_SHAPE_TYPE.LINE:
            continue
        node = shape._element
        start = node.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn")
        end = node.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn")
        if not start or not end:
            continue
        left, right = (int(item[0].get("id") or 0) for item in (start, end))
        if not labels.get(left) or not labels.get(right):
            continue
        arrows = {"arrow", "triangle", "stealth"}
        start_arrow = any(line.get("type") in arrows for line in node.xpath("./p:spPr/a:ln/a:headEnd"))
        end_arrow = any(line.get("type") in arrows for line in node.xpath("./p:spPr/a:ln/a:tailEnd"))
        if start_arrow and not end_arrow:
            left, right = right, left
        props = node.xpath("./p:nvCxnSpPr/p:cNvPr")
        description = (props[0].get("descr") or props[0].get("title") or "").strip() if props else ""
        result.append(NativeConnection(
            shape_id=shape.shape_id, source_shape_id=left, target_shape_id=right,
            source_label=labels[left], target_label=labels[right], connection_label=description,
            direction="bidirectional" if start_arrow and end_arrow else "forward" if start_arrow or end_arrow else "undirected",
        ))
    _decision_conditions(result)
    return result
