"""
Точный WPM-счётчик — единая точка истины для всего проекта.

wpm_to_delay_ns(wpm, text) -> int
    Возвращает задержку в наносекундах для данного текста при данном WPM.
    Формула: count_words(text) * 60_000_000_000 // wpm

measure_actual_wpm(word_count, elapsed_ns) -> float
    Вычисляет фактический WPM по числу слов и затраченному времени.

class WpmWindow:
    Скользящее окно для измерения среднего WPM за последние N секунд.
    - add(words, elapsed_ns)
    - current_wpm() -> float
    - Используется в autotyper для отображения реального WPM
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Tuple

from .segmenter import count_words

_NS_PER_MINUTE = 60_000_000_000


def wpm_to_delay_ns(wpm: int, text: str) -> int:
    """Return the typing delay in nanoseconds for `text` at `wpm` words/minute.

    Uses the same formula as combo.py: count_words(text) * 60_000_000_000 // wpm.
    """
    if wpm <= 0:
        raise ValueError(f"wpm must be positive, got {wpm}")
    words = count_words(text)
    return words * _NS_PER_MINUTE // wpm


def measure_actual_wpm(word_count: int, elapsed_ns: int) -> float:
    """Return actual WPM given the number of words and elapsed time in nanoseconds.

    Returns 0.0 when elapsed_ns <= 0 (division guard).
    """
    if elapsed_ns <= 0:
        return 0.0
    return word_count * _NS_PER_MINUTE / elapsed_ns


class WpmWindow:
    """Sliding window that measures average WPM over the last `window_ns` nanoseconds.

    Usage::

        win = WpmWindow(window_s=10)
        win.add(words=5, elapsed_ns=1_000_000_000)
        print(win.current_wpm())   # 300.0

    Call ``add(words, elapsed_ns)`` every time a chunk is delivered.
    ``elapsed_ns`` is the typing duration of that chunk (not wall-clock since last
    call) so the measurement stays accurate even when the typist is idle.
    """

    def __init__(self, window_s: float = 10.0) -> None:
        self._window_ns: int = int(window_s * 1e9)
        # each entry: (cumulative_ns_at_end, words)
        self._entries: Deque[Tuple[int, int]] = deque()
        self._total_words: int = 0
        self._total_ns: int = 0

    def add(self, words: int, elapsed_ns: int) -> None:
        """Record a delivered chunk of `words` words that took `elapsed_ns` ns to type."""
        if words <= 0 or elapsed_ns <= 0:
            return
        self._total_ns += elapsed_ns
        self._total_words += words
        self._entries.append((self._total_ns, words))
        self._evict()

    def _evict(self) -> None:
        """Drop entries that are outside the sliding window."""
        cutoff = self._total_ns - self._window_ns
        while self._entries and self._entries[0][0] <= cutoff:
            _, w = self._entries.popleft()
            self._total_words -= w

    def current_wpm(self) -> float:
        """Return current average WPM over the window, or 0.0 if no data."""
        if not self._entries:
            return 0.0
        # time span covered by the entries still inside the window
        window_ns = min(self._total_ns, self._window_ns)
        if window_ns <= 0:
            return 0.0
        return measure_actual_wpm(self._total_words, window_ns)

    def reset(self) -> None:
        """Clear all accumulated data."""
        self._entries.clear()
        self._total_words = 0
        self._total_ns = 0
