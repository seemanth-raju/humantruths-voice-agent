"""Listening sounds ("Mm-hm") played the moment the participant finishes a turn.

A person on a call makes a small sound while they think; a bot that stays silent for
two seconds feels like a form. The sounds are synthesised once per call in the
interviewer's own voice, then played from memory, so they add no latency. They carry no
content: the next question is still decided by the interviewer model and the policy.
"""
import array
import asyncio
import os
import random

SAMPLE_RATE = 24000
# Non-lexical on purpose: safe in every interview language, never a judgement of the answer.
SOUNDS = {
    "en": ("Mm-hm.", "Mm.", "Mhm, okay.", "Right."),
    "fr": ("Mm-hm.", "Mm.", "D'accord.", "Oui."),
    "ln": ("Mm-hm.", "Mm.", "Ɛɛ."),
}


def trim(pcm, threshold=350, pad=int(SAMPLE_RATE * 0.03)):
    """Cut leading and trailing silence so the sound lands promptly."""
    samples = array.array("h", pcm[:len(pcm) // 2 * 2])
    loud = [i for i, v in enumerate(samples) if abs(v) > threshold]
    if not loud:
        return b""
    return samples[max(0, loud[0] - pad):loud[-1] + pad].tobytes()


class Fillers:
    def __init__(self, clips=None):
        self.clips = clips or {}   # language -> [(text, pcm)]
        self._last = None

    def pick(self, language):
        options = [c for c in self.clips.get(language, ()) if c[0] != self._last]
        if not options:
            return None
        choice = random.choice(options)
        self._last = choice[0]
        return choice

    async def load(self, http, language, voice_id, model, key):
        """Fetch this call's clips in the background; any failure just means no filler."""
        async def one(text):
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=pcm_{SAMPLE_RATE}"
            try:
                async with asyncio.timeout(15):
                    async with http.post(url, headers={"xi-api-key": key},
                                         json={"text": text, "model_id": model}) as response:
                        if response.status != 200:
                            return None
                        pcm = trim(await response.read())
            except Exception:
                return None
            # Longer than ~1.2 s is not a backchannel; the model misread the text.
            return (text, pcm) if 0 < len(pcm) <= SAMPLE_RATE * 2 * 1.2 else None
        languages = [language] if language == "en" else ["ln", "fr"]
        for code in languages:
            # One at a time: Eleven v3 allows few parallel requests (3 on the plan tested), and
            # the greeting is being synthesised right now. It must never lose its slot to these.
            clips = [c for c in [await one(t) for t in SOUNDS[code]] if c]
            if clips:
                self.clips[code] = clips
        print(f"Listening sounds ready: {sum(len(v) for v in self.clips.values())}.", flush=True)


def build_fillers(http, language):
    """Start loading clips; returns the (initially empty) set at once."""
    fillers = Fillers()
    if (os.getenv("FILLERS", "1") != "1" or os.getenv("TTS_PROVIDER") != "elevenlabs"
            or not os.getenv("ELEVENLABS_API_KEY") or not os.getenv("ELEVENLABS_VOICE_ID")):
        return fillers, None
    model = ((os.getenv("ELEVENLABS_ENGLISH_MODEL") or os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5"))
             if language == "en" else "eleven_v3")
    task = asyncio.create_task(fillers.load(http, language, os.environ["ELEVENLABS_VOICE_ID"], model,
                                            os.environ["ELEVENLABS_API_KEY"]))
    return fillers, task
