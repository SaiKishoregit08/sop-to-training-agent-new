"""Offline Phase 1.3B comparison. The replay provider has no HTTP client."""
import sys
from collections import Counter
from pathlib import Path

from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase1_control import controlled
from tests.benchmarks.phase1_run import VIEWS, read, save, digest
from tests.benchmarks.phase12_cases import expected, package
from tests.benchmarks.phase12_run import GROUPS
from tests.benchmarks.phase12_score import score
from tests.test_phase13b import choice, sample
from src.prompt_engine.training_intelligence.wire import request_v2


class RecordedProvider(Provider):
    def __init__(self, transactions, repair_slots):
        self.protocol = "1.0"
        self.usage = []
        self.stopped = False
        self.records = {(tuple(t["targets"]), bool(t["attempt"])): t for t in transactions}
        self.repair_slots = repair_slots
        self.misses = 0

    def __call__(self, data, limit):
        repair = bool(data["repair"])
        ids = tuple(t["id"] for t in data["targets"])
        if repair:
            if not self.repair_slots:
                raise PermissionError("Replay repair allocation exhausted")
            self.repair_slots -= 1
        row = self.records.get((ids, repair))
        if row is None:
            self.misses += 1
            raise PermissionError("No exact recorded response for these targets")
        if row["returned"] is None:
            raise ValueError("Recorded provider or parsing failure")
        return row["returned"]


def compare(out):
    historical = Path("output/intelligent-training-engine/phase1_2b/run-01")
    reference = read(historical/"MODEL_COMPARISON.json")["luna"]["metrics"]
    totals, events = {}, []
    settings = offline(draft=True, llm_model="gpt-5.6-luna")
    for cohort, names in GROUPS.items():
        if cohort == "repeat":
            continue
        rows, misses, slots = [], 0, 4
        for name in names:
            document = cohort+"-"+name
            capture = read(historical/"no-reasoning"/(document+".json"))
            pkg = package(name)
            assert capture["inventory"]["source_json"] == pkg.model_dump_json()
            metrics = capture["metrics"]
            options = {**metrics["budget"], "repairs": 0}
            before = analyze(pkg, settings, RecordedProvider(metrics["transactions"], 0),
                             budget=Budget(**options), corrections=False)
            no_repair = analyze(pkg, settings, RecordedProvider(metrics["transactions"], 0),
                                budget=Budget(**options), corrections=True, allow_fallback=False)
            provider = RecordedProvider(metrics["transactions"], slots)
            after = analyze(pkg, settings, provider, budget=Budget(**metrics["budget"]), corrections=True)
            for transaction in after.metrics["transactions"]:
                if transaction["attempt"]:
                    assert not set(transaction["targets"]).intersection(transaction["before"])
            slots = provider.repair_slots
            misses += provider.misses
            events.extend(dict(document=document, **e.model_dump(mode="json")) for e in after.corrections)
            for old, base, no, corrected in zip(capture["decisions"], before.decisions,
                                                no_repair.decisions, after.decisions, strict=True):
                assert old["id"] == base.id == no.id == corrected.id
                assert not corrected.mandatory or corrected.final not in {
                    "EXCLUDE_NON_INSTRUCTIONAL", "SUPPORTING_REFERENCE"}
                rows.append(dict(id=corrected.id, document=document, mandatory=corrected.mandatory,
                                 expected=expected(name, corrected.parent),
                                 raw=VIEWS[base.proposed.disposition] if base.proposed else "missing",
                                 original=VIEWS[old["final"]], pre_repair=VIEWS[base.final],
                                 no_repair=VIEWS[no.final], corrected=VIEWS[corrected.final]))
        scores = {k: score(rows,k) for k in ("raw","original","pre_repair","no_repair","corrected")}
        assert scores["original"]["correct"] == reference[cohort]["final"]["correct"]
        totals[cohort] = dict(scores=scores, rows=rows, unmatched_replay_attempts=misses,
                              repair_slots_consumed=4-slots)
    dataset = Path(__file__).with_name("phase13b_blind_v1.json")
    blind = []
    for document in read(dataset):
        pkg = package("d0")
        labels = {}
        for req, (text, label) in zip(pkg.modules[0].requirements, document["items"], strict=True):
            req.statement = text
            labels[req.req_id] = label
        result = analyze(pkg, settings, controlled, corrections=True)
        for decision in result.decisions:
            blind.append(dict(id=decision.id, document=document["document"], mandatory=decision.mandatory,
                              final=VIEWS[decision.final], expected=labels[decision.parent]))
    pkg, grounding = sample()

    def no_provider(*args):
        raise TimeoutError("Synthetic provider outage")

    recovered = analyze(pkg, settings, no_provider, grounding=grounding, corrections=True, budget=Budget(repairs=0))
    no_fallback = analyze(pkg, settings, no_provider, grounding=grounding, corrections=True,
                          budget=Budget(repairs=0), allow_fallback=False)
    handoff = build_handoff(pkg, settings, recovered, grounding=grounding)

    def corrupt_limit(data, limit):
        _, compact, expand = request_v2(data)
        return expand({"items": [choice(t["id"], t["text"].replace("65", "70"))
                                  for t in compact["targets"]]}, {})

    numerical = analyze(pkg, settings, corrupt_limit, grounding=grounding, corrections=True)
    events.extend(dict(document="synthetic-incorrect-quantity", **e.model_dump(mode="json"))
                  for e in numerical.corrections)
    events.extend(dict(document="synthetic-verified-outage", **e.model_dump(mode="json")) for e in recovered.corrections)
    combined = [row for cohort in totals.values() for row in cohort["rows"]]
    aggregate = {field: score(combined, field) for field in
                 ("raw", "original", "pre_repair", "no_repair", "corrected")}
    changes = dict(improved=sum(r["original"] != r["expected"] == r["corrected"] for r in combined),
                   regressed=sum(r["original"] == r["expected"] != r["corrected"] for r in combined))
    save(out/"BENCHMARK_RESULTS.json", dict(replay=totals, aggregate=aggregate, changes=changes,
         report_type="offline only", live="pending",
         provider_usage=dict(http=0,input=0,output=0,cost=0), historical_parsing=[30,42],
         new_holdout=dict(version="1.0",digest=digest(dataset),evaluation="scripted provider only",
                          metrics=score(blind,"final"),rows=blind),
         fallback=dict(kind="synthetic verified claim fixture", with_fallback=[d.final for d in recovered.decisions],
                      without_fallback=[d.final for d in no_fallback.decisions],
                      handoff=handoff.model_dump(mode="json"))))
    save(out/"CORRECTION_EVENT_LOG.json",events)
    for cohort, result in totals.items():
        print(cohort, {k:v["correct"] for k,v in result["scores"].items()})
    print("events",Counter((r["mechanism"],r["revalidated"]) for r in events))


if __name__=="__main__":
    compare(Path(sys.argv[1]))

