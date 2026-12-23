"""Speech service factories: replace either service without touching interview policy."""
import os


def required(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing {name}. Configure it in .env before connecting.")
    return value


def build_stt(language="en", *, provider=None):
    provider = (provider or language == "en" and os.getenv("ENGLISH_STT_PROVIDER")
                or os.getenv("STT_PROVIDER", "deepgram"))
    if provider == "deepgram":
        if language != "en":
            raise ValueError("Use Gladia for the Lingala/French profile")
        from pipecat.services.deepgram.stt import DeepgramSTTService
        from pipecat.transcriptions.language import Language
        return DeepgramSTTService(api_key=required("DEEPGRAM_API_KEY"),
                                  settings=DeepgramSTTService.Settings(
                                      model=os.getenv("DEEPGRAM_MODEL", "nova-3"),
                                      language=Language.EN, interim_results=True))
    if provider == "gladia":
        from app.gladia import ProxyAwareGladiaSTTService
        from pipecat.services.gladia.config import LanguageConfig, RealtimeProcessingConfig
        # Restrict automatic detection to the interview's intended languages.
        # English is deliberately separate; it can outcompete low-resource Lingala.
        languages = (["en"] if language == "en" else
                     ["ln"] if os.getenv("GLADIA_LINGALA_ONLY") == "1" else
                     ["fr", "ln"] if language == "fr" else ["ln", "fr"])
        # Pipecat waits 1.49 s for transcripts by default. Late pieces join the answer
        # silently here, so act on the first one instead.
        return ProxyAwareGladiaSTTService(api_key=required("GLADIA_API_KEY"),
                                ttfs_p99_latency=float(os.getenv("STT_FINAL_WAIT_SECONDS", "0.7")),
                                url=os.getenv("GLADIA_API_URL", "https://api.gladia.io/v2/live"),
                                settings=ProxyAwareGladiaSTTService.Settings(
                                    model=os.getenv("GLADIA_MODEL", "solaria-1"),
                                    language_config=LanguageConfig(
                                        languages=languages, code_switching=len(languages) > 1),
                                    realtime_processing=RealtimeProcessingConfig(translation=False)))
    if provider == "elevenlabs":
        from app.protocol import PROMPTS
        from app.scribe import ContextualScribeSTTService
        # Segments are committed by the pipeline's own VAD. Lingala needs both the language
        # hint and the agent's opening as context (see app/scribe.py); app.language.to_latin
        # undoes any Cyrillic spelling that still slips through.
        # simulations/compare_stt.py, 8 synthetic clips: 8-9% letter error, Gladia 17%.
        return ContextualScribeSTTService(
            context=PROMPTS[language]["greeting"] if language != "en" else "",
            api_key=required("ELEVENLABS_API_KEY"),
            ttfs_p99_latency=float(os.getenv("STT_FINAL_WAIT_SECONDS", "0.7")),
            settings=ContextualScribeSTTService.Settings(
                model=os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2_realtime"),
                # The live endpoint rejects Pipecat's "ln"; it wants three-letter codes.
                language={"en": "eng", "fr": "fra", "ln": "lin"}[language]))
    raise ValueError(f"Unsupported STT_PROVIDER: {provider}")


def build_tts(http_session=None, *, voice_id=None, language="en"):
    provider = os.getenv("TTS_PROVIDER", "cartesia")
    if provider == "cartesia":
        if language != "en":
            raise ValueError("Use Eleven v3 for Lingala/French TTS")
        from pipecat.services.cartesia.tts import CartesiaTTSService
        from pipecat.transcriptions.language import Language
        return CartesiaTTSService(api_key=required("CARTESIA_API_KEY"),
                                  settings=CartesiaTTSService.Settings(
                                      model=os.getenv("CARTESIA_MODEL", "sonic-3"),
                                      voice=voice_id or required("CARTESIA_VOICE_ID"), language=Language.EN))
    if provider == "elevenlabs":
        from pipecat.services.elevenlabs.tts import (
            ELEVENLABS_MULTILINGUAL_MODELS, ElevenLabsTTSService, ElevenLabsHttpTTSService,
        )
        from pipecat.transcriptions.language import Language
        # Pipecat 0.0.108 only allowlists Flash/Turbo v2.5 for the language_code
        # field. ElevenLabs documents v3 support; extend the pinned adapter's
        # allowlist rather than silently dropping the Lingala/French hint.
        ELEVENLABS_MULTILINGUAL_MODELS.add("eleven_v3")
        model = (os.getenv("ELEVENLABS_ENGLISH_MODEL") or os.getenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
                 if language == "en" else "eleven_v3")
        hint = Language(language)
        if http_session is not None:
            return ElevenLabsHttpTTSService(
                api_key=required("ELEVENLABS_API_KEY"), aiohttp_session=http_session,
                settings=ElevenLabsHttpTTSService.Settings(
                    voice=voice_id or required("ELEVENLABS_VOICE_ID"), model=model, language=hint))
        if model in {"eleven_v3", "eleven_v4", "eleven_v4_turbo"}:
            raise ValueError("Eleven v3/v4 requires an aiohttp ClientSession")
        return ElevenLabsTTSService(api_key=required("ELEVENLABS_API_KEY"),
                                    settings=ElevenLabsTTSService.Settings(
                                        voice=voice_id or required("ELEVENLABS_VOICE_ID"),
                                        model=model, language=hint))
    raise ValueError(f"Unsupported TTS_PROVIDER: {provider}")
