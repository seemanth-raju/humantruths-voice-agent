#!/usr/bin/env bash
# Print the latest (or --id) interview as a readable conversation, then validate it.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m app.export "$@" > data/latest.json.tmp
mv data/latest.json.tmp data/latest.json
.venv/bin/python - <<'PY'
import json
r = json.load(open("data/latest.json"))
print(f"Session {r['id']}  status={r['status']}  consent={r['consent']}  18+={r['eligible']}  "
      f"duration={r.get('duration_seconds')}s")
print()
turns = {t.get("assistant_index"): t for t in r["latency"] if t.get("kind") == "turn"}
for i, t in enumerate(r["transcript"]):
    who = "AGENT" if t["role"] == "assistant" else "YOU  "
    tag = ""
    if t["role"] == "assistant":
        tag = f" [{t.get('prompt_id')}{', llm' if t.get('prompt_source') == 'llm' else ''}, {t['delivery']}]"
        m = turns.get(i)
        if m:
            parts = [f"to audio {m['vad_stop_to_first_audio_ms']:.0f} ms" if m.get("vad_stop_to_first_audio_ms") else None,
                     f"llm {m['llm']['latency_ms']:.0f} ms ({m['llm']['status']})" if m.get("llm") else None]
            tag += "  " + ", ".join(p for p in parts if p)
    print(f"{i:>3} {who}{tag}\n      {t['text']}")
    if t.get("gloss_en") and t["gloss_en"] != t["text"]:
        print(f"      EN: {t['gloss_en']}")
print()
print("Objectives:", ", ".join(f"{k}={v['status']}/{v['closed_by']}" for k, v in r["objectives"].items()))
heard = sorted(min(x["vad_stop_to_first_audio_ms"], x.get("vad_stop_to_filler_ms") or 1e9) for x in r["latency"]
               if x.get("kind") == "turn" and x.get("vad_stop_to_first_audio_ms") is not None)
if heard:
    print(f"End of speech -> first sound of any kind, listening sounds included: median {heard[len(heard)//2]:.0f} ms")
lat = sorted(x["vad_stop_to_first_audio_ms"] for x in r["latency"]
             if x.get("kind") == "turn" and x.get("vad_stop_to_first_audio_ms") is not None)
if lat:
    print(f"End of speech -> first audio: median {lat[len(lat)//2]:.0f} ms, max {lat[-1]:.0f} ms over {len(lat)} turns")
print(f"Agent spoke before participant was done: {len(r.get('withdrawn', []))}  Answers joined after a pause: {r.get('continuations', 0)}")
for w in r.get("withdrawn", []):
    print(f"  withdrawn: {w['text'][:110]}")
for w in r.get("dropped_segments", []):
    print(f"  stray phrase left out: {w['text']} (recogniser confidence {w['confidence']})")
print(f"Participant interruptions: {len(r['interruptions'])}  Silence check-ins: {len(r.get('idle_events', []))}  "
      f"Language switches: {len(r['language_switches'])}")
a = r.get("analysis")
if a:
    print(f"\nAnalysis ({a['status']}): {a['summary_en']}")
    for f in a["findings"]:
        print(f"  - {f['theme']}: {f['finding_en']}")
        for q in f["quotes"]:
            print(f"      [{q['transcript_index']}] \"{q['quote']}\"")
if r.get("demo_recording"):
    print("Recording:", r["demo_recording"]["file"])
print("JSON: data/latest.json")
PY
.venv/bin/python -m app.validation data/latest.json
