# Evaluation and walkthrough

## Test matrix (initial and regression checks)

| Scenario | Expected outcome | Verification |
|---|---|---|
| Mixed Lingala/French, repeat, switches and follow-ups | Completed, six answer records, evidence links, barge-in | Text + Pipecat synthetic frames |
| English regression | Completed | Text + frame regression |
| Refuses in Lingala | Consent declined, zero research answers | Text/unit |
| Answers French age under 18 | Ineligible, zero research answers | Text/unit |
| Unclear acknowledgement followed by withdrawal | Clarify, then stop | Text/unit |
| Skips all research items | Completed with explicit skipped outcomes | Text/unit |
| Mutated transcript evidence | Independent validator flags mismatch | Unit |
| Synthetic English consent over live audio | Eligibility phase | Gladia + ElevenLabs |
| Synthetic mixed consent "Oui, nandimi" over live audio | Eligibility phase | Gladia + ElevenLabs |
| Synthetic French switch during Lingala greeting, then mixed-language turns | Actual audio-triggered barge-in, French response, gates and withdrawal | `./scripts/simulate.sh audio --scenario demo` |

The audio harness records the paced Pipecat output and the injected participant PCM on separate stereo channels, preserving overlap and silence on the same timeline. It stores the provider's final transcription segments and language labels, normalized word and character error rates against scripted text, and expected versus actual interview transitions. A failed transition halts the scripted participant rather than pretending success. The report is synthetic evaluation evidence, not a native-speaker accuracy benchmark or proof of browser playout.

### Historical v4 demo checkpoint

The six-turn `demo` scenario ran with real Gladia and ElevenLabs in 85.1 seconds. All six expected state transitions matched, the greeting was interrupted by injected French speech, French switching and both eligibility gates succeeded, and the scripted withdrawal closed the interview. The first interruption signal reached the paced output 425.56 ms after the first injected participant PCM (not acoustic onset or actual browser cut-off). Four utterances matched normalized references exactly; the other two each had 40% WER on five-word references. The mixed utterance's final transcription was labelled French and contained a misspelling of `monganga`, so this is a successful state-machine/barge-in test, not a proof of accurate Lingala recognition. First response after barge-in was slow (12.19 seconds from recorded VAD stop to first output PCM); other turns ranged from 2.37 to 5.70 seconds. The local synthetic recording and report are in `data/simulations/french-barge-in-test/`.

### Historical v4 full interviews

| Scenario | Recorded duration | Matched turns | Research answers | Barge-in signal | Median server VAD-stop-to-first PCM |
|---|---:|---:|---:|---:|---:|
| French-led mixed, starts in Lingala | 112.77 s | 9/9 | 6 | 431.96 ms | 2,374.64 ms |
| English | 119.83 s | 9/9 | 6 | 411.83 ms | 2,328.66 ms |

Both completed and passed structural validation. Seven of nine mixed references and nine of nine English references matched after normalization; Lingala recognition still contained spelling errors and the mixed utterance was labelled French. Slow first responses remained visible (maximum 10.07 s and 10.38 s respectively). The browser replay and MP4 are recorded visualizations, not live WebRTC recordings. The endurance script has 24 scripted substantive answers and a measured 600-second minimum, but a live endurance result is still pending.

## Timing

Server monotonic timestamps capture VAD-stop-to-committed-turn, policy processing, turn-to-first-TTS-PCM and aggregate VAD-stop-to-first-audio. Actual speakers and network playout are not measured by the frame or provider harness. Null means unavailable; do not substitute an estimate.

| Live synthetic observation | VAD-stop-to-turn | Policy | Turn-to-first-audio | VAD-stop-to-first-audio |
|---|---:|---:|---:|---:|
| English consent | 1291.82 ms | 0.51 ms | 1140.12 ms | 2431.94 ms |
| Mixed consent | 1291.34 ms | 2.02 ms | 952.88 ms | 2244.21 ms |

These are isolated observations, not p50/p95, WER or quality benchmarks. To evaluate better: use labelled native-speaker audio for mixed utterances and gate accuracy, measure p50/p95 and interruption cut-off on real playback; compare endpointing and voice-model latency.

## Original walkthrough plan (superseded by the final recorded harness demo)

1. Briefly explain the behavioral-research goal and architecture; show the editable multilingual interview guide.
2. Run the automated tests and mixed frame simulation, show structured output and interruption marker.
3. Connect the local browser and demonstrate verbal consent, 18+ check, a mixed-language response, explicit French switch, interrupt/repeat and warm close.
4. Export the SQLite record, run independent structural validation and show answer evidence and latency. Clearly distinguish synthetic from real audio measurements.
5. Discuss provider tradeoffs, native review and latency limits.

This original checklist was superseded by the narrated harness walkthrough in `examples/walkthrough.mp4`. The browser English file-injection test verified live interruption and consent recognition; a full multilingual browser call is not claimed or required for the chosen harness submission.

## Final corrected-model regression, 22 December 2026

| Scenario | Duration | State matches | Answers | Input PCM → interruption signal | Median VAD stop → first PCM | Maximum |
|---|---:|---:|---:|---:|---:|---:|
| Mixed / v3 | 125.81 s | 9/9 | 6 | 431.41 ms | 2043.28 ms | 15190.17 ms |
| English / Flash | 100.09 s | 9/9 | 6 | 400.10 ms | 1533.42 ms | 6770.24 ms |

Both passed structural validation. The participant inputs are reused fictional clips from the initial runs, so the interviewer model and endpointing changes are compared with constant input. Mixed normalized exact match 7/9; English 9/9. The mixed maximum decomposes into 6332.97 ms VAD-stop-to-turn and 8857.20 ms turn-to-first-PCM. English maximum: 6522.65 ms and 247.59 ms. The mixed eligibility turn has a null VAD-stop metric, so the mixed latency summary uses eight measured values. These are per-call descriptive numbers, not p95 or guarantees. See the sample JSON and report files in `examples/`.

The 4:11 H.264/AAC walkthrough presents the actual stereo PCM and transcript events from the corrected mixed audio harness, with explicitly synthetic narration, architecture, evidence and limitations. It is a narrated demonstration of the recorded real-provider interaction, not a live browser screen capture. The initial recordings are retained locally only.

Final automated verification: 57 tests passed, all six deterministic text scenarios passed. Both final sample records passed the independent structural validator. Docker artifact build and runtime remain unverified (local Docker daemon and Compose plugin unavailable).

## Optional hybrid LLM extension

Consent, eligibility and study progression remain deterministic. The optional Groq integration is schema-validated; semantic tags require exact transcript substrings and a generated question is allowed only in approved follow-up slots. Invalid/late model responses fall back to reviewed prompts. The 68-test suite covers actual Pipecat delivery of an injected model response, refusal/minor/skip isolation, repeat, provider failure, evidence validation and interruption during inference. The existing sample recordings are deterministic baselines; no live Groq call is represented until a credential is configured and the smoke and `--require-llm` harness run pass.
