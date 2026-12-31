"""Request-local evidence for direct PowerPoint composition."""

from dataclasses import dataclass, field


TRAINING_EXAMPLE_LABEL = "Training Example — Not an Official GxP Record"


@dataclass(frozen=True)
class AnnexureCriterion:
    annexure_id: str
    section: str
    page: int
    table_id: str
    row: int
    activity: str
    criterion: str

    @property
    def citation(self) -> str:
        return f"{self.annexure_id} · {self.section} | p. {self.page}, {self.table_id}, row {self.row}"

    @property
    def display(self) -> str:
        return f"Annexure checklist criterion · {self.activity}\n{self.criterion}\nSource: {self.citation}"


@dataclass(frozen=True)
class AnnexureFormSpec:
    """Generic extracted structure for any SOP annexure form, checklist, or blank log template."""

    annexure_id: str
    title: str
    form_kind: str  # "checklist_with_criteria" | "blank_log_template" | "exhibit"
    section: str
    page: int
    page_end: int | None
    purpose: str
    header_fields: tuple[str, ...] = ()
    column_headings: tuple[str, ...] = ()
    criteria_rows: tuple[AnnexureCriterion, ...] = ()
    recording_rules: tuple[str, ...] = ()
    example_label: str = TRAINING_EXAMPLE_LABEL
    example_rows: tuple[tuple[str, ...], ...] = field(default_factory=tuple)
