"""Independent structural validation of a call record.

Checks that the record is internally honest: no research data without both gates,
every answer and every quoted piece of evidence really is in the transcript, and a
completed interview closed every objective or hit its time limit. It does not judge
language quality or whether a finding is a fair reading; that needs a human.
"""
import argparse
import json
from pathlib import Path

from app.language import normalize
from app.protocol import OBJECTIVES


def _quoted(transcript, index, quote):
    return (isinstance(index, int) and 0 <= index < len(transcript)
            and transcript[index].get("role") == "user"
            and isinstance(quote, str) and normalize(quote)
            and normalize(quote) in normalize(transcript[index].get("text", "")))


def validate_record(record):
    errors = []
    answers = record.get("answers", [])
    transcript = record.get("transcript", [])
    objectives = record.get("objectives", {})
    gated = record.get("consent") is True and record.get("eligible") is True
    if not gated and (answers or record.get("analysis")
                      or any(t.get("role") == "user" and not t.get("text", "").startswith("[") for t in transcript)):
        errors.append("research data exists without both affirmative gates")
    if set(objectives) != set(OBJECTIVES):
        errors.append("objective list does not match the study")
    if record.get("status") == "completed":
        still_open = [k for k, v in objectives.items() if v.get("status") not in {"covered", "skipped"}]
        if still_open and not record.get("time_limit_reached"):
            errors.append(f"completed with open objectives: {', '.join(still_open)}")
    for i, answer in enumerate(answers):
        idx = answer.get("evidence_index")
        if answer.get("objective") not in {*OBJECTIVES, "closing"}:
            errors.append(f"answer {i} has an unknown objective")
        if not isinstance(idx, int) or not 0 <= idx < len(transcript) or transcript[idx].get("role") != "user":
            errors.append(f"answer {i} lacks valid transcript evidence")
        elif answer.get("kind") != "skipped" and answer.get("text") != transcript[idx].get("text"):
            errors.append(f"answer {i} does not match transcript evidence")
    for key, state in objectives.items():
        for evidence in state.get("evidence", []):
            if not _quoted(transcript, evidence.get("transcript_index"), evidence.get("quote")):
                errors.append(f"objective {key} cites evidence that is not in the transcript")
        if state.get("closed_by") == "llm" and not state.get("evidence"):
            errors.append(f"objective {key} was closed by the model without evidence")
    for i, finding in enumerate((record.get("analysis") or {}).get("findings", [])):
        quotes = finding.get("quotes", [])
        if not quotes or any(not _quoted(transcript, q.get("transcript_index"), q.get("quote")) for q in quotes):
            errors.append(f"finding {i} is not supported by verbatim transcript quotes")
    if record.get("themes") != sorted({t for a in answers for t in a.get("themes", [])}):
        errors.append("aggregate themes disagree with answer themes")
    for event in record.get("interruptions", []):
        idx = event.get("assistant_index")
        if not isinstance(idx, int) or not 0 <= idx < len(transcript) or transcript[idx].get("delivery") != "interrupted":
            errors.append("interruption does not identify interrupted assistant prompt")
    return {"passed": not errors, "errors": errors, "scope": "structural only; human language and theme review required"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    report = validate_record(json.loads(parser.parse_args().record.read_text()))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
