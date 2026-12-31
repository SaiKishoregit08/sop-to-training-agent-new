"""Explicitly scoped local evaluation. Default mode is offline."""
import argparse
from collections import Counter
from pathlib import Path
import json
from src.prompt_engine.training_intelligence.agents import Provider, estimate, messages
from src.prompt_engine.training_intelligence.wire import request
from .phase1_run import (SOURCES, Settings, IntermediateJSONPackage, digest, save, read, analyze, Budget, controlled)
from .phase11_review import render
from .phase12_cases import SETS,NAMES,package

PRIOR = Path("output/intelligent-training-engine/phase1_1/run-01")
GROUPS = dict(**SETS,independent=NAMES,repeat=[NAMES[0]])
LIMITS = (56,340000,50400)


def inputs(scope):
    if scope=="synthetic":
        for group,names in GROUPS.items():
            for name in names:
                yield group+"-"+name,package(name)
    else:
        for name,path in SOURCES.items():
            if scope not in ("both",name):
                continue
            pkg=IntermediateJSONPackage.model_validate_json(path.read_bytes())
            meta=pkg.document_metadata
            pdf=Path("samples/input_sops")/Path(meta.source_filename).name
            if digest(pdf)!=meta.source_sha256:
                raise ValueError("Package source digest differs")
            yield name,pkg


def run(folder,scope,live=False,limits=None):
    folder.mkdir(parents=True)
    synthetic=scope=="synthetic"
    cfg=Settings().model_copy(update={"allow_unapproved_draft_review":synthetic})
    provider=None
    if live:
        if synthetic and digest(Path(__file__).with_name("phase12_cases.py")) != digest(folder.parent/"baseline/phase12_cases.py"):
            raise ValueError("Frozen synthetic inputs changed")
        if not limits or min(limits)<=0:
            raise PermissionError("Explicit caps required")
        if synthetic and (cfg.llm_model!="gpt-4o-mini" or any(a>b for a,b in zip(limits,LIMITS))):
            raise PermissionError("Recheck authorization")
        provider=Provider(cfg,consent=True,max_requests=limits[0],max_input=limits[1],max_output=limits[2])
        provider.ledger=folder/"ledger.json"
        provider.repair_limit=max(0,min(12,limits[0]-44)) if synthetic else 10
    summary={}
    files=[]
    for name,pkg in inputs(scope):
        charges=[]
        def simulate(data,n):
            schema,compact,_=request(data)
            charges.append((len(json.dumps(messages(compact)).encode())+
                            len(json.dumps(schema.model_json_schema()).encode()))//2+500)
            return controlled(data,n)
        if provider:
            provider.tag=name
        result=analyze(pkg,cfg,provider or simulate,budget=Budget(output_tokens=900,repairs=1))
        m=result.metrics
        m["source_type"]="Synthetic" if synthetic else "Validated JSON · matched PDF digest"
        assert result.inventory.source_json==pkg.model_dump_json()
        units={u.id:u for u in result.inventory.units if u.eligible}
        assert list(units)==[d.id for d in result.decisions]
        assert all(d.protected==tuple(f[0] for f in units[d.id].facts) for d in result.decisions)
        assert set(result.inventory.eligible_ids)<={d.parent for d in result.decisions}
        summary[name]=dict(calls=m["calls"],units=m["units"],groups=m["groups"],mandatory=m["mandatory"],
                           dispositions=m["dispositions"],estimated_input=sum(charges),protected=m["protected"],
                           retained=len(units),matched_source=True)
        files.append(folder/(name+".json"))
        files[-1].write_text(result.model_dump_json(indent=2),encoding="utf8")
        print(name,m["dispositions"],m["calls"],flush=True)
    save(folder/"summary.json",dict(documents=summary,model=cfg.llm_model,execution="live" if live else "controlled",
                                   planned_initial=sum(r["groups"] for r in summary.values()),
                                   estimated_input=sum(r["estimated_input"] for r in summary.values()),
                                   http=len(provider.usage) if provider else 0))
    render(folder,files)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("scope",choices=["both",*SOURCES,"synthetic"])
    p.add_argument("--authorize",choices=["both",*SOURCES,"synthetic"])
    p.add_argument("--limits",nargs=3,type=int)
    a=p.parse_args()
    if a.authorize and a.authorize!=a.scope:
        p.error("Authorization scope must match exactly")
    run(a.folder,a.scope,bool(a.authorize),a.limits)
