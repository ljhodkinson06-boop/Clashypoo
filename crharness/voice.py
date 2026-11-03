"""Spoken coaching lines.

Backends
  neural Microsoft's neural voices (the ones Edge's "Read aloud" uses) through edge-tts:
         natural and smooth. Each new line is sent to Microsoft's online speech service
         (~0.5 s), then cached on disk, so repeated lines play instantly and offline. Falls
         back to SAPI when the service can't be reached.
  sapi   Windows' built-in speech (SAPI 5 through pywin32): offline, ~50 ms to start talking
  print  console only
  none   silent (comments are still logged)

Speech runs on its own thread. A coaching line is only useful while the moment is fresh,
so lines that waited longer than `max_age_s` are dropped, and when several queue up the
most important one is said first.
"""

from __future__ import annotations

import hashlib
import heapq
import itertools
import threading
import time
from pathlib import Path

NEURAL_DEFAULT = "en-US-AndrewMultilingualNeural"
NEURAL_VOICES = {  # short names for --voice-name
    "andrew": "en-US-AndrewMultilingualNeural", "ava": "en-US-AvaMultilingualNeural",
    "emma": "en-US-EmmaMultilingualNeural", "brian": "en-US-BrianMultilingualNeural",
    "ryan": "en-GB-RyanNeural", "sonia": "en-GB-SoniaNeural", "aria": "en-US-AriaNeural",
    "guy": "en-US-GuyNeural", "jenny": "en-US-JennyNeural",
}
CACHE_DIR = Path(__file__).resolve().parent.parent / "runs" / "voice_cache"


class Voice:
    def __init__(self, backend: str = "sapi", rate: int = 2, volume: int = 100, voice: str | None = None,
                 max_age_s: float = 4.0, log=print):
        self.backend = backend
        self.rate, self.volume, self.voice_name = rate, volume, voice
        self.max_age_s = max_age_s
        self.log = log
        self._queue: list[tuple[int, int, float, str]] = []  # (-priority, seq, queued_at, text)
        self._seq = itertools.count()
        self._cv = threading.Condition()
        self._closed = False
        self.speaking = False
        self._thread: threading.Thread | None = None
        if backend in ("sapi", "neural"):
            run = self._run_sapi if backend == "sapi" else self._run_neural
            self._thread = threading.Thread(target=run, name="coach-voice", daemon=True)
            self._thread.start()

    def say(self, text: str, priority: int = 1, urgent: bool = False) -> None:
        """Queue a line. urgent lines skip the age limit (e.g. the post-game summary)."""
        if self.backend == "print":
            self.log(f"[voice] {text}")
        if self.backend not in ("sapi", "neural"):
            return
        with self._cv:
            queued_at = float("inf") if urgent else time.time()
            heapq.heappush(self._queue, (-priority, next(self._seq), queued_at, text))
            del self._queue[6:]  # never build a backlog
            heapq.heapify(self._queue)
            self._cv.notify()

    def busy(self) -> bool:
        with self._cv:
            return self.speaking or bool(self._queue)

    def close(self, wait: float = 0.0) -> None:
        deadline = time.time() + wait
        while wait and self.busy() and time.time() < deadline:
            time.sleep(0.1)
        with self._cv:
            self._closed = True
            self._cv.notify()

    def _next(self) -> str | None:
        with self._cv:
            while True:
                if self._closed:
                    return None
                now = time.time()
                self._queue = [q for q in self._queue if q[2] == float("inf") or now - q[2] <= self.max_age_s]
                heapq.heapify(self._queue)
                if self._queue:
                    self.speaking = True
                    return heapq.heappop(self._queue)[3]
                self._cv.wait(0.5)

    def _run_sapi(self) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            sp = win32com.client.Dispatch("SAPI.SpVoice")
            sp.Rate, sp.Volume = self.rate, self.volume
            if self.voice_name:
                for v in sp.GetVoices():
                    if self.voice_name.lower() in v.GetDescription().lower():
                        sp.Voice = v
                        break
            while (text := self._next()) is not None:
                try:
                    sp.Speak(text)  # blocks until said, which paces the queue
                finally:
                    with self._cv:
                        self.speaking = False
        finally:
            pythoncom.CoUninitialize()


    # ------------------------------------------------------------- neural
    def _neural_name(self) -> str:
        name = self.voice_name or NEURAL_DEFAULT
        return NEURAL_VOICES.get(name.lower(), name)

    def neural_clip(self, text: str) -> Path:
        """The line as an mp3, from the cache or the online service."""
        import asyncio

        import edge_tts

        voice, rate = self._neural_name(), f"{self.rate * 5:+d}%"  # SAPI-style -10..10 -> -50..+50%
        key = hashlib.sha1(f"{voice}|{rate}|{text}".encode()).hexdigest()[:16]
        path = CACHE_DIR / f"{key}.mp3"
        if not path.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{threading.get_ident()}.part")  # warm-up and speech can race
            asyncio.run(edge_tts.Communicate(text, voice, rate=rate).save(str(tmp)))
            try:
                tmp.replace(path)
            except OSError:
                if not path.exists():
                    raise
                tmp.unlink(missing_ok=True)  # the other writer finished first
        return path

    def warm(self, lines: list[str], workers: int = 6) -> threading.Thread | None:
        """Voice these lines into the cache in the background (each new line takes seconds
        online, too slow to wait for mid-battle)."""
        if self.backend != "neural":
            return None

        def run() -> None:
            from concurrent.futures import ThreadPoolExecutor

            def one(text: str) -> bool:
                try:
                    self.neural_clip(text)
                    return True
                except Exception:
                    return False

            with ThreadPoolExecutor(workers) as pool:
                done = list(pool.map(one, lines))
            for i, text in enumerate(lines):  # the service turns away some parallel requests
                if not done[i]:
                    time.sleep(0.5)
                    done[i] = one(text)
            self.log(f"[voice] {sum(done)}/{len(lines)} lines ready")

        t = threading.Thread(target=run, name="voice-warm", daemon=True)
        t.start()
        return t

    def _run_neural(self) -> None:
        fallback = None  # a SAPI voice, created the first time the service fails
        while (text := self._next()) is not None:
            try:
                try:
                    _play_mp3(self.neural_clip(text), self.volume)
                except Exception as e:
                    if fallback is None:
                        self.log(f"[voice] neural voice unavailable ({e}); using Windows speech")
                        import win32com.client

                        fallback = win32com.client.Dispatch("SAPI.SpVoice")
                        fallback.Rate, fallback.Volume = self.rate, self.volume
                    fallback.Speak(text)
            finally:
                with self._cv:
                    self.speaking = False


_mci_lock = threading.Lock()


def _play_mp3(path: Path, volume: int = 100) -> None:
    """Play an mp3 to the end through Windows' MCI (winmm), no extra dependencies."""
    import ctypes

    mci = ctypes.windll.winmm.mciSendStringW

    def send(cmd: str) -> None:
        err = mci(cmd, None, 0, None)
        if err:
            buf = ctypes.create_unicode_buffer(256)
            ctypes.windll.winmm.mciGetErrorStringW(err, buf, 256)
            raise OSError(f"MCI: {buf.value} ({cmd.split()[0]})")

    with _mci_lock:
        send(f'open "{path}" type mpegvideo alias coachline')
        try:
            send(f"setaudio coachline volume to {max(0, min(100, volume)) * 10}")
            send("play coachline wait")
        finally:
            mci("close coachline", None, 0, None)


def list_voices() -> list[str]:
    import win32com.client

    return [v.GetDescription() for v in win32com.client.Dispatch("SAPI.SpVoice").GetVoices()]
