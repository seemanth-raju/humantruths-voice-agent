# Browser demo: participant read-aloud script

**Use only as a synthetic test participant.** These are fictional answers, not medical advice or real personal information. The Lingala lines are draft examples in Latin script and should be reviewed by a fluent speaker before presenting as linguistically validated. You do not have to understand the agent's spoken language: use the expected English meaning in the table to follow the conversation.

## Start

1. From the project folder run `./scripts/run.sh --record` if the server is not already running.
2. Open http://127.0.0.1:7860/client and connect; grant microphone permission.
3. Wear headphones to prevent feedback. Speak one line at a time, then wait for the bot to finish. Only intentionally interrupt on the first line.
4. If the agent asks an unexpected clarification, repeat your last line clearly instead of proceeding blindly. The scripted order is an ideal path, not an exact audio-recognition guarantee.

## Main interview

| Step | Expected agent action (English meaning) | Read this aloud | Meaning of your reply |
|---:|---|---|---|
| 1 | Greeting, AI disclosure and request for consent | **Zongela lisusu.** | Repeat that, please. (Say during greeting to test interruption.) |
| 2 | Repeats consent request | **Oui, nandimi.** | Yes, I agree. (French/Lingala mix; live smoke-tested.) |
| 3 | Are you 18 or older? | **Oui.** | Yes. |
| 4 | What comes to mind when you think of vaccines? | **Nabangi ba effets secondaires mpo nazali na mituna.** | I worry about side effects because I have questions. |
| 5 | Follow-up about concerns and reassurance | **Je ne connais pas tous les risques et je voudrais plus d'informations.** | I don't know all the risks and would like more information. |
| 6 | Tell me about an experience that shaped your view | **Parlons Lingala.** | Let's speak Lingala. (Bot should replay this question in Lingala.) |
| 7 | Repeats the experience question | **Ndeko na ngai azalaki na lopitalo.** | My sibling/relative was in the hospital. |
| 8 | Follow-up about experience or trust | **Nazali na confiance na monganga.** | I trust the doctor. |
| 9 | Where do you get vaccine information and why? | **Parlons français.** | Let's speak French. (Bot should replay the question in French.) |
| 10 | Repeats the information-source question | **Je demande au médecin parce que je lui fais confiance.** | I ask the doctor because I trust them. |
| 11 | What makes vaccine access easier or harder? | **Transport ezali mpasi mpe mbongo ezali moke.** | Transport is difficult and money is limited. |
| — | Warm thank-you and close | Wait for the goodbye, then disconnect. | No reply needed. |

The ideal outcome is consent and adult eligibility true, completed status, six answers, original mixed-language text, three language changes and at least one interruption. The actual transcript, recognition and delivery may differ; use the recording to diagnose deviations.

## Recovery phrases

| Read aloud | Meaning / expected action |
|---|---|
| Zongela lisusu. | Repeat current question. |
| Nandimi. | I agree. |
| Oui. | Yes. |
| Parlons français. | Continue in French. |
| Parlons Lingala. | Continue in Lingala. |
| Passer. | Skip the current research question (only after consent and eligibility). |
| Nalingi kotika. | I want to stop. |

Do not use the stop phrase in the main successful run. In a separate test, say "Nandimi te" (I do not agree) at consent; the agent should close without collecting research responses.

## Review after disconnect

```bash
./scripts/review.sh
```

This exports the latest record to `data/latest.json`, prints a summary and runs independent structural validation. The optional stereo WAV is under `data/recordings/<session-id>.wav` (participant left, agent right). It records server-side audio, which may differ from audible browser playback. Raw demo audio includes the greeting and consent; only enable recording for your own expressly consenting synthetic test. It is local, ignored by Git, and is not an actual browser screen recording.

For the 3–5 minute walkthrough, use macOS screen recording (Shift-Command-5) if you want to capture the browser visually. Keep the demo WAV for reviewing the conversation and for editing the video if necessary. The system screen recorder may not capture browser system audio by default. End the call and disconnect before checking the WAV.
