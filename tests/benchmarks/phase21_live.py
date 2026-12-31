"""Bounded Phase 2.1 synthetic evaluation. Default execution is offline preflight."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import httpx

from src.core.config import Settings
from src.first_stage.source_obligations import QUANTITY_RE
from src.prompt_engine.training_intelligence.design import _check, _prepare, design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget, DesignProposal
from src.prompt_engine.training_intelligence.design_provider import InstructionalDesignProvider
from tests.test_phase2_design import fixture, flatten, valid_items
from .phase1_run import read, save

CORPUS = Path(__file__).with_name("phase21_instructional_cases.json")
RUBRIC = CORPUS.with_name("phase21_review_rubric.json")
ENGINE = Path("output/intelligent-training-engine")
MODEL = "gpt-5.6-luna"
CAP = DesignBudget(requests=72, estimated_input=420000, max_output=64800,
                   repair_requests=12, output_per_call=900, items_per_call=4)
INITIAL = 60


def documents():
    source = read(CORPUS)
    for variant in source["variants"]:
        for family in source["families"]:
            items = [[s.format(**variant), label, verb] for s, label, verb in family["items"]]
            yield dict(document=f'{family["id"]}-{variant["site"].lower()}', items=items)


def fingerprint(config, local):
    manifests = {}
    for directory in (ENGINE/"phase1_3b_4/run-01", ENGINE/"phase2/run-01"):
        manifest = read(directory/"SHA256.json")["files"]
        if any(sha256((directory/name).read_bytes()).hexdigest() != h for name, h in manifest.items()):
            raise ValueError(f"Archived artifact mismatch in {directory}")
        manifests[str(directory)] = len(manifest)
    sources = {}
    for doc in documents():
        pkg, _, result, labels, objectives = fixture(doc)
        sources[doc["document"]] = dict(source=result.inventory.digest,
            labels=sha256(json.dumps([labels, objectives], sort_keys=True).encode()).hexdigest())
    files = [CORPUS, RUBRIC, Path(__file__), Path("tests/test_phase2_design.py"),
             Path("src/core/llm_options.py"),
             *sorted(Path("src/prompt_engine/training_intelligence").glob("*.py"))]
    candidate = {f.as_posix(): sha256(f.read_bytes()).hexdigest() for f in files}
    prior = read(ENGINE/"phase2/run-01/INSTRUCTIONAL_BENCHMARK_RESULTS.json")["fingerprints"]["phase2"]
    if any(candidate.get(f) != h for f,h in prior.items() if "/design" in f and f.startswith("src/")):
        raise ValueError("Frozen Phase 2 agent source differs")
    from urllib.parse import urlsplit
    base = str(config.llm_base_url or "")
    endpoint = urlsplit(base)
    address = (endpoint.scheme, endpoint.hostname, endpoint.port, endpoint.path)
    return dict(model=config.llm_model, provider=config.llm_provider,
                endpoint_fingerprint=sha256(json.dumps(address).encode()).hexdigest(),
                interval=config.llm_request_interval_seconds, initial_groups=INITIAL,
                caps=CAP.model_dump(), manifests=manifests, source_splits=sources, files=candidate)


class EvaluationProvider(InstructionalDesignProvider):
    def __init__(self, settings, path):
        super().__init__(settings, CAP, consent=True)
        self.pilot_passed = False
        self.ledger = path/"ledger.json"
        self.capture = path/"transactions.json"
        self.transactions = []

    def preflight(self, request):
        body = json.loads(request.content)
        if (body.get("model") != MODEL or body.get("reasoning_effort") != "none"
                or body.get("max_completion_tokens") != CAP.output_per_call
                or "temperature" in body or not body.get("tools")):
            self.stopped = True
            raise PermissionError("Unexpected Phase 2.1 request shape")
        if not self.pilot_passed and (len(self.usage) >= 2 or self.phase == "repair"):
            raise PermissionError("Pilot allocation exhausted")
        if self.phase != "repair" and sum(r["phase"] != "repair" for r in self.usage) >= INITIAL:
            raise PermissionError("Initial allocation exhausted")
        super().preflight(request)

    def record(self, response):
        super().record(response)
        if response.status_code == 200 and self.usage[-1].get("returned_model") != MODEL:
            self.stopped = True
            raise ValueError("Provider returned a different model")

    def __call__(self, payload, limit):
        response = None
        start = len(self.usage)
        try:
            response = super().__call__(payload, limit)
            return response
        finally:
            self.transactions.append(dict(document=self.tag, repair=bool(payload["repair"]), payload=payload,
                decoded=response.model_dump(mode="json", exclude_unset=True) if response else None,
                ledger_index=start if len(self.usage) > start else None))
            save(self.capture, self.transactions)


def mock(request):
    body = json.loads(request.content)
    payload = json.loads(body["messages"][1]["content"])
    calls = [dict(id="offline", type="function", function=dict(name=body["tools"][0]["function"]["name"],
                             arguments=json.dumps({"schema_version": "1.0", "items": valid_items(payload)})))]
    return httpx.Response(200, request=request, json=dict(id="offline", created=0, model=MODEL,
        object="chat.completion", choices=[dict(index=0, finish_reason="tool_calls",
        message=dict(role="assistant", tool_calls=calls))], usage=dict(prompt_tokens=0, completion_tokens=0, total_tokens=0)))


def structured(transaction):
    fields = {"evidence_ids", "objective", "strategy", "lines", "join_previous", "introduce_early"}
    sent = [row["requirement_id"] for row in transaction["payload"]["targets"]]
    got = (transaction["decoded"] or {}).get("items", [])
    return (Counter(sent) == Counter(row["requirement_id"] for row in got)
            and all(all(row.get(field) is not None for field in fields) for row in got))


def run(meter, root):
    rows = []
    for index, doc in enumerate(documents()):
        tag = meter.tag = doc["document"]
        pkg, cfg, selection, labels, verbs = fixture(doc)
        baseline = design_instruction(pkg, cfg, selection)
        budget = CAP.model_copy(update={"repair_requests": 0}) if index == 0 else CAP
        result = design_instruction(pkg, cfg, selection, provider=meter, budget=budget)
        tx = [a for a in meter.transactions if a["document"] == tag and not a["repair"]]
        if index == 0:
            meter.pilot_passed = len(tx) == len(meter.usage) == 2 and all(structured(t) for t in tx)
            save(root/"pilot.json", dict(passed=meter.pilot_passed, requests=len(meter.usage)))
        accepted = flatten(result)
        before = {}
        for transaction in tx:
            for proposal in (transaction["decoded"] or {}).get("items", []):
                before[proposal["requirement_id"]] = proposal
        targets = _prepare(pkg, cfg, selection, None)[-1]
        final_verbs = {o.id.removeprefix("OBJ-"): o.verb for o in result.objectives}
        selected = {r.evidence_id for r in result.evidence_coverage if r.disposition == "teaching"}
        gold = {k for k,v in labels.items() if v == "teach"}
        harm = []
        point_to_unit = {p.requirement_id: u for u in result.units for p in u.points}
        for key, raw in before.items():
            if key not in targets:
                continue
            issues = _check(targets[key], DesignProposal.model_validate(raw))
            if not issues and (tuple(raw["lines"]) != accepted[key].lines or raw["objective"] != final_verbs[key]
                               or (not raw["join_previous"] and point_to_unit[key].strategy != raw["strategy"])):
                harm.append(key)
        numeric = [p for p in accepted.values() if QUANTITY_RE.search(p.original)]
        rows.append(dict(document=tag, initial_complete=sum(structured(t) for t in tx), initial_groups=len(tx),
                         planned_groups=2, teaching=[len(gold & selected), len(gold)],
                         protection=[sum(e.protected for e in result.evidence_coverage),
                                     sum(e.mandatory for e in selection.inventory.units)],
                         incorrect_exclusions=sum(e.protected and e.disposition=="excluded" for e in result.evidence_coverage),
                         additional_teaching=sorted(selected-gold),
                         genuine_conflicts_taught=sorted(selected & {k for k,v in labels.items() if v=="review"}),
                         objectives=[dict(requirement=k, expected=v, initial=before.get(k, {}).get("objective"),
                                          final=final_verbs.get(k)) for k,v in verbs.items() if v],
                         numeric=[sum(QUANTITY_RE.findall(p.original)==QUANTITY_RE.findall(" ".join(p.lines))
                                      for p in numeric),len(numeric)],
                         words=dict(source=sum(len(p.original.split()) for p in accepted.values()),
                                    proposed=sum(len(" ".join(r.get("lines") or []).split()) for r in before.values()),
                                    final=sum(len(" ".join(p.lines).split()) for p in accepted.values())),
                         exact_fallbacks=sum(c.mechanism=="source_fallback" and "lines" in c.fields
                                            for c in result.corrections),
                         harmful_changes=harm,
                         baseline=baseline.model_dump(mode="json"), final=result.model_dump(mode="json")))
        save(root/"cases.json", rows)
        print(tag, sum(structured(t) for t in tx), "/", len(tx), len(meter.usage), flush=True)
        if meter.stopped or not meter.pilot_passed:
            break
    return rows


def execute(root, live):
    cfg = Settings()
    if (cfg.llm_model, cfg.llm_provider.lower()) != (MODEL, "openai"):
        raise ValueError("The active deployment differs from the configured Luna baseline")
    meta = fingerprint(cfg, root)
    if live and meta != read(root/"preflight/fingerprints.json"):
        raise ValueError("Frozen evaluation inputs or configuration changed")
    folder = root/("live" if live else "preflight")
    folder.mkdir(parents=True)
    save(folder/"fingerprints.json", meta)
    model_cfg = cfg if live else cfg.model_copy(update={"llm_api_key": "offline-only",
        "llm_base_url": "https://offline.invalid/v1", "llm_request_interval_seconds": 0})
    provider = EvaluationProvider(model_cfg, folder)
    if live:
        run(provider, folder)
    else:
        with patch.object(provider.client.client._client, "_send_single_request", side_effect=mock):
            rows = run(provider, folder)
        assert len(rows)==30 and len(provider.usage)==INITIAL and sum(r["initial_complete"] for r in rows)==INITIAL
        save(folder/"plan.json", dict(documents=len(rows), initial=INITIAL, evidence=8*len(rows),
            teaching=sum(r["teaching"][1] for r in rows),
            estimated_input=sum(r["estimated_input"] for r in provider.usage), caps=CAP.model_dump()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--authorized-luna", action="store_true")
    args = parser.parse_args()
    execute(args.root, args.authorized_luna)
