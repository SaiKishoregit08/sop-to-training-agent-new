"""Explicitly authorized, synthetic only. A single shared provider ledger."""
import sys
from pathlib import Path
from src.core.config import Settings
from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget
from tests.benchmarks.phase1_cases import CASES, package
from tests.benchmarks.phase0_pdf import save


def run(root):
    folder = root / "constrained-live"
    folder.mkdir()
    settings = Settings().model_copy(update={"allow_unapproved_draft_review": True})
    client = Provider(settings, consent=True, max_requests=10, max_input=50000, max_output=15000)
    for i, name in enumerate(list(CASES)[:10] + ["roles", "holdout"]):
        if client.stopped or not client.remaining[0]:
            break
        result = analyze(package(name), settings, client, budget=Budget(input_tokens=5000, output_tokens=1500,
                                                                       calls=1, repairs=0))
        save(folder / f"{i:02}-{name}.json", result.model_dump(mode="json"))
        save(folder / "usage.json", client.usage)
        print(i, result.metrics["dispositions"], client.usage[-1:] if client.usage else [], flush=True)
        if client.usage and client.usage[-1].get("error") and not client.usage[-1].get("status"):
            break


if __name__ == "__main__":
    if sys.argv[2:] != ["--consent"]:
        raise SystemExit("Explicit provider consent required")
    run(Path(sys.argv[1]))
