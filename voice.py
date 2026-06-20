"""
voice.py — microphone input + spoken output for JARVIS.

We avoid PyAudio (which needs a C++ compiler on Python 3.14) and instead use
`sounddevice` to capture the mic. Captured audio is handed to Google's free
speech recognizer via the SpeechRecognition package. Speech output uses
pyttsx3 (Windows SAPI5 voices, fully offline).

Listening uses a snappy voice-activity detector: the room's noise floor is
measured once and cached, capture starts the instant you speak (with a small
pre-roll so the first word isn't clipped), and a short trailing silence ends
the phrase. `listen()` returns a Result so the UI can tell apart "no speech",
"couldn't understand", and "network error".
"""

import collections
import queue

import numpy as np
import sounddevice as sd
import speech_recognition as sr

# Text-to-speech: prefer driving Windows SAPI directly via win32com — it speaks
# reliably when called repeatedly from a worker thread. pyttsx3 is kept only as
# a fallback (it has a known bug where it speaks just once inside a loop).
try:
    import pythoncom
    import win32com.client
    _HAS_SAPI = True
except Exception:
    _HAS_SAPI = False

try:
    import pyttsx3
except Exception:
    pyttsx3 = None

# Audio capture settings
SAMPLE_RATE = 16000          # Hz — what Google's recognizer likes
CHANNELS = 1
BLOCK = 800                  # 0.05s blocks — snappier detection
PREROLL_BLOCKS = 4           # ~0.2s kept before speech onset (avoids clipping)
SILENCE_BLOCKS = 14          # ~0.7s of silence ends a phrase
MAX_BLOCKS = 240             # ~12s hard cap on one phrase
START_TIMEOUT_BLOCKS = 160   # ~8s to start talking before we give up
CALIB_BLOCKS = 6             # ~0.3s one-time noise calibration

# Result statuses returned by listen()
OK = "ok"
NO_SPEECH = "no_speech"        # silence / nobody spoke
UNCLEAR = "unclear"            # heard sound but couldn't transcribe
NET_ERROR = "net_error"        # recognizer/network failure
MIC_ERROR = "mic_error"        # capture failure


class Result:
    """Outcome of one listen() call."""

    def __init__(self, status: str, text: str = ""):
        self.status = status
        self.text = text

    @property
    def ok(self) -> bool:
        return self.status == OK and bool(self.text)

    def __bool__(self) -> bool:
        return self.ok

    def __str__(self) -> str:
        return self.text


def _rms(block: np.ndarray) -> float:
    """Root-mean-square loudness of an int16 audio block."""
    if block.size == 0:
        return 0.0
    x = block.astype(np.float32)
    return float(np.sqrt(np.mean(x * x)))


class Voice:
    def __init__(self, rate: int = 185):
        self._recognizer = sr.Recognizer()
        # Measured once, then reused so we never throw away the start of speech.
        self._noise_floor = None

        # Set up text-to-speech. SAPI must be initialised on the SAME thread
        # that will call speak() (here: the voice worker thread).
        self._sapi = None
        self._engine = None
        if _HAS_SAPI:
            try:
                pythoncom.CoInitialize()
                self._sapi = win32com.client.Dispatch("SAPI.SpVoice")
                self._sapi.Rate = 1  # -10..10; ~ a brisk, natural pace
            except Exception as exc:
                print(f"(sapi init failed, using fallback: {exc})")
                self._sapi = None
        if self._sapi is None and pyttsx3 is not None:
            try:
                self._engine = pyttsx3.init()
                self._engine.setProperty("rate", rate)
            except Exception as exc:
                print(f"(pyttsx3 init failed: {exc})")

    # -- speaking -----------------------------------------------------------
    def speak(self, text: str) -> None:
        if not text:
            return
        # Primary: direct SAPI (synchronous — returns when speech finishes).
        if self._sapi is not None:
            try:
                self._sapi.Speak(text)
                return
            except Exception as exc:
                print(f"(sapi speak error: {exc})")
        # Fallback: pyttsx3.
        if self._engine is not None:
            try:
                self._engine.say(text)
                self._engine.runAndWait()
            except Exception as exc:
                print(f"(tts error: {exc})")
        else:
            print(f"(no TTS available) JARVIS: {text}")

    # -- thresholds ---------------------------------------------------------
    def _start_threshold(self) -> float:
        floor = self._noise_floor if self._noise_floor is not None else 60.0
        return max(floor * 2.0, floor + 200.0, 200.0)

    # -- listening ----------------------------------------------------------
    def _record_phrase(self) -> bytes:
        """Capture one spoken phrase. Returns raw int16 PCM bytes ('' if none)."""
        q: "queue.Queue[np.ndarray]" = queue.Queue()

        def callback(indata, frames, time_info, status):  # noqa: ARG001
            # Keep this callback as light as possible — it runs on the audio
            # thread and must not be starved.
            q.put(indata.copy().reshape(-1))

        preroll = collections.deque(maxlen=PREROLL_BLOCKS)
        collected = []
        had_speech = False
        silence_run = 0
        waited = 0
        calib = []  # only used the first time, to learn the noise floor

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=BLOCK,
            callback=callback,
        ):
            while True:
                block = q.get()
                level = _rms(block)

                # One-time noise calibration. Crucially, if the user is already
                # talking we BAIL out immediately instead of mis-measuring and
                # discarding their words.
                if self._noise_floor is None and len(calib) < CALIB_BLOCKS:
                    if level > 600.0:  # clearly speech, not room tone
                        self._noise_floor = 60.0  # safe default; refine later
                    else:
                        calib.append(level)
                        preroll.append(block)
                        if len(calib) == CALIB_BLOCKS:
                            self._noise_floor = sum(calib) / len(calib)
                        continue

                start_thr = self._start_threshold()
                keep_thr = start_thr * 0.6  # hysteresis: easier to keep going

                if not had_speech:
                    preroll.append(block)
                    waited += 1
                    if level > start_thr:
                        had_speech = True
                        collected.extend(preroll)  # include the onset
                    elif waited > START_TIMEOUT_BLOCKS:
                        return b""
                    continue

                collected.append(block)
                if level <= keep_thr:
                    silence_run += 1
                else:
                    silence_run = 0

                if silence_run >= SILENCE_BLOCKS or len(collected) >= MAX_BLOCKS:
                    break

        if not collected:
            return b""
        audio = np.concatenate(collected).astype(np.int16)
        return audio.tobytes()

    def listen(self) -> Result:
        """Record a phrase and transcribe it. Returns a Result."""
        print("(listening...)")
        try:
            raw = self._record_phrase()
        except Exception as exc:
            print(f"(mic error: {exc})")
            return Result(MIC_ERROR)

        if not raw:
            return Result(NO_SPEECH)

        audio = sr.AudioData(raw, SAMPLE_RATE, 2)  # 2 = 16-bit samples
        try:
            text = self._recognizer.recognize_google(audio)
            return Result(OK, text) if text else Result(UNCLEAR)
        except sr.UnknownValueError:
            return Result(UNCLEAR)
        except sr.RequestError as exc:
            print(f"(speech network error: {exc})")
            return Result(NET_ERROR)
        except Exception as exc:
            print(f"(speech recognition error: {exc})")
            return Result(NET_ERROR)


def list_microphones() -> str:
    """Return a human-readable list of input devices (for troubleshooting)."""
    lines = []
    for i, dev in enumerate(sd.query_devices()):
        if dev.get("max_input_channels", 0) > 0:
            lines.append(f"  [{i}] {dev['name']}")
    return "\n".join(lines) or "(no input devices found)"


if __name__ == "__main__":
    # Quick self-test: python voice.py
    print("Input devices:")
    print(list_microphones())
    v = Voice()
    v.speak("Voice test. Say something now.")
    res = v.listen()
    print(f"status={res.status!r} text={res.text!r}")
