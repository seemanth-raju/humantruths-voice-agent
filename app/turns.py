"""Turn-taking rules on top of Pipecat: when the participant is done, when the agent stops."""
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.frames.frames import InterimTranscriptionFrame, TranscriptionFrame, UninterruptibleFrame
from pipecat.processors.frame_processor import FrameDirection
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_start import MinWordsUserTurnStartStrategy

from app.language import normalize

# One of these is enough to stop the agent mid-sentence.
URGENT = {"wait", "stop", "attends", "attendez", "arrete", "arretez", "zela", "tika"}
# Listening sounds: however many are strung together, the agent keeps talking.
BACKCHANNEL = {"hm", "hmm", "mm", "mmm", "mhm", "uh", "huh", "um", "ah", "oh", "ok", "okay", "yeah", "yes", "right",
               "sure", "hello", "oui", "ouais", "d", "accord", "voila", "ee", "iyo"}


class FinalWords(TranscriptionFrame, UninterruptibleFrame):
    """Final text that survives an interruption.

    The first live text of a turn raises an interruption, and Pipecat then empties every
    queue. When the final text arrived within milliseconds of it, the participant's words
    were discarded and the agent sat silent.
    """


class KeepsFinalWords:
    """Mixin for speech recognition services."""
    async def push_frame(self, frame, direction=FrameDirection.DOWNSTREAM):
        if type(frame) is TranscriptionFrame:
            frame.__class__ = FinalWords
        await super().push_frame(frame, direction)


class ConfidentSmartTurn(LocalSmartTurnAnalyzerV3):
    """Scores how finished the last words sounded, without blocking on the answer.

    Every pause lets the agent start preparing a reply silently; the score decides how
    long it stays quiet before saying it, so sounding finished is what buys a fast reply.
    """
    def __init__(self, *, threshold=0.85, **kwargs):
        super().__init__(**kwargs)
        self.threshold = threshold
        self.finished = None   # verdict on the most recent speech

    def _predict_endpoint(self, audio_array):
        result = super()._predict_endpoint(audio_array)
        self.finished = result["probability"] >= self.threshold
        result["prediction"] = 1
        return result


class BargeInStrategy(MinWordsUserTurnStartStrategy):
    """While the agent talks: "wait" stops it, "hmm okay" does not, other speech needs a few words."""
    async def _handle_transcription(self, frame: TranscriptionFrame | InterimTranscriptionFrame):
        if self._bot_speaking:
            words = normalize(frame.text).split()
            if any(w in URGENT for w in words) and len(words) < self._min_words:
                await self.trigger_user_turn_started()
                return ProcessFrameResult.STOP
            if all(w in BACKCHANNEL for w in words):
                await self.trigger_reset_aggregation()
                return ProcessFrameResult.CONTINUE
        return await super()._handle_transcription(frame)
