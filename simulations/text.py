"""No-key, deterministic scenario regression harness using the real policy."""
import argparse
import json
from app.interview import Interview
from app.validation import validate_record
from simulations.scenarios import SCENARIOS

def run(name):
    scenario = SCENARIOS[name]
    session = Interview(language=scenario.language)
    session.start()
    session.speaking()
    if scenario.interrupt_greeting:
        session.interrupted()
    else:
        session.spoken()
    for utterance in scenario.turns:
        session.respond(utterance)
        session.speaking()
        session.spoken()
    record = session.record()
    record["verification"] = {"mode": "synthetic_text", "audio_measured": False,
                              "scenario": name, "expected_status": scenario.expected_status,
                              "structural_validation": validate_record(record)}
    assert record["status"] == scenario.expected_status, (name, record["status"])
    assert record["verification"]["structural_validation"]["passed"]
    return record

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=[*SCENARIOS, "all"], default="mixed")
    args = parser.parse_args()
    result = [run(n) for n in SCENARIOS] if args.scenario == "all" else run(args.scenario)
    print(json.dumps(result, ensure_ascii=False, indent=2))
if __name__ == "__main__":
    main()
