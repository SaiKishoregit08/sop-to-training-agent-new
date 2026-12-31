"""Certify optional lesson cues and step numbers from the parsed source."""

import re

from src.first_stage.source_obligations import normalized_text, page_texts, section_key


def training_headings(parsed, package):
    chunks = {}
    for chunk in parsed.chunks:
        chunks.setdefault(section_key(chunk.section_number), []).append(chunk)
    result = {}
    for module in package.modules:
        for req in module.requirements:
            label = normalized_text(req.group_label)
            if not label or len(label) > 76:
                continue
            for chunk in chunks.get(section_key(req.source.section), ()):
                if label == normalized_text(chunk.section_title) and chunk.page_start <= req.source.page <= chunk.page_end:
                    result[req.req_id] = {"cue": req.group_label, "page": chunk.page_start, "kind": "section_heading"}
                    break
                prefix = " ".join(normalized_text(req.statement).split()[:7])
                match = re.compile(r"(?<![\w-])(?:(?P<number>\d{1,3})[.)]\s+)?" + re.escape(label)
                                   + r"\s*:\s*" + re.escape(prefix))
                for page, text in page_texts(chunk, require_proven_page=True):
                    if not req.source.page <= page <= (req.source.page_end or req.source.page):
                        continue
                    matches = list(match.finditer(normalized_text(text)))
                    if len(matches) == 1:
                        number = matches[0]["number"]
                        cue = f"{number}. {req.group_label}" if number else req.group_label
                        result[req.req_id] = {"cue": cue, "page": page, "kind": "numbered_step" if number else "source_label"}
    return result
