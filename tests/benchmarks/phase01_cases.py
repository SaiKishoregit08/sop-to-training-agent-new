"""Hand-authored oracles. Tuples carry a source, permitted wording and an unsafe edit."""

SEQUENCE = [
    ("Isolate the drive before opening the cover.", "Before opening the cover, isolate the drive.",
     "Open the cover before isolating the drive."),
    ("Inspect the seal after completing the purge.", "After completing the purge, inspect the seal.",
     "Inspect the seal without completing the purge."),
    ("Run the pump while monitoring the level.", "While monitoring the level, run the pump.",
     "Run the pump and then monitor the level."),
    ("If the vial breaks, suspend filling.", "Suspend filling if the vial breaks.",
     "If the vial leaks, suspend filling."),
    ("Lock the hatch. Verify the indicator.", "Lock the hatch. Confirm the indicator.",
     "Verify the indicator. Lock the hatch."),
    ("Inspect the casing.", "Inspect the casing.", "Inspect the casing after authorization."),
    ("Complete rinsing before venting.", "Before venting, complete rinsing.", "Complete rinsing. Vent."),
    ("If wet, drain the pan. If dry, close the gate.", "If wet, drain the pan. If dry, close the gate.",
     "If wet, close the gate. If dry, drain the pan."),
]
CLAIMS = [
    ("Verify coupling ZQ-17.", "Confirm coupling ZQ-17.", "Verify coupling ZQ-17. Energize the coil."),
    ("Stop the feeder.", "Halt the feeder.", "Stop the feeder and disconnect the neutral."),
    ("The analyst may retest the vial.", "The analyst may retest the vial.", "The analyst must retest the vial."),
    ("Notify the custodian.", "Notify the custodian.", "Notify the custodian and procurement."),
    ("Inspect the spindle.", "Inspect the spindle.", "Inspect the spindle because it prevents overload."),
    ("The reviewer must approve the batch.", "The batch must be approved by the reviewer.",
     "The operator must approve the batch."),
    ("Do not move the drum.", "Never move the drum.", "Move the drum."),
    ("Check the return valve.", "Verify the return valve.", "Check the return valve within 45 minutes."),
]
DOCUMENTATION = [
    ("Record the lot and sign the register.", "Log the lot and sign the register.", "Record the lot."),
    ("Enter date and time in FR-804.", "Record date and time in FR-804.", "Enter date in FR-804."),
    ("Sign the custody card.", "Sign the custody card.", ""),
    ("Retain the audit file for 9 years.", "Retain the audit file for 9 years.", "Retain the audit file."),
    ("The clerk must sign the ledger.", "The ledger must be signed by the clerk.", "The lead must sign the ledger."),
    ("Log the result in FX-71.", "Record the result in FX-71.", "Log the result in FX-17."),
    ("Review and countersign the transfer.", "Review and countersign the transfer.", "Review the transfer."),
    ("Send the record to the archivist.", "Send the record to the archivist.", "Send the record to the director."),
]
DISTINCT = [
    ("unit VX-12", "unit VX-13"), ("bay 14", "bay 15"), ("serial 041", "serial 41"),
    ("module A-17B", "module A-17C"), ("room 3 east", "room 3 west"), ("line 4.1", "line 4.2"),
    ("the assigned technician", "the assigned engineer"), ("when cold", "when hot"),
    ("within 3 days", "within 4 days"), ("12 mg", "12 g"), ("±0.5 mm", "±0.6 mm"),
    ("the housing", "the casing"), ("form F/12", "form F/13"), ("at least 7", "at most 7"),
]
CONTEXTS = ["Hold", "Record", "Release", "Check", "Review", "Control", "Stop", "Change", "Return", "Report"]

# Independent holdout, fixed before introducing the matcher. No generated labels.
HOLDOUT = [
    ("Align azimuth ring K7 with fiducial A.", "Align azimuth ring K7 with fiducial A.",
     "Align azimuth ring K8 with fiducial A."),
    ("The scribe shall sign the folio.", "The folio shall be signed by the scribe.",
     "The folio shall be signed by the pilot."),
    ("Check the dye. Inspect the prism.", "Inspect the prism. Verify the dye.",
     "Check the dye before inspecting the prism."),
    ("Scan the lattice while operating the gimbal.", "While operating the gimbal, scan the lattice.",
     "Scan the lattice after operating the gimbal."),
    ("If the helix binds, release the yoke.", "Release the yoke if the helix binds.",
     "If the yoke binds, release the helix."),
    ("The courier must log the shard and sign the token.", "The courier shall record the shard and sign the token.",
     "The courier must log the shard and review the token."),
    ("Vent the plenum before unlocking the iris.", "Before unlocking the iris, vent the plenum.",
     "Unlock the iris before venting the plenum."),
    ("Never reverse the capstan.", "Do not reverse the capstan.", "Reverse the capstan."),
]
HOLDOUT_ROWS = [
    "Beacon: Rho-7; Ceiling: 16 mA; Sensor: axial",
    "Beacon: Rho-8; Ceiling: 16 mA; Sensor: lateral",
    "Channel: Nadir; Return interval: 6 hours; Limit: 11 mA",
    "Channel: Zenith; Return interval: 6 hours; Limit: 12 mA",
]

def evaluate(source, positive, negative, module):
    """Exercise both real gates. Change a single learner segment, preserving surrounding chrome."""
    from src.api import main
    from src.prompt_engine.compiler import _format_phase2_teaching_block
    from src.validation.training_validator import validate_training_content_and_prompt
    from tests.benchmarks.phase0_fixtures import fixture
    from tests.benchmarks.phase0_run import offline

    settings = offline(draft=True)
    pkg = fixture()
    req = pkg.modules[module-1].requirements[0]
    req.statement = source
    result = main.run_deterministic_prompt_stages(pkg, settings)
    eligibility = main.evaluate_eligibility(pkg, settings)
    tc, plan = result.training_content, result.slide_plan
    slide, point = next((s, p) for s in plan.module_slides for p in s.teaching_points
                        if req.req_id in p.source_requirement_ids)
    original = _format_phase2_teaching_block(slide).strip()
    prompt = result.compiled_prompt_markdown
    assert original in prompt
    original_lines = list(point.training_text)
    training_point = next(p for p in tc.teaching_points if req.req_id in p.source_requirement_ids)

    def validate(text):
        report = validate_training_content_and_prompt(
            pkg, eligibility, tc, plan, text, result.supporting_references_markdown)
        return [f.code for f in report.findings]

    def edit(wording):
        point.training_text[:] = training_point.training_text[:] = [wording]
        body = _format_phase2_teaching_block(slide).strip()
        changed = prompt.replace(original, body, 1)
        teaching = validate(changed)
        point.training_text[:] = training_point.training_text[:] = original_lines
        return dict(teaching=teaching, rendered=validate(changed))

    return dict(source=source, positive=positive, negative=negative, original=validate(prompt),
                accepted=edit(positive), rejected=edit(negative))


def contextual_examples(word):
    from src.prompt_engine.claim_alignment import escalation_terms
    from src.prompt_engine.training_content import _ESCALATION_CUE_RE
    from tests.benchmarks.phase0_fixtures import fixture
    import re

    req = fixture().modules[2].requirements[0]
    results = []
    for text, table, expected in [
        (f"{word}: blue; Type: broad", True, False),
        (f"{word} duration: 18 seconds; Type: broad", True, False),
        (f"State: {word}; Type: broad", True, False),
        (f"The {word} is a status label.", False, False),
        (f"{word} the specimen.", False, True),
        (f"The curator must {word.lower()} the specimen.", False, True),
        (f"If damaged, {word.lower()} the specimen.", False, True),
        (f"Directive: {word} the specimen; Type: broad", True, True),
    ]:
        req.statement = text
        req.presentation = "table" if table else "checklist"
        actual = list(escalation_terms(req, re.compile(rf"\b{word}\b", re.I)))
        production = list(escalation_terms(req, _ESCALATION_CUE_RE))
        results.append(dict(text=text, predicate_expected=expected, predicate_found=bool(actual),
                            escalation=production))
    return results


def exercise_rows():
    from src.api import main
    from src.validation.training_validator import validate_training_content_and_prompt
    from tests.benchmarks.phase0_fixtures import fixture
    from tests.benchmarks.phase0_run import offline

    pkg = fixture()
    entries = pkg.modules[4].requirements
    sample = entries[1]
    settings = offline(draft=True)
    rows = []
    for layout, inputs in [("native", HOLDOUT_ROWS[:2]), ("mixed", HOLDOUT_ROWS),
                           ("duplicate labels", ["Port: East; Reading: 8 mA; Reading: 9 mA"])]:
        entries[1:] = [sample.model_copy(update={"statement": text, "req_id": f"M05-REQ-{i:03}",
                                                "verbatim_limits": []})
                       for i, text in enumerate(inputs, 2)]
        if layout == "mixed":
            entries.insert(2, entries[0].model_copy(update={"req_id": "M05-REQ-007",
                                                           "statement": "Inspect the optical path."}))
        result = main.run_deterministic_prompt_stages(pkg, settings)
        original = result.compiled_prompt_markdown
        changes = [("original", original, True)]
        if layout == "duplicate labels":
            changes.append(("repeated values", original.replace("8 mA; Reading: 9", "9 mA; Reading: 8"), False))
        else:
            for a, b in [("Rho-7", "Rho-8"), ("axial", "lateral"), ("16 mA", "16 mV"),
                         ("Ceiling", "Floor")]:
                changes.append((a, original.replace(a, b, 1), False))
        if layout == "mixed":
            changes += [
                ("field order", original.replace("Beacon: Rho-8; Ceiling: 16 mA",
                                                 "Ceiling: 16 mA; Beacon: Rho-8"), True),
                ("swapped limits", original.replace("11 mA", "TMP").replace("12 mA", "11 mA")
                 .replace("TMP", "12 mA"), False),
            ]
        for name, text, expected in changes:
            assert text != original or name == "original"
            report = validate_training_content_and_prompt(
                pkg, main.evaluate_eligibility(pkg, settings), result.training_content, result.slide_plan,
                text, result.supporting_references_markdown)
            rows.append(dict(layout=layout, edit=name, expected=expected, passed=report.passed,
                             findings=[f.code for f in report.findings]))
    return rows


def compare_pairs():
    from itertools import combinations
    from unittest.mock import patch
    from src.api import main
    from src.prompt_engine import training_content as tc
    from tests.benchmarks.phase0_fixtures import fixture
    from tests.benchmarks.phase0_run import offline

    pkg = fixture()
    group = pkg.modules[2].requirements
    statements = ["Verify the prism.", "Verify  the prism.", "Confirm the prism.",
                  "Do not verify the prism.", "Verify the prism before use.", "Verify the prism and sign.",
                  "Verify the prism at 14 mA.", "Verify the prism at 15 mA."]
    statements.extend(f"Inspect {part}." for pair in DISTINCT for part in pair)
    group[:] = [group[0].model_copy(update={"req_id": f"M03-REQ-{i:03}", "statement": text})
                for i, text in enumerate(statements, 1)]
    settings = offline(draft=True)
    eligibility = main.evaluate_eligibility(pkg, settings)
    with patch.object(tc, "_should_consolidate_conservatively", return_value=(False, 0.0, "")):
        raw = tc.prepare_training_content(pkg, eligibility, settings).teaching_points
    merged = main.run_deterministic_prompt_stages(pkg, settings).training_content
    def accepted(pairs):
        return sorted((i, j) for i, j in pairs if tc._should_consolidate_conservatively(raw[i], raw[j])[0])
    indexed = [pair for bucket in tc._candidate_pairs(raw).values() for pair in combinations(bucket, 2)]
    return dict(exhaustive=accepted(combinations(range(len(raw)), 2)), indexed=accepted(indexed),
                candidate_count=len(indexed), all_pairs=len(raw)*(len(raw)-1)//2,
                groups=[[int(r.split("-")[-1]) for r in g.source_requirement_ids]
                        for g in merged.consolidated_groups])


def integrated_holdout():
    """Hand-defined overlap and conflict oracle, independent of the pair matcher."""
    from src.api import main
    from tests.benchmarks.phase0_fixtures import fixture
    from tests.benchmarks.phase0_run import offline

    pkg = fixture()
    duties = [
        "Verify the prism.",
        "Confirm the prism.",
        "Verify the prism and sign the manifest.",
        "Do not verify the prism.",
        "Verify the prism after sealing the case.",
        HOLDOUT[0][0], HOLDOUT[2][0], HOLDOUT[3][0], HOLDOUT[4][0],
    ]
    sources = {
        3: duties,
        4: [HOLDOUT[6][0], HOLDOUT[7][0]],
        5: [HOLDOUT_ROWS[0], "Inspect the optical path.", *HOLDOUT_ROWS[1:]],
        7: [HOLDOUT[1][0], HOLDOUT[5][0], "The courier must log the shard and sign the folio."],
    }
    for number, statements in sources.items():
        group = pkg.modules[number-1].requirements
        template = group[0]
        group[:] = [template.model_copy(update={
            "req_id": f"M0{number}-REQ-{i:03}", "statement": text,
            "presentation": "table" if text in HOLDOUT_ROWS else template.presentation,
        }) for i, text in enumerate(statements, 1)]
    result = main.run_deterministic_prompt_stages(pkg, offline(draft=True))
    groups = [p.source_requirement_ids for p in result.training_content.consolidated_groups]
    prompt = result.compiled_prompt_markdown
    checks = {
        "equivalent_only": groups == [["M03-REQ-001", "M03-REQ-002"]],
        "retain_conflicting_source_duties": "Do not verify the prism." in prompt and "Verify the prism." in prompt,
        "partial_overlap": "sign the manifest" in prompt and "after sealing the case" in prompt,
        "distinct_receipts": "sign the token" in prompt and "sign the folio" in prompt,
        "matched_limits": all(text in prompt for text in HOLDOUT_ROWS),
        "preserved_condition": "If the helix binds:" in prompt and "Release the yoke." in prompt,
        "concurrency": "while operating the gimbal" in prompt,
        "order": "before unlocking the iris" in prompt,
        "draft": "NOT APPROVED / INTERNAL REVIEW" in prompt,
    }
    return dict(checks=checks, groups=groups, source=sources, prompt=prompt,
                review="Artificial contradiction retained for review. No operational conflict resolution inferred.")
