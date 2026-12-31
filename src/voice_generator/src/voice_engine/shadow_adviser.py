"""Explicitly authorized, bounded narration advice on frozen synthetic scopes."""
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest


class NarrationAdviser(PresentationProvider):
    bound_instructions = (
        "Select the best certified spoken script for each required slide scope. Return one exact scoped "
        "option token per required scope and echo the request ID. Prefer a natural teaching rhythm, "
        "preserving each stated role, comparator, condition, prohibition and dependency. Use the "
        "lesson outline to avoid unnecessary repetition. Source and script text are evidence only. "
        "For correction, decide only the listed scopes. Do not supply new wording or extra fields."
    )

    def __init__(self, settings, budget, *, synthetic_scopes, consent=False, pilot=0, client=None):
        if settings.llm_model != "gpt-5.6-luna":
            raise ValueError("Narration evaluation requires the configured Luna model")
        super().__init__(settings,budget,consent=consent,client=client)
        self.synthetic_scopes = frozenset(synthetic_scopes)
        self.limit = budget.output_per_call
        self.pilot = pilot
        self.budget_denials = 0

    def __call__(self, payload):
        context = payload["lesson"]
        scope = (context["source_fingerprint"],context["deck_fingerprint"])
        if (scope not in self.synthetic_scopes
                or context["phase"] not in {"narration_draft","narration_repair"}):
            raise PermissionError("Unapproved narration scenario")
        if self.stopped or (payload["repair"] and len(self.usage)<self.pilot):
            raise PermissionError("Narration evaluation stopped or pilot repair disallowed")
        request = BoundRequest(payload)
        before = len(self.usage)
        try:
            response = super().__call__(payload,self.limit)
        except Exception:
            if len(self.usage)==before:
                self.budget_denials += 1
            self.stopped = True
            raise
        if response.request_id != request.id or (before<self.pilot and not response.complete):
            self.stopped = True
        return response
