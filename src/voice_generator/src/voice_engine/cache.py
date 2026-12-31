"""Bounded LRU audio segment cache to avoid redundant TTS synthesis."""

from __future__ import annotations

from collections import OrderedDict
from hashlib import sha256
import json
from threading import Lock

from .providers.base import SynthesizedAudio


class AudioSegmentCache:
    """Thread-safe in-memory LRU cache for effective speech and synthesis settings."""

    def __init__(self, max_entries: int = 512) -> None:
        self._max_entries = max(1, max_entries)
        self._store: OrderedDict[str, SynthesizedAudio] = OrderedDict()
        self._lock = Lock()

    @staticmethod
    def make_key(provider_id: str, voice_id: str, speed: float, spoken_text: str,
                 *, speech_version: str = "", locale: str | None = None) -> str:
        payload = json.dumps((provider_id, voice_id, speed, speech_version, locale, spoken_text), ensure_ascii=False).encode("utf-8")
        return sha256(payload).hexdigest()

    def get(self, key: str) -> SynthesizedAudio | None:
        with self._lock:
            item = self._store.get(key)
            if item is not None:
                self._store.move_to_end(key)
            return item

    def put(self, key: str, value: SynthesizedAudio) -> None:
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = value
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


GLOBAL_AUDIO_CACHE = AudioSegmentCache()
