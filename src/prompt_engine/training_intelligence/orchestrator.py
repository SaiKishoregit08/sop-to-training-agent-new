"""Explicit evaluation entry. Never called by the production pipeline."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from time import perf_counter
from typing import get_args

from .agents import Provider, estimate, ANALYST, SELECTOR, PROFILE, V2_SELECTOR, INDEXED_SELECTOR
from .wire import Reason
from .contracts import Batch, Budget, CorrectionEvent, Decision, Proposal, Result, Understanding, ValidationFinding
from .evidence_index import build
from .correction import fallback, opposing_directive, recover_duty, source_basis
from .binding import normalized_quote, source_spans
from .reconciliation import TEACH, dependencies, validate, clean, nominal_candidate, relevant_context
from .reconciliation import finding_layer, independent_findings, scoped_feedback


def analyze(package, settings, provider, *, grounding=None, budget=Budget(), cache=None, strategy="combined", corrections=None, allow_fallback=True,
            normalize_evidence=None, layered_validation=None, scoped_repair=None, semantic_recovery=False,
            conditional_controls=False):
    indexed = getattr(provider, "protocol", "1.0") == "2.1"
    semantic_recovery = semantic_recovery and indexed
    corrections = getattr(provider, "protocol", "1.0") in {"2.0", "2.1"} if corrections is None else corrections
    normalize_evidence = indexed if normalize_evidence is None else normalize_evidence
    layered_validation = indexed if layered_validation is None else layered_validation
    scoped_repair = indexed if scoped_repair is None else scoped_repair
    if strategy not in {"combined", "sequential"}:
        raise ValueError(strategy)
    started = perf_counter()
    inventory = build(package, settings, grounding)
    units = {u.id: u for u in inventory.units if u.eligible}
    edges = dependencies(units)
    conflicts = {key for edge in edges if edge.kind == "conflict" for key in (edge.source, edge.target)}
    spans = source_spans(inventory, edges) if indexed else {}
    protected_dependencies = {e.target for e in edges if e.kind in {'definition', 'exception'}
                              and units[e.source].mandatory}
    overview = dict(title=package.document_metadata.title, watermark=inventory.watermark,
                    modules=dict(Counter(u.module for u in units.values())),
                    definitions=sorted({e.target for e in edges if e.kind == "definition"}))
    if semantic_recovery:
        overview["selection_guidance"] = (
            "Distinguish required consultation before or during a task from optional learner lookup. "
            "Preserve conditions, prohibitions, exceptions and concurrent controls with the action. "
            "Distinguish required signatures or records from historical signatures, credits, edition "
            "metadata and printing notes. Reference requires a learner lookup purpose. "
            "Review contradictory source or genuinely unresolved applicability."
        )
    errors = defaultdict(list)
    history, requests, analysis, objectives, links = [], [], [], [], set()
    choices, initial, annotations = {}, {}, defaultdict(list)
    profile, audit = {}, []
    correction_attempts = []
    signature = sha256(json.dumps([ANALYST, SELECTOR, PROFILE, V2_SELECTOR, INDEXED_SELECTOR, Batch.model_json_schema(),
                                    get_args(Reason), inventory.source_schema, inventory.grounding_json],
                                   sort_keys=True).encode()).hexdigest()

    def cache_key(data):
        return sha256(json.dumps(["1.3B.2", semantic_recovery, conditional_controls, corrections, normalize_evidence, layered_validation, scoped_repair, getattr(provider, "protocol", None), signature, inventory.digest, settings.llm_provider, settings.llm_model,
                                  strategy, live, budget.output_tokens, data], sort_keys=True).encode()).hexdigest()
    cache_hits = 0
    live = isinstance(provider, Provider)
    offset = len(provider.usage) if live else 0

    def payload(keys, repair=None):
        targets = [units[k].model_dump(exclude={"original", "eligible"}) for k in keys]
        for t in targets:
            if indexed:
                span = spans[t["id"]]
                t.update(span_id=span.id, parent_text=span.parent_text, related=span.related)
            if nominal_candidate(units[t["id"]]):
                t["check_grammatical_role"] = True
        context = relevant_context(keys, units, edges)
        return dict(overview=overview, targets=targets, context=context, repair=repair,
                    phase=strategy, profile={k: profile[k] for k in dict.fromkeys([*keys, *context, *profile])
                                             if k in profile and (k in keys or k in context or
                                                profile[k].get("global"))} if profile else {})

    def fits(data):
        return estimate(data) <= budget.input_tokens and len(data["targets"]) * 180 <= budget.output_tokens

    transactions = []
    groups, current = [], []
    for key in units:
        if current and not fits(payload(current + [key])):
            groups.append(current)
            current = []
        if fits(payload([key])):
            current.append(key)
        else:
            errors[key].append("oversize")
    if current:
        groups.append(current)

    if strategy == "sequential":
        staged = {}
        for group in groups:
            data = dict(payload(group), phase="profile")
            token = cache_key(data)
            try:
                if cache is not None and token in cache:
                    batch = Batch.model_validate_json(cache[token])
                    cache_hits += 1
                else:
                    if len(requests) >= budget.calls:
                        raise PermissionError
                    requests.append(dict(ids=group, phase="profile", repair=False, estimated_input=estimate(data)))
                    batch = Batch.model_validate(provider(data, budget.output_tokens))
                audit.append(dict(phase="profile", raw=batch.model_dump()))
                batch, notes = clean(batch, units, edges)
                if any(a.evidence not in group or not a.quote.strip() or a.quote not in units[a.evidence].text
                       for a in batch.analysis):
                    raise ValueError("Ungrounded profile")
                if cache is not None:
                    cache[token] = json.dumps(audit[-1]["raw"])
                for key in group:
                    kinds = sorted({a.kind for a in batch.analysis if a.evidence == key})
                    roles = [a.quote for a in batch.analysis if a.evidence == key and a.kind == "audience"]
                    staged[key] = dict(kinds=kinds, roles=roles, skills=[o.skill for o in batch.objectives
                                      if o.evidence == key and o.outcome == units[key].text and "reference" not in kinds])
                    if notes.get(key):
                        history.append(f"profile:{key}:{notes[key]}")
            except Exception as exc:
                history.append("profile_failure:" + type(exc).__name__)
        globals_used = 0
        for key, row in staged.items():
            if globals_used < 6 and set(row["kinds"]) & {"scope","purpose","definition","audience","exception"}:
                if len(units[key].text.encode()) <= 240:
                    row.update({"global": True, "source": units[key].text})
                    globals_used += 1
        profile = staged

    for group in groups:
        # Stable context is source-derived. A repaired earlier response must not
        # change another verified group's cache key or become a source fact.
        if len(groups) > 1:
            overview.pop("section_map", None)
            sections = {}
            for u in units.values():
                sections.setdefault(u.module, (u.id, u.label, u.signals))
            overview["section_map"] = sections
            if not fits(payload(group)):
                overview.pop("section_map")
        pending = group
        repair = None
        previous = {}
        for attempt in range(budget.repairs + 1):
            data = payload(pending, repair)
            if not fits(data) or len(requests) >= budget.calls:
                for key in pending:
                    errors[key].append("budget")
                    if scoped_repair and attempt:
                        errors[key].extend(repair[key]["findings"])
                        correction_attempts.append((key, "budget", "repair_denied",
                                                    previous.get(key), None, False, attempt, ()))
                break
            token = cache_key(data)
            transaction = dict(targets=list(pending), attempt=attempt, before=sorted(choices),
                               accepted=[], rejected={}, returned=None)
            transactions.append(transaction)
            usage_offset = len(provider.usage) if live else 0
            deterministic = []
            denied = False
            binding_failures = set()
            proposals_before = previous.copy()
            cached = cache is not None and token in cache
            try:
                if cached:
                    cache_hits += 1
                    batch = Batch.model_validate_json(cache[token])
                else:
                    row = dict(ids=pending, estimated_input=estimate(data), repair=bool(attempt))
                    requests.append(row)
                    start = perf_counter()
                    try:
                        batch = Batch.model_validate(provider(data, budget.output_tokens))
                        row["estimated_output"] = len(batch.model_dump_json().encode()) // 2
                    finally:
                        row["seconds"] = perf_counter() - start
                raw = batch
                transaction["returned"] = raw.model_dump()
                audit.append(dict(phase=strategy, repair=attempt, raw=raw.model_dump()))
                for d in raw.decisions:
                    if not attempt and d.id in pending:
                        initial.setdefault(d.id, d)
                batch, notes = clean(raw, units, edges)
                for k, values in notes.items():
                    if k in pending:
                        annotations[k].extend(v for v in values if v not in annotations[k])
                if corrections:
                    for finding in batch.wire_findings:
                        if finding.id in pending and finding.code == "dropped_optional_metadata":
                            annotations[finding.id].append(finding.code)
                    adjusted = []
                    for decision in batch.decisions:
                        revised, code = decision, None
                        if decision.id in pending:
                            unit = units[decision.id]
                            if indexed:
                                if decision.span_id == spans[decision.id].id:
                                    revised = decision.model_copy(update={"basis": unit.text})
                                else:
                                    binding_failures.add(decision.id)
                            else:
                                normalized = (normalized_quote(decision.basis, unit)
                                              if normalize_evidence and decision.basis else None)
                                if normalized and normalized != decision.basis:
                                    revised = decision.model_copy(update={"basis": normalized})
                                    code = "exact_evidence_wrapper"
                                else:
                                    revised, code = source_basis(decision, unit, grounding)
                        adjusted.append(revised)
                        if code:
                            deterministic.append((decision, revised, code))
                    batch = batch.model_copy(update={"decisions": tuple(adjusted)})
                proposed, failures = validate(batch, set(pending), units, edges,
                                              structured=live, corrections=corrections)
                for key in binding_failures:
                    failures[key].append("invalid_span")
                for key, candidate in proposed.items():
                    if layered_validation:
                        findings = independent_findings(candidate, units[key], protected_dependencies)
                        if findings:
                            failures[key].extend(findings)
                    if scoped_repair and repair and key in repair and key in proposals_before:
                        fields = repair[key]["fields"]
                        before = proposals_before[key]
                        if any(getattr(candidate, f) != getattr(before, f)
                               for f in ("disposition", "span_id" if indexed else "basis") if f not in fields):
                            failures[key].append("repair_scope_violation")
                # Contradictory dimensions invalidate the first candidate, but a retry
                # repeating the same citation cannot disprove an earlier learner use.
                for key, candidate in proposed.items():
                    first = initial.get(key)
                    if (attempt and first and first.relevance and candidate.relevance
                            and first.disposition in TEACH | {"SUPPORTING_REFERENCE"}
                            and candidate.disposition == "EXCLUDE_NON_INSTRUCTIONAL"
                            and first.relevance.basis.strip() in units[key].text
                            and first.relevance.basis.strip() == candidate.relevance.basis.strip()):
                        failures[key].append("disputed_removal_same_basis")
                if not failures and cache is not None:
                    cache[token] = raw.model_dump_json()
                general = failures.get("group", [])
                if attempt and any(item.evidence not in pending for item in (*raw.analysis, *raw.objectives)):
                    general = [*general,"unrelated_annotation"]
                if attempt and any(e.source not in pending for e in raw.links):
                    general = [*general,"unrelated_link"]
                failed = {k: general + failures.get(k, []) for k in pending if general or k in failures}
                if semantic_recovery and corrections and allow_fallback and not attempt and not inventory.inaccessible:
                    for key, findings in tuple(failed.items()):
                        before = proposed.get(key)
                        blocked = key in conflicts or (
                            conditional_controls and opposing_directive(units[key], units.values())
                        )
                        recovered = recover_duty(before, units[key], spans[key], findings,
                                                 conflicted=blocked, conditional_controls=conditional_controls)
                        if recovered is None:
                            continue
                        _, rejected = validate(Batch(analysis=(), objectives=(), links=(), decisions=(recovered,)),
                                               {key}, units, edges,
                                               structured=True, corrections=True)
                        if rejected or independent_findings(recovered, units[key], protected_dependencies):
                            continue
                        proposed[key] = recovered
                        del failed[key]
                        correction_attempts.append((key, ",".join(findings), "source_fallback",
                                                    before, recovered, True, 0, ()))
                previous.update(proposed)
                valid = set(pending) - failed.keys()
                if valid.intersection(choices):
                    raise ValueError("Accepted decision is immutable")
                choices.update({k: proposed[k] for k in valid})
                transaction["accepted"] = sorted(valid)
                transaction["rejected"] = failed
                analysis.extend(a for a in batch.analysis if a.evidence in valid)
                objectives.extend(a for a in batch.objectives if a.evidence in valid)
                links.update(e for e in batch.links if e.source in valid)
            except Exception as exc:
                denied = scoped_repair and bool(attempt) and isinstance(exc, PermissionError) and (
                    not live or len(provider.usage) == usage_offset
                )
                code = "repair_denied" if denied else "provider_failure"
                if denied:
                    failed = {k: list(repair[k]["findings"]) + [code] for k in pending}
                else:
                    failed = {k: [code] for k in pending}
                transaction["rejected"] = failed
                history.append(type(exc).__name__)
                if isinstance(exc, PermissionError) or getattr(provider, "stopped", False):
                    for key in failed:
                        errors[key].extend(failed[key])
            if corrections:
                usage = tuple(provider.usage[usage_offset:]) if live else ()
                for before, corrected, code in deterministic:
                    correction_attempts.append((before.id, code, "deterministic", before, corrected,
                                                before.id in transaction["accepted"], attempt, usage))
                if attempt:
                    for key in pending:
                        raw_decisions = (transaction["returned"] or {}).get("decisions", ())
                        returned = next((row for row in raw_decisions if row["id"] == key), None)
                        corrected = choices.get(key) or (Proposal.model_validate(returned) if returned else None)
                        passed = key in transaction["accepted"]
                        method = "targeted_ai"
                        if scoped_repair and not passed:
                            method = "repair_denied" if denied else "repair_unsuccessful"
                        correction_attempts.append((key, ",".join(repair[key]["findings"]), method,
                                                    proposals_before.get(key), corrected, passed, attempt, usage))
            if denied or not failed or getattr(provider, "stopped", False) or (
                transaction["returned"] is None and any("provider_failure" in errors[k] for k in pending)
            ):
                break
            repair = {k: dict(findings=v, previous=previous[k].model_dump() if k in previous else None)
                      for k, v in failed.items()}
            if scoped_repair:
                for key, details in repair.items():
                    fields, instruction = scoped_feedback(details["findings"], previous.get(key), indexed=indexed)
                    details.update(fields=fields, instruction=instruction)
                    if semantic_recovery and "disposition" in fields:
                        details["instruction"] += (
                            " Compare the original disposition with the complete bound wording and linked evidence. "
                            "Teach a required action or prerequisite consultation with its conditions intact. "
                            "Use supporting reference for optional learner lookup. Edition credits, printing and "
                            "document-control metadata without a learner use are administrative. A contested "
                            "protection signal alone proves neither a duty nor safe removal. Keep review for ambiguity."
                        )
                        details["verified_dependencies"] = [
                            {"kind": e.kind, "span_id": spans[e.target].id, "text": spans[e.target].text}
                            for e in sorted(edges, key=str) if e.source == key
                        ]
            history.extend(f"{key}:{','.join(v)}" for key, v in failed.items())
            pending = list(failed)
            if attempt == budget.repairs:
                for key, values in failed.items():
                    errors[key].extend(values)

    links.update(edges)
    neighbors = defaultdict(set)
    families = defaultdict(set)
    for u in units.values():
        families[u.parent].add(u.id)
    for e in sorted(links, key=str):
        neighbors[e.source].add(e.target)
        if e.kind == "conflict":
            errors[e.source].append("conflict")
            errors[e.target].append("conflict")
    # Close dependencies after all repairs, across group boundaries.
    required = {k for k, u in units.items() if u.mandatory or errors[k] or k not in choices
                or choices[k].disposition in TEACH}
    queue = list(required)
    while queue:
        k = queue.pop()
        for dep in (neighbors[k] | families[units[k].parent]) - required:
            errors[dep].append("needed_context")
            required.add(dep)
            queue.append(dep)
    if corrections and allow_fallback and not inventory.inaccessible:
        recoverable = {"missing_decision", "provider_failure", "budget", "invalid_core_fields", "repair_denied"}
        for key, unit in units.items():
            if key in choices or not errors[key] or set(errors[key]) - recoverable:
                continue
            candidate = fallback(unit, grounding)
            if candidate:
                accepted, failures = validate(
                    Batch(analysis=(), objectives=(), links=(), decisions=(candidate,)),
                    {key}, units, edges, structured=True, corrections=True,
                )
                if not failures:
                    correction_attempts.append((key, ",".join(errors[key]), "source_fallback",
                                                initial.get(key), candidate, True, 0, ()))
                    choices.update(accepted)
                    errors[key].clear()
    recovered_by = {key: method for key, _, method, _, _, accepted, _, _ in correction_attempts if accepted}
    decisions = []
    for k, u in units.items():
        d = choices.get(k)
        issues = errors[k]
        if not d and not issues:
            issues.append("missing_decision")
        status = ("conflict" if "conflict" in issues else "provider_failure" if "provider_failure" in issues
                  else "retained" if issues == ["needed_context"] else "unresolved" if issues else "verified")
        final = d.disposition if not issues else ("TEACH_DIRECTLY" if status == "retained" else "REVIEW_REQUIRED")
        reason = "INSUFFICIENT_EVIDENCE"
        if status == "conflict":
            reason = "CONFLICTING_EVIDENCE"
        elif status == "retained":
            reason = "REQUIRED_DEPENDENCY"
        elif not issues:
            if d.reason in get_args(Reason):
                reason = d.reason
            else:
                reason = "CONTROLLED_PROPOSAL"
            if annotations[k]:
                status = "retained"
        if scoped_repair and final == "REVIEW_REQUIRED":
            correction_attempts.append((k, ",".join(issues), "unresolved", initial.get(k), None, False, 0, ()))
        resolution = None
        if corrections:
            if final == "REVIEW_REQUIRED":
                resolution = "unresolved"
            elif "needed_context" in issues:
                resolution = "required_dependency"
            else:
                resolution = recovered_by.get(k, "first_attempt")
        decisions.append(Decision(id=k, parent=u.parent, citation=u.citation, mandatory=u.mandatory,
                                  protected=tuple(f[0] for f in u.facts), proposed=initial.get(k), final=final, reconciled=d, reason_code=reason,
                                  annotations=tuple(annotations[k]),
                                  status=status, findings=tuple(issues+annotations[k]), related=tuple(sorted(neighbors[k])),
                                  resolution=resolution,
                                  validation=tuple(ValidationFinding(code=code, evidence_id=k, citation=u.citation,
                                                                      layer=finding_layer(code))
                                                   for code in issues) if corrections else (),
                                  objectives=tuple(o for o in objectives if o.evidence == k and not issues and final in TEACH)))
    safe = {d.id for d in decisions if d.final in TEACH}
    interpretations = tuple(dict.fromkeys(a for a in analysis if a.evidence in safe))
    understanding = Understanding(
        interpretations=interpretations,
        audience=tuple(sorted({a.quote for a in interpretations if a.kind == "audience"})) or ("unknown",),
        objectives=tuple(dict.fromkeys(o for o in objectives if o.evidence in safe)),
        relationships=tuple(sorted((e for e in links if e.kind != "duplicate"), key=str)),
        consolidation_candidates=tuple(sorted((e for e in links if e.kind == "duplicate"), key=str)))
    metrics = dict(transactions=transactions,
                   dependency_changes=[dict(id=d.id, dependencies=sorted(k for k,v in neighbors.items() if d.id in v),
                                            parent=d.parent) for d in decisions if "needed_context" in d.findings],
                   strategy=strategy, profile=profile, audit=audit, provider="live" if live else "controlled", configured_model=settings.llm_model,
                   budget=budget.model_dump(), calls=len(requests), groups=len(groups), cache_hits=cache_hits,
                   repairs=sum(r["repair"] for r in requests), requests=requests,
                   transport=provider.usage[offset:] if live else [], seconds=perf_counter()-started,
                   eligible=len(inventory.eligible_ids), evidence=len(inventory.units), units=len(units),
                   analyzed=sum(d.proposed is not None or d.reconciled is not None for d in decisions),
                   mandatory=sum(u.mandatory for u in units.values()),
                   selected=sum(d.final in TEACH for d in decisions),
                   mandatory_selected=sum(d.mandatory and d.final in TEACH for d in decisions),
                   unresolved=sum(d.final == "REVIEW_REQUIRED" for d in decisions),
                   protected=len({f[0] for u in units.values() for f in u.facts}),
                   objectives=len(understanding.objectives), candidates=len(understanding.consolidation_candidates),
                   missing=len(inventory.inaccessible)+sum(d.proposed is None and d.reconciled is None for d in decisions),
                   dispositions=dict(Counter(d.final for d in decisions)))
    if len(decisions) != len(units) or any(
        d.mandatory and d.final not in TEACH | {"REVIEW_REQUIRED"} for d in decisions
    ):
        raise ValueError("Unreconciled evidence")
    final_by_id = {d.id: d.final for d in decisions}
    events = tuple(CorrectionEvent(finding=ValidationFinding(code=code, evidence_id=key,
                                                             citation=units[key].citation, layer=finding_layer(code.split(",")[0])),
                                  mechanism=method, before=before, corrected=after,
                                  revalidated=passed and final_by_id[key] != "REVIEW_REQUIRED",
                                  dependencies=tuple(sorted(neighbors[key])), attempt=attempt,
                                  usage=usage, final=final_by_id[key])
                   for key, code, method, before, after, passed, attempt, usage in correction_attempts)
    return Result(corrections=events, inventory=inventory, understanding=understanding, decisions=tuple(decisions),
                  findings=tuple(history), metrics=metrics)
