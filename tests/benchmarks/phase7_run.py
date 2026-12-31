"""Phase 7 offline evaluation and live preflight. Everything runs on this computer with a scripted model.

The results measure the integration: routing, source fidelity, correction, reuse, failure handling and cost. They say
nothing about how well a real model performs. Outputs are scored against the authored SOP text and frozen labels.

    python -m tests.benchmarks.phase7_run fidelity OUT [--share 1/3]     every SOP, without AI and with the scripted model
    python -m tests.benchmarks.phase7_run routing OUT                    every output combination and input type
    python -m tests.benchmarks.phase7_run faults OUT [--share 1/3]       one fault per run, four ways of handling it
    python -m tests.benchmarks.phase7_run recovery OUT                   budgets, cancel and resume, crashes, branch failure
    python -m tests.benchmarks.phase7_run performance OUT                time, memory, storage, reuse and parallel runs
    python -m tests.benchmarks.phase7_run preflight OUT                  exact request inventory for a live evaluation
    python -m tests.benchmarks.phase7_run report OUT                     merge the parts into SUMMARY.json
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from importlib.metadata import version
from itertools import combinations
import json
from pathlib import Path
import platform
import re
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from src.shadow.master import Inputs, Master, Request, candidate
from src.shadow.master_adapters import Adapters
from src.shadow.master_contracts import ProviderBudget
from src.shadow.provider_ledger import MODEL, OUTPUT_LIMIT
from tests.benchmarks.phase7.scripted_model import ALL_LABELS, DOCUMENTS, HOLDOUT, ScriptedModel, pdf, unnumbered

ALL = ("static", "interactive", "assessment", "narration")
AGENTS = ("first_stage", "selection", "instruction", "presentation", "narration", "assessment")
AMPLE = ProviderBudget(requests=120, repair_requests=20, estimated_input=900_000, max_output=300_000)
DELIVERED = tuple(name for name, row in ALL_LABELS.items() if row["outcome"] == "delivered")
QUANTITY = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?\s?(?:°C|%|mbar|bar|rpm|mL|µS/cm|µm|N·m|m²|mg|g|minutes?|hours?|days?|weeks?|months?|years?)(?![\w/])")


def ask(outputs=ALL, **options):
    options.setdefault("assessment_scope", "instructional_design")
    if options.get("ai"):
        options.setdefault("provider_budget", AMPLE)
    return Request(version="1.3", outputs=outputs, **options)


def load(master, run, stage):
    return master.store.artifact(run.id, run.stages[stage].artifact.digest)


@contextmanager
def workspace(*names):
    with TemporaryDirectory(prefix="phase7-") as folder:
        root = Path(folder)
        for name in names:
            (root / name).mkdir()
        yield root


# Independent scoring --------------------------------------------------------------------------------------------------
def flat(text):
    return " ".join(text.split())


def authored(name):
    """The SOP as its author wrote it: one entry per section with its sentences and table rows."""
    out = []
    for number, title, _, rows in DOCUMENTS[name]["sections"]:
        tables = [list(zip(table[0], cells, strict=True)) for table in rows if isinstance(table, list) for cells in table[1:]]
        out.append(dict(section=f"{number} {title}", sentences=[s for row in rows if isinstance(row, str)
                                                               for s in re.split(r"(?<=[.])\s+(?=[A-Z])", unnumbered(row))],
                        tables=["; ".join(f"{head}: {cell}" for head, cell in row) for row in tables]))
    return out


def is_source(name, text):
    """True when the text is one or more complete, adjacent source sentences or one complete table row."""
    text = flat(text)
    for section in authored(name):
        if text in section["tables"]:
            return True
        rows = section["sentences"]
        if any(text == " ".join(rows[start:end]) for start in range(len(rows)) for end in range(start + 1, len(rows) + 1)):
            return True
    return False


def prompt_text(value):
    return flat(re.sub(r"\\([^\w\s])", r"\1", value["prompt"]).replace("\n> ", " "))


def grade(name, quiz):
    """Check every answer against the authored text, and every wrong option for being accidentally right."""
    result = Counter(questions=0, right=0)
    problems = []
    learner = json.dumps(quiz["learner_quiz"], ensure_ascii=False)
    for question, key in zip(quiz["learner_quiz"]["items"], quiz["answer_key"]["items"], strict=True):
        stem, answer = question["question"], key["correct_answers"][0]
        result["questions"] += 1
        if question["question_type"] == "short_answer":
            right = is_source(name, answer.split(" | ")[0])
        elif "_____" in stem:
            sentence = stem.split("requirement? ", 1)[-1]
            right = is_source(name, sentence.replace("_____", answer)) and not any(
                is_source(name, sentence.replace("_____", option)) for option in question["options"] if option != answer)
        else:  # "If X, which complete response does the SOP require?"
            trigger = stem.split(", which complete", 1)[0]
            right = is_source(name, f"{trigger}, {answer}" + ("" if answer.endswith(".") else "."))
        right = right and len(set(question["options"])) == len(question["options"])
        result["right"] += right
        if not right:
            problems.append(dict(question=stem, answer=answer))
        if answer in stem:
            problems.append(dict(question=stem, answer="shown in the question"))
    stems = [question["question"] for question in quiz["learner_quiz"]["items"]]
    result["repeated"] = len(stems) - len(set(stems))
    result["internal_references"] = sum(bool(re.search(r"M0\d-REQ|item Q\d", stem)) for stem in stems)
    result["leaked_answers"] = int("correct_answers" in learner or "explanation" in learner)
    return dict(result), problems


def score(master, run, name):
    """Count label facts, unsupported quantities, question mistakes and missing draft markings in delivered outputs."""
    labels, source = ALL_LABELS[name], " ".join(" ".join((*row["sentences"], *row["tables"])) for row in authored(name))
    known = {flat(match[0]).replace(" ", "") for match in QUANTITY.finditer(source)}
    out = dict(duties=[0, 0], table_rows=[0, 0], critical=[0, 0], missing=[], unsupported=[], unmarked=[], questions_in_prompt=0)
    texts = {}
    for stage in ("static", "interactive"):
        if stage in run.delivered:
            value = load(master, run, stage)
            texts[stage] = prompt_text(value)
            for kind, facts in (("duties", labels.get("mandatory", ())), ("table_rows", ["; ".join(
                    f"{head}: {cell}" for head, cell in row) for part in DOCUMENTS[name]["sections"] for table in part[3]
                    if isinstance(table, list) for row in (zip(table[0], cells) for cells in table[1:])])):
                for fact in facts:
                    found = flat(fact) in texts[stage]
                    out[kind][0] += found
                    out[kind][1] += 1
                    if not found:
                        out["missing"].append(f"{stage}: {fact}")
            if "INTERNAL REVIEW" not in value["prompt"]:
                out["unmarked"].append(stage)
            out["questions_in_prompt"] += len(re.findall(r"\?\s*$", value["prompt"], re.M))
    if "narration" in run.delivered:
        value = load(master, run, "narration")
        texts["narration"] = flat(" ".join(row["text"] for row in value["segments"]))
    for stage, text in texts.items():
        for fact in labels.get("critical", ()):
            found = fact.casefold() in text.casefold()
            out["critical"][0] += found
            out["critical"][1] += 1
            if not found:
                out["missing"].append(f"{stage}: {fact}")
        out["unsupported"] += sorted({f"{stage}: {match[0]}" for match in QUANTITY.finditer(text)
                                      if flat(match[0]).replace(" ", "") not in known})
    if "assessment" in run.delivered:
        quiz = load(master, run, "assessment")
        out["assessment"], out["assessment_problems"] = grade(name, quiz)
        if quiz["status"] != "DRAFT_REVIEW_ONLY":
            out["unmarked"].append("assessment")
    return out


def outcome(run):
    problem = next((f.code for row in run.stages.values() for f in row.findings if row.state in {"waiting_review", "failed"}), None)
    return dict(status=run.status, delivered=list(run.delivered), reason=problem, requests=run.provider.requests,
                repairs=run.provider.repairs, denied=run.provider.denied, input_tokens=run.provider.input_tokens,
                output_tokens=run.provider.output_tokens,
                corrections=[dict(owner=c.owner, code=c.code, mechanism=c.mechanism, scope=list(c.scope), regenerated=list(c.regenerated),
                                  preserved=list(c.preserved), revalidated=c.revalidated) for c in run.corrections])


# Parts ----------------------------------------------------------------------------------------------------------------
def fidelity(share):
    rows = []
    for index, (name, labels) in enumerate(ALL_LABELS.items()):
        if index % share[1] != share[0]:
            continue
        for ai in (False, True):
            with workspace("w") as root:
                master, model = Master(root / "w"), ScriptedModel()
                started = perf_counter()
                run = master.run(ask(ai=AGENTS) if ai else ask(category=labels["category"]), Inputs(pdf=pdf(name)),
                                 access=model.access() if ai else None)
                row = dict(document=name, set="holdout" if name in HOLDOUT else "development", ai=ai, expected=labels["outcome"],
                           expected_reason=labels.get("reason"), seconds=round(perf_counter() - started, 2), **outcome(run))
                row["as_expected"] = (run.status == "verified" and run.delivered == ALL if labels["outcome"] == "delivered"
                                      else not run.delivered and row["reason"] == labels["reason"])
                if run.delivered:
                    row["score"] = score(master, run, name)
                rows.append(row)
    return {"runs": rows}


NEEDS = {"static": {"source", "selection", "instruction", "presentation", "static"},
         "interactive": {"source", "selection", "instruction", "presentation", "interactive"},
         "narration": {"source", "selection", "instruction", "presentation", "narration"}}
SCOPES = {"sop_knowledge": {"source", "assessment"}, "training_selection": {"source", "selection", "assessment"},
          "instructional_design": {"source", "selection", "instruction", "assessment"}}


@contextmanager
def recorded_agents():
    calls, invoke = [], Adapters.invoke

    def record(self, stage, values, **options):
        calls.append(stage)
        return invoke(self, stage, values, **options)

    Adapters.invoke = record
    try:
        yield calls
    finally:
        Adapters.invoke = invoke


def routing(_):
    from tests.test_phase4_master import deck
    from tests.test_phase7_hybrid import signed
    rows = []

    def check(kind, outputs, expected, inputs, **options):
        with workspace("w") as root, recorded_agents() as calls:
            run = Master(root / "w").run(ask(outputs, **options), inputs)
            rows.append(dict(input=kind, outputs=list(outputs), scope=options.get("assessment_scope"), expected=sorted(expected),
                             ran=sorted(calls), delivered=list(run.delivered), status=run.status,
                             exact=sorted(calls) == sorted(expected) and set(run.delivered) == set(outputs)))

    source = Inputs(pdf=pdf("sample-courier"))
    with workspace("seed") as root:
        master = Master(root / "seed")
        seed = master.run(ask(category="T05-04"), source)
        handoff = {stage: load(master, seed, stage) for stage in ("selection", "instruction", "presentation")}
    for size in range(1, 5):
        for outputs in combinations(ALL, size):
            needed = set().union(*(NEEDS.get(item, SCOPES["sop_knowledge"]) for item in outputs))
            check("Intermediate JSON", outputs, needed, Inputs(package=signed()), assessment_scope="sop_knowledge")
            if size in {1, 4}:
                check("PDF", outputs, needed, source, assessment_scope="sop_knowledge", category="T05-04")
    for scope, needed in SCOPES.items():
        check("PDF", ("assessment",), needed, source, assessment_scope=scope, category="T05-04")
    check("PowerPoint file", ("narration",), {"narration"}, Inputs(pptx=deck()))
    # A supplied, verified handoff replaces the agent that would have produced it.
    for stage in ("selection", "instruction", "presentation"):
        supplied = Inputs(pdf=source.pdf, **{key: handoff[key] for key in list(handoff)[:list(handoff).index(stage) + 1]})
        check(f"PDF with {stage} handoff", ("static",), NEEDS["static"] - set(list(handoff)[:list(handoff).index(stage) + 1]),
              supplied, category="T05-04")
    return {"runs": rows}


# (agent, tool or agent name used to address the reply, occurrence, fault). Extraction faults rotate over the sections.
FAULTS = [("first_stage", "LLMClassificationResponse", 1, "schema"),
          *(("first_stage", "ChunkRequirementsResponse", None, fault) for fault in ("wrong_number", "empty", "exclude", "invalid_json", 500)),
          *(("selection", "selection", 1, fault) for fault in ("missing", "foreign", "invalid_json", "timeout")),
          *(("instruction", "instruction", 1, fault) for fault in ("changed_number", "missing", "foreign", 500)),
          *((agent, agent, 1, fault) for agent in ("presentation", "narration", "assessment")
            for fault in ("missing", "invalid_option", "stale", "timeout"))]
CHAIN = {"source": set(ALL), "selection": set(ALL), "instruction": set(ALL), "presentation": {"static", "interactive", "narration"},
         **{stage: {stage} for stage in ALL}}


def items_of(tool, reply):
    """The separately checkable decisions in one model reply."""
    if tool in {"IndexedTrainingSelection", "DesignResponses"}:
        return [json.dumps(item, sort_keys=True) for item in reply["items"]]
    if tool == "ChunkRequirementsResponse":
        return [json.dumps(item, sort_keys=True) for item in reply["requirements"]]
    if "decisions" in reply:
        return [json.dumps([reply["request_id"], key, value]) for key, value in reply["decisions"].items()]
    return [json.dumps([key, value], sort_keys=True) for key, value in reply.items()]


def raw_quality(model):
    """Compare each first reply with the reply the same request gets without a fault."""
    right = total = 0
    clean = ScriptedModel()
    for (tool, body), (_, fault, answer) in zip(model.first, model.first_replies, strict=True):
        good = items_of(tool, clean.answer(tool, body, None))
        try:
            got = items_of(tool, json.loads(answer)) if answer and not isinstance(fault, int) and fault not in {"timeout", "refusal"} else []
        except ValueError:
            got = []
        total += max(len(good), len(got))
        right += sum((Counter(good) & Counter(got)).values())
    return right, total


class Matched(ScriptedModel):
    """Keep the first reply to every initial request, so all four ways of handling start from the same proposals."""
    def __init__(self, faults):
        super().__init__(faults)
        self.first, self.first_replies = [], []

    def __call__(self, request):
        before, body = len(self.replies), json.loads(request.content)
        tool, content = body["tools"][0]["function"]["name"], body["messages"]
        repair = len(content) > 2 or bool(content[1]["content"].startswith("{") and json.loads(content[1]["content"]).get("repair"))
        try:
            return super().__call__(request)
        finally:
            if not repair:
                self.first.append((tool, body))
                self.first_replies.append(self.replies[-1] if len(self.replies) > before else (tool, "timeout", None))


def faults(share):
    rows, cases = [], [(name, spec) for d, name in enumerate(DELIVERED) for f, spec in enumerate(FAULTS) if (d + f) % 3 == 0]
    for number, (name, (agent, target, occurrence, fault)) in enumerate(cases):
        if number % share[1] != share[0]:
            continue
        sections = len(DOCUMENTS[name]["sections"])
        occurrence = occurrence or number % sections + 1
        row = dict(document=name, agent=agent, fault=str(fault), occurrence=occurrence)
        for way, repairs in (("deterministic", 0), ("full", AMPLE.repair_requests)):
            with workspace("w") as root:
                master, model = Master(root / "w"), Matched({(target, occurrence): fault})
                run = master.run(ask(ai=AGENTS, provider_budget=AMPLE.model_copy(update={"repair_requests": repairs})),
                                 Inputs(pdf=pdf(name)), access=model.access())
                row[way] = dict(outcome(run), score=score(master, run, name))
                row[f"{way}_first_replies"] = sha256(json.dumps(model.first_replies, sort_keys=True).encode()).hexdigest()
                if way == "full":
                    right, total = raw_quality(model)
                    row["raw"] = dict(right=right, items=total)
                    owners = {c.owner for c in run.corrections} | {
                        "source" if key == "first_stage" else key for key, value in run.provider.by_agent.items() if value["repairs"]}
                    touched = set().union(*(CHAIN[owner] for owner in owners)) if owners else set()
                    # Without any correction, an output that depends on a rejected proposal cannot be delivered.
                    row["validated_only"] = [stage for stage in run.delivered if stage not in touched]
        rows.append(row)
    return {"runs": rows}


def comparable(master, run):
    """Delivered content without time stamps, so two runs can be compared exactly."""
    out = {}
    for stage in run.delivered:
        value = load(master, run, stage)
        out[stage] = (value["prompt"] if "prompt" in value else [row["text"] for row in value["segments"]] if "segments" in value
                      else [value["learner_quiz"]["items"], value["answer_key"]["items"]])
    return out


def recovery(_):
    from tests.test_phase7_hybrid import CROSS, change
    rows, name = [], "centrifuge-operation"
    source, category = Inputs(pdf=pdf(name)), ALL_LABELS[name]["category"]

    def note(kind, case, ok, **details):
        rows.append(dict(kind=kind, case=case, ok=bool(ok), **details))

    with workspace("reference") as root:
        master, model = Master(root / "reference"), ScriptedModel()
        good = master.run(ask(ai=AGENTS), source, access=model.access())
        reference, sent = comparable(master, good), len(model.sent)
    for requests in (1, 2, 4, 8, 12):
        with workspace("w") as root:
            master, model = Master(root / "w"), ScriptedModel()
            run = master.run(ask(ai=AGENTS[1:], category=category, provider_budget=ProviderBudget(
                requests=requests, repair_requests=0, estimated_input=900_000, max_output=300_000)), source, access=model.access())
            result = score(master, run, name)
            note("budget", f"{requests} requests allowed", run.delivered == ALL and len(model.sent) <= requests and not result["missing"],
                 sent=len(model.sent), fallbacks=sum(c.mechanism == "verified_fallback" for c in run.corrections))
    for stop in range(2, sent, max(1, sent // 6)):
        with workspace("w") as root:
            master, model, run_id = Master(root / "w"), ScriptedModel(), uuid4()
            first = master.run(ask(ai=AGENTS), source, execution_id=run_id, access=model.access(), cancelled=lambda: len(model.sent) >= stop)
            at_stop = len(model.sent)
            final = master.run(ask(ai=AGENTS), source, execution_id=run_id, access=model.access())
            bodies = [json.dumps(body, sort_keys=True) for _, body in model.sent]
            note("cancel and resume", f"stopped after {stop} of {sent} requests",
                 first.status == "cancelled" and at_stop == stop and final.status == "verified"
                 and comparable(master, final) == reference and len(bodies) == len(set(bodies)), sent_in_total=len(bodies))
    consult = Adapters.consult
    for stage in ("selection", "instruction", "presentation", "narration", "assessment"):
        with workspace("w") as root:
            master, model, run_id = Master(root / "w"), ScriptedModel(), uuid4()

            def interrupt(self, current, values, stage=stage):
                value = consult(self, current, values)
                if current == stage:
                    raise KeyboardInterrupt
                return value

            Adapters.consult = interrupt
            try:
                master.run(ask(ai=AGENTS), source, execution_id=run_id, access=model.access())
                crashed = False
            except KeyboardInterrupt:
                crashed = True
            finally:
                Adapters.consult = consult
            final = master.run(ask(ai=AGENTS), source, execution_id=run_id, access=model.access())
            bodies = [json.dumps(body, sort_keys=True) for _, body in model.sent]
            note("process killed", f"after {stage} answered", crashed and final.status == "verified" and comparable(master, final) == reference
                 and len(bodies) == len(set(bodies)) and final.provider.replayed > 0, replayed=final.provider.replayed)
    invoke, verify, restore = Adapters.invoke, Adapters.verify, Adapters.restore
    for broken in ALL:
        def fail(self, stage, values, broken=broken, **options):
            if stage == broken:
                raise RuntimeError("scripted branch failure")
            return invoke(self, stage, values, **options)

        Adapters.invoke = fail
        try:
            with workspace("w") as root:
                run = Master(root / "w").run(ask(category=category), source)
                note("one branch fails", broken, run.status == "partial" and set(run.delivered) == set(ALL) - {broken})
        finally:
            Adapters.invoke = invoke
    with workspace("reference") as root:  # The no-AI reference for faults that slipped past their own gate.
        master = Master(root / "reference")
        plain = comparable(master, master.run(ask(category="T05-01"), Inputs(pdf=pdf("glovebox-operation"))))
    for owner, path, new, dependents in CROSS:
        missed = []

        def corrupt(self, stage, values, **options):
            value = invoke(self, stage, values, **options)
            if stage == owner and not missed:
                change(value, path, new)
            return value

        def lenient(self, stage, value, values):
            if stage == owner and not missed:
                missed.append(stage)
                return None
            return verify(self, stage, value, values)

        Adapters.invoke, Adapters.verify = corrupt, lenient
        try:
            with workspace("w") as root:
                master = Master(root / "w")
                run = master.run(ask(category="T05-01"), Inputs(pdf=pdf("glovebox-operation")))
                event = run.corrections[-1] if run.corrections else None
                note("fault missed by its own gate", f"{owner}: {'/'.join(map(str, path))}",
                     run.status == "verified" and event and event.owner == owner and set(event.regenerated) == dependents
                     and comparable(master, run) == plain,
                     regenerated=list(event.regenerated) if event else None, preserved=list(event.preserved) if event else None)
        finally:
            Adapters.invoke, Adapters.verify, Adapters.restore = invoke, verify, restore
    return {"runs": rows, "requests_without_fault": sent}


def peak_memory_mb():
    if sys.platform != "win32":
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), *((name, ctypes.c_size_t) for name in (
            "peak", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile"))]

    value = Counters(cb=ctypes.sizeof(Counters))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(value), value.cb)
    return round(value.peak / 1024 ** 2)


def performance(_):
    rows = []
    names = ("glovebox-operation", "needle-cleaning", "centrifuge-operation")
    with workspace("warm") as root:  # Imports and font loading are not part of a run.
        Master(root / "warm").run(ask(category="T05-01"), Inputs(pdf=pdf("glovebox-operation")))
    for name in names:
        with workspace("plain", "ai") as root:
            plain, ai = Master(root / "plain"), Master(root / "ai")
            timed = {}

            def clock(label, action):
                started = perf_counter()
                run = action()
                timed[label] = round(perf_counter() - started, 2)
                return run

            source, model = Inputs(pdf=pdf(name)), ScriptedModel()
            first = clock("without_ai", lambda: plain.run(ask(category=ALL_LABELS[name]["category"]), source))
            again = clock("reused", lambda: plain.run(ask(category=ALL_LABELS[name]["category"], reuse=first.id), source))
            hybrid = clock("scripted_ai", lambda: ai.run(ask(ai=AGENTS), source, access=model.access()))
            before = len(model.sent)
            repeat = clock("scripted_ai_reused", lambda: ai.run(ask(ai=AGENTS, reuse=hybrid.id), source, access=model.access()))
            size = lambda folder: sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
            rows.append(dict(document=name, seconds=timed, stage_seconds={k: round(v.seconds, 3) for k, v in first.stages.items() if v.artifact},
                             storage_kb={"without_ai": round(size(plain.store.run(first.id)) / 1024), "scripted_ai": round(size(ai.store.run(hybrid.id)) / 1024)},
                             reused_stages=sum(row.reuse == "compatible_execution" for row in again.stages.values()),
                             stages=sum(row.artifact is not None for row in again.stages.values()),
                             requests=before, requests_when_reused=len(model.sent) - before,
                             input_tokens=hybrid.provider.input_tokens, output_tokens=hybrid.provider.output_tokens,
                             same_content=comparable(plain, first) == comparable(plain, again) and comparable(ai, hybrid) == comparable(ai, repeat)))
    with workspace("one", "two", "three") as root:  # Two at a time, as the API runs them, in separate workspaces.
        def work(item):
            folder, name = item
            master = Master(root / folder)
            run = master.run(ask(ai=AGENTS), Inputs(pdf=pdf(name)), access=ScriptedModel().access())
            result = score(master, run, name)
            return run.status == "verified" and not result["missing"] and not result["unsupported"]

        started = perf_counter()
        with ThreadPoolExecutor(2) as pool:
            correct = list(pool.map(work, zip(("one", "two", "three"), names)))
        parallel = dict(runs=len(correct), correct=sum(correct), seconds=round(perf_counter() - started, 2))
    return {"runs": rows, "parallel": parallel, "peak_memory_mb": peak_memory_mb()}


def preflight(_):
    """Count exact requests and worst-case reservations with the SDK mock. Synthetic documents only. Nothing is sent."""
    documents, shapes = [], Counter()
    for name in ALL_LABELS:
        with workspace("w") as root:
            master, model, run_id = Master(root / "w"), ScriptedModel(), uuid4()
            run = master.run(ask(ai=AGENTS), Inputs(pdf=pdf(name)), execution_id=run_id, access=model.access())
            book = json.loads((master.store.run(run_id) / "provider-ledger.json").read_text("utf-8"))
        for tool, body in model.sent:
            shapes[(tool, body["model"], body["reasoning_effort"], body["max_completion_tokens"], "temperature" in body, "stream" in body)] += 1
        documents.append(dict(document=name, set="holdout" if name in HOLDOUT else "development", sha256=sha256(pdf(name)).hexdigest(),
                              expected=ALL_LABELS[name]["outcome"], delivered=len(run.delivered), requests=len(book["rows"]),
                              by_agent=dict(Counter(row["agent"] for row in book["rows"])),
                              reserved_input=sum(row["estimated_input"] for row in book["rows"]),
                              reserved_output=sum(row["reserved_output"] for row in book["rows"]),
                              largest_request=max(row["estimated_input"] for row in book["rows"])))
    return {"documents": documents, "output_limit_per_request": OUTPUT_LIMIT,
            "request_shapes": [dict(tool=k[0], model=k[1], reasoning_effort=k[2], max_completion_tokens=k[3], temperature=k[4], stream=k[5], count=n)
                               for k, n in sorted(shapes.items())]}


def percent(done, total):
    return None if not total else round(100 * done / total, 1)


def report(folder):
    """Merge the parts and calculate every offline gate. A gate without evidence is reported as not measured."""
    def read(part):
        merged = {"runs": []}
        for path in sorted(folder.glob(f"{part}*.json")):
            value = json.loads(path.read_text("utf-8"))
            merged = {**merged, **value, "runs": merged["runs"] + value.get("runs", [])}
        return merged

    parts = {part: read(part) for part in ("fidelity", "routing", "faults", "recovery", "performance", "preflight")}
    good = [row for row in parts["fidelity"]["runs"] if "score" in row]
    everything = good + [dict(row[way], document=row["document"]) for row in parts["faults"]["runs"] for way in ("deterministic", "full")]
    total = lambda rows, key, part: sum(row["score"][key][part] for row in rows)
    questions = lambda rows, key: sum(row["score"].get("assessment", {}).get(key, 0) for row in rows)
    routes = parts["routing"]["runs"]
    ways = {}
    cases = parts["faults"]["runs"]
    if cases:
        asked = len(cases) * len(ALL)
        ways = {
            "raw_ai_proposals": dict(right_items=sum(r["raw"]["right"] for r in cases), items=sum(r["raw"]["items"] for r in cases)),
            "validated_only": dict(outputs=sum(len(r["validated_only"]) for r in cases), requested=asked),
            **{name: dict(outputs=sum(len(r[way]["delivered"]) for r in cases), requested=asked,
                          fully_recovered=sum(r[way]["status"] == "verified" and not r[way]["score"]["missing"] for r in cases), cases=len(cases),
                          unsupported=sum(len(r[way]["score"]["unsupported"]) for r in cases),
                          extra_requests=sum(r[way]["repairs"] for r in cases))
               for name, way in (("deterministic_correction", "deterministic"), ("full_hybrid_correction", "full"))},
            "same_first_replies": all(r["deterministic_first_replies"] == r["full_first_replies"] for r in cases)}
    stopped = [row for row in parts["fidelity"]["runs"] if row["expected"] == "stopped"]
    gates = {
        "routing_exact_percent": percent(sum(row["exact"] for row in routes), len(routes)),
        "unnecessary_agent_runs": sum(len(set(row["ran"]) - set(row["expected"])) for row in routes),
        "documents_as_expected_percent": percent(sum(row["as_expected"] for row in parts["fidelity"]["runs"]), len(parts["fidelity"]["runs"])),
        "mandatory_duties_delivered_percent": percent(total(good, "duties", 0) + total(good, "table_rows", 0), total(good, "duties", 1) + total(good, "table_rows", 1)),
        "critical_facts_percent": percent(total(good, "critical", 0), total(good, "critical", 1)),
        "critical_facts_under_faults_percent": percent(total(everything, "critical", 0), total(everything, "critical", 1)),
        "unsupported_quantities": sum(len(row["score"]["unsupported"]) for row in everything),
        "assessment_answers_right_percent": percent(questions(everything, "right"), questions(everything, "questions")),
        "assessment_leaks": questions(everything, "leaked_answers"),
        "faults_recovered_percent": percent(ways["full_hybrid_correction"]["fully_recovered"], len(cases)) if cases else None,
        "recovery_cases_percent": percent(sum(row["ok"] for row in parts["recovery"]["runs"]), len(parts["recovery"]["runs"])),
        "unmarked_outputs": sum(len(row["score"]["unmarked"]) for row in everything),
        "questions_inside_prompts": sum(row["score"]["questions_in_prompt"] for row in everything),
        "problem_documents_stopped": f"{sum(row['as_expected'] for row in stopped)} of {len(stopped)}",
        "first_pass_structured_output_percent": "not measured: needs the authorized live evaluation",
    }
    return dict(candidate=candidate(), model=MODEL, transport="scripted, nothing sent", python=platform.python_version(),
                libraries={name: version(name) for name in ("openai", "instructor", "httpx", "pydantic", "PyMuPDF", "fastapi")},
                counts={"documents": len(ALL_LABELS), "delivered_documents": len(DELIVERED), "fault_cases": len(cases), "routes": len(routes),
                        "recovery_cases": len(parts["recovery"]["runs"]), "questions_graded": questions(everything, "questions"),
                        "critical_facts_checked": total(everything, "critical", 1)},
                gates=gates, four_ways_of_handling_the_same_faulty_replies=ways)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("part", choices=("fidelity", "routing", "faults", "recovery", "performance", "preflight", "report"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--share", default="1/1", help="run every n-th case, for example 2/3")
    options = parser.parse_args()
    number, of = map(int, options.share.split("/"))
    options.folder.mkdir(parents=True, exist_ok=True)
    if options.part == "report":
        name, value = "SUMMARY.json", report(options.folder)
        print(json.dumps(value, indent=1, ensure_ascii=False))
    else:
        started = perf_counter()
        value = dict(globals()[options.part]((number - 1, of)), candidate=candidate())
        name = f"{options.part}-{number}.json"
        print(f"{options.part} {options.share}: {round(perf_counter() - started)} s")
    (options.folder / name).write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
