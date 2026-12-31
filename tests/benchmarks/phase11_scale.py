"""Offline fidelity, profile and partial recovery checks."""
import sys
from pathlib import Path
from .phase1_run import PRIOR, read, digest, IntermediateJSONPackage, main, offline, save, analyze, Budget, controlled
from .phase11_cases import source, NEW


def run(root):
    settings = offline(draft=True)
    rows = {}
    folder = root/"scale"
    folder.mkdir()
    for name, row in read(PRIOR/"after/synthetic.json").items():
        if not name.startswith("scale-"):
            continue
        path = PRIOR/"generic-fixtures"/(name+".json")
        assert digest(path) == row["sha256"]
        pkg = IntermediateJSONPackage.model_validate_json(path.read_bytes())
        production = main.run_deterministic_prompt_stages(pkg, settings)
        assert production.traceability_passed and production.content_validation_report.passed
        assert production.compiled_prompt_markdown.encode() == (PRIOR/"after"/name/"prompt.md").read_bytes()
        targets = {req.req_id: req.statement for m in pkg.modules for req in m.requirements if req.source.page >= 6}
        r = analyze(pkg, settings, controlled, strategy="sequential")
        assert {u.parent: u.original for u in r.inventory.units if u.parent in targets} == targets
        m = r.metrics
        assert m["eligible"] == row["eligible"] and m["mandatory"] == m["mandatory_selected"]
        assert len({d.id for d in r.decisions}) == m["analyzed"] == m["units"]
        assert len(m["profile"]) == m["units"]
        rows[name] = dict(stations=len(targets), unchanged_prompt=True, sha256=row["sha256"],
                          peak_estimate=max(a["estimated_input"] for a in m["requests"]),
                          **{k:v for k,v in m.items() if k not in {"audit","requests","profile"}})
        save(folder/(name+".json"), r.model_dump(mode="json"))
        print(name,m["units"],len(targets),flush=True)
        save(root/"LONG_DOCUMENT_EVALUATION.json", rows)
    pkg = source("d0")
    group = pkg.modules[0].requirements
    rows_in = list(group)
    group[:] = [r.model_copy(update={"req_id": f"M01-REQ-{i+1:03}",
                "source":r.source.model_copy(update={"page":i//4+1})})
                for i,r in enumerate(rows_in * 30)]
    # Keep one definition and one exception, with uses spanning many groups.
    group[:] = [r for i,r in enumerate(group) if i == 0 or i == 239 or i%8 not in (0,7)]
    def simulate(data, limit):
        b = controlled(data,limit)
        for t,d in zip(data["targets"],b["decisions"]):
            if t["text"] in {rows_in[i].statement for i in (1,5)}:
                d.update(roles=["NON_INSTRUCTIONAL"], disposition="EXCLUDE_NON_INSTRUCTIONAL",
                         reason="ADMINISTRATIVE_INFORMATION")
            if t["text"] in {rows_in[i].statement for i in (2,6)}:
                d.update(roles=["REFERENCE_INFORMATION"], disposition="SUPPORTING_REFERENCE",
                         reason="REFERENCE_LOOKUP")
        return b
    cache = {}
    opts = dict(strategy="sequential", cache=cache, budget=Budget(output_tokens=1440, repairs=0))
    def outage(data,limit):
        if data["phase"] != "profile" and data["targets"][0]["id"].endswith("001/1"):
            raise TimeoutError
        return simulate(data,limit)
    failed = analyze(pkg,settings,outage,**opts)
    r = analyze(pkg,settings,simulate,**opts)
    assert failed.metrics["missing"] and r.metrics["calls"] == 1 and not r.metrics["missing"]
    assert r.metrics["units"] == len(group) == len({d.id for d in r.decisions})
    assert r.metrics["mandatory_selected"] == r.metrics["mandatory"]
    assert {"definition","exception"} <= {e.kind for e in r.understanding.relationships}
    save(folder/"mixed.json",r.model_dump(mode="json"))
    rows["mixed"] = dict(controlled_script=True, failed_missing=failed.metrics["missing"],
                         links=len(r.understanding.relationships),
                         **{k:v for k,v in r.metrics.items() if k not in {"audit","requests","profile"}})
    save(root/"LONG_DOCUMENT_EVALUATION.json", rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))

