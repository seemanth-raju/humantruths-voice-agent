import wave
from array import array

from simulations.audio import Timeline, error_rates, RATE


def test_recognition_error_rates():
    assert error_rates("Parlons français!", "parlons francais") == {"wer": 0.0, "cer": 0.0}
    assert error_rates("oui nandimi", "oui") ["wer"] == 0.5
    assert error_rates("oui", "") ["wer"] == 1.0


def test_timeline_preserves_two_channels(tmp_path):
    timeline = Timeline()
    timeline.add(0, array("h", [123] * 320).tobytes())
    timeline.add(1, array("h", [-456] * 320).tobytes())
    path = tmp_path / "call.wav"
    assert timeline.save(path) > 0
    with wave.open(str(path), "rb") as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (2, 2, RATE)
        frames = array("h")
        frames.frombytes(wav.readframes(wav.getnframes()))
        assert 123 in frames[::2]
        assert -456 in frames[1::2]
        assert any(left == 123 and right == -456 for left, right in zip(frames[::2], frames[1::2]))


def test_reuse_validates_reference_and_pcm(tmp_path):
    import json
    import pytest
    from simulations.audio import reuse_clips, write_wav
    from simulations.scenarios import Scenario
    source = tmp_path / 'source'; source.mkdir()
    output = tmp_path / 'output'; output.mkdir()
    scenario = Scenario('fr', ('Oui',), 'completed')
    (source / 'participant_manifest.json').write_text(json.dumps({'references': ['Oui']}))
    pcm = array('h', [200] * 320).tobytes()
    write_wav(source / 'participant_01.wav', pcm)
    assert reuse_clips(source, scenario, output) == [pcm]
    with pytest.raises(ValueError, match='references'):
        reuse_clips(source, Scenario('fr', ('Non',), 'consent_declined'), output)
