"""Paired synthetic evaluation with a single non-reusable ledger."""
import sys
import json
from pathlib import Path
from src.core.config import Settings
from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget
from .phase11_cases import SETS, source


def run(root, resume=False):
    folder = root/"paired"
    folder.mkdir(exist_ok=resume)
    previous = []
    if resume:
        previous = json.loads((folder/"ledger.json").read_text("utf8"))
        (folder/"resume.lock").touch(exist_ok=False)
    settings = Settings().model_copy(update={"allow_unapproved_draft_review": True})
    if settings.llm_model != "gpt-4o-mini":
        raise ValueError("Check model authorization")
    client = Provider(settings, consent=True, max_requests=72, max_input=400000, max_output=108000)
    client.ledger = folder/"ledger.json"
    client.usage.extend(previous)
    client.remaining = [72-len(previous), 400000-sum(r["estimated_input"] for r in previous),
                        108000-sum(r["max_output"] for r in previous)]
    client.repair_limit = 6 if resume else 12
    order = [("fresh", SETS["fresh"]), ("repeat", ["roles"]), ("development", SETS["development"]),
             ("recheck", ["d0"])]
    for section, names in order if resume else [*SETS.items(), ("repeat", ["roles"])]:
        for name in names:
            for strategy in ("combined", "sequential"):
                client.tag = f"{section}-{name}-{strategy}"
                if (folder/(client.tag+".json")).exists():
                    continue
                result = analyze(source(name), settings, client, strategy=strategy,
                                 budget=Budget(output_tokens=1080 if name == "d0" else 1500, calls=6))
                (folder/(client.tag+".json")).write_text(result.model_dump_json(indent=2), encoding="utf8")
                print(client.tag, result.metrics["dispositions"], client.remaining, result.findings[:2], flush=True)
                if client.stopped or not client.usage or sum("error" in r for r in client.usage[len(previous):]) >= 5:
                    return


if __name__ == "__main__":
    if sys.argv[2:] not in (["--consent"], ["--consent", "--resume"]):
        raise SystemExit("Explicit consent required")
    run(Path(sys.argv[1]), "--resume" in sys.argv)



