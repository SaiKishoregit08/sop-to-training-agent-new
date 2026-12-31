"""Verify final dispositions from successful batches and recorded failed attempts offline."""
import sys
from pathlib import Path
from .phase11_cases import source
from .phase1_run import read, save, offline, analyze, Budget
from src.prompt_engine.training_intelligence.agents import Provider


class Replay(Provider):
    def __init__(self, metrics):
        self.usage = []
        self.stopped = False
        self.recorded = iter(metrics["audit"])
        self.sent = iter(metrics["transport"])
        self.pending = next(self.sent,None)

    def __call__(self,data,limit):
        stage = "repair" if data["repair"] else data["phase"]
        if not self.pending or self.pending["phase"]!=stage:
            raise PermissionError("Blocked in original evaluation")
        row = self.pending
        self.pending = next(self.sent,None)
        if "error" in row:
            raise ValueError("Recorded parse failure")
        return next(self.recorded)["raw"]


def verify(root):
    summary = {}
    for f in (root/"paired").glob("*-*.json"):
        group,name,strategy = f.stem.split("-")
        data = read(f)
        m = data["metrics"]
        client = Replay(m)
        r = analyze(source(name), offline(draft=True,llm_model=m["configured_model"]),
                    client, strategy=strategy, budget=Budget(**m["budget"]))
        assert client.pending is None and next(client.recorded,None) is None
        assert [(d.id,d.final) for d in r.decisions] == [(d["id"],d["final"]) for d in data["decisions"]]
        summary[f.stem] = dict(matched=len(r.decisions), source_match=r.inventory.digest==data["inventory"]["digest"])
    save(root/"OFFLINE_REPLAY.json",summary)
    print(len(summary),sum(r["matched"] for r in summary.values()))


if __name__ == "__main__":
    verify(Path(sys.argv[1]))

