import asyncio
import os
import stat
import wave
from app.recording import DemoRecording

def test_demo_wav_format_and_permissions(tmp_path):
    recording = DemoRecording(tmp_path, "synthetic-session")
    recording.write(b"\0" * 16000 * 4, 16000, 2)
    metadata = asyncio.run(recording.close())
    assert metadata["duration_seconds"] == 1
    with wave.open(str(recording.path)) as f:
        assert f.getnchannels() == 2
        assert f.getsampwidth() == 2
        assert f.getframerate() == 16000
        assert f.getnframes() == 16000
    assert stat.S_IMODE(os.stat(recording.path).st_mode) == 0o600


def test_demo_recording_real_pipecat_frames(tmp_path):
    import struct
    from pipecat.frames.frames import InputAudioRawFrame, OutputAudioRawFrame
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineTask, PipelineParams

    async def run():
        recording = DemoRecording(tmp_path, "frame-session")
        await recording.start()
        task = PipelineTask(Pipeline([recording.processor]), params=PipelineParams(
            audio_in_sample_rate=16000, audio_out_sample_rate=16000))
        runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
        await task.queue_frames([
            InputAudioRawFrame(struct.pack("<h", 1000) * 320, 16000, 1),
            OutputAudioRawFrame(struct.pack("<h", -1000) * 320, 16000, 1),
        ])
        await task.stop_when_done()
        await asyncio.wait_for(runner, 5)
        result = await recording.close()
        return recording.path, result

    path, result = asyncio.run(run())
    assert result and result["duration_seconds"] > 0
    with wave.open(str(path)) as f:
        arr = struct.unpack("<" + "h" * (f.getnframes() * 2), f.readframes(f.getnframes()))
        assert any(x != 0 for x in arr[0::2])
        assert any(x != 0 for x in arr[1::2])
