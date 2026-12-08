"""Local Whisper STT sharing one loaded model across calls."""

from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language

# Biases Whisper towards the words this domain needs (ids, model names) without constraining what callers say.
INITIAL_PROMPT = ("Volt Motors customer care call about a Volt S or Volt X electric car: delivery, order number "
                  "ORD-2041, home charger CHG-7701, the app, warranty claim WC-311, refund.")


class SharedWhisperSTT(WhisperSTTService):
    """Pipecat's faster-whisper service, minus its per-instance model load.

    Whisper is segmented, not streaming: Pipecat buffers the caller's audio while VAD hears speech and transcribes the
    whole utterance when they stop. The model is created with num_workers = concurrent calls, so calls transcribe in
    parallel threads.
    """

    def __init__(self, model, *, model_name: str, **kwargs):
        self._shared_model = model  # read by _load(), which the parent constructor calls
        super().__init__(settings=WhisperSTTService.Settings(model=model_name, language=Language.EN,
                                                             no_speech_prob=0.4, initial_prompt=INITIAL_PROMPT),
                         **kwargs)

    def _load(self):
        self._model = self._shared_model
