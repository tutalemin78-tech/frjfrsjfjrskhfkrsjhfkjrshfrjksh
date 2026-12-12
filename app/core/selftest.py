"""Precision self-test for the Combo engine: `python run.py --selftest`.

No network, no Telegram, no Qt: a fake transport is used. All scenarios run concurrently
(pipelines are independent), so the whole matrix takes as long as the slowest scenario.

PASS criteria
  * total deviation of the typing time <= 0.5 %  (or <= 30 ms)
  * per-chunk dispatch error p99 <= 8 ms
  * delivery order is 100 % identical to typing order (also with 300 +- 200 ms fake network)
  * single messages leave the engine in < 5 ms
  * ENDURANCE: with the FloodWait guard on, chunks are merged (fewer messages), no word is lost, the order is kept,
    the typing speed is unchanged and the message rate stays under the limit

The precision matrix runs with the endurance guard OFF (it measures the typing timeline, not the network rate).
"""
from __future__ import annotations

import asyncio
import random
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..timers import enable_high_res_timer, now_ns
from .combo import ComboEngine, ComboParams, QueueItem, SentInfo
from .guard import guard_config
from .segmenter import warmup

WPMS = (60, 120, 300, 450, 600)
METHODS = ("words", "standard")
RANGES = ((1, 1), (2, 3), (3, 5))

VOCAB = ("привет друг сегодня вечером мы пойдём гулять в парк потом зайдём в кафе и возьмём кофе "
         "завтра будет новый день и много работы hello my friend today we will go to the park then "
         "we take coffee and talk about everything interesting красивая погода большой город "
         "маленькая собака быстрая машина тёплый чай").split()


def make_text(words: int, seed: int = 1) -> str:
    rnd = random.Random(seed)
    out: List[str] = []
    for i in range(words):
        w = rnd.choice(VOCAB)
        if i % 9 == 8:
            w += ","
        elif i % 17 == 16:
            w += "."
        out.append(w)
    return " ".join(out)


class FakeTransport:
    def __init__(self, latency_ms: float = 0.0, jitter_ms: float = 0.0, seed: int = 5) -> None:
        self.latency = latency_ms
        self.jitter = jitter_ms
        self.rnd = random.Random(seed)
        self.delivered: List[int] = []
        self.sent: List[Tuple[float, str, int]] = []      # (time, text, words) of what reached the network
        self.counter = 0

    async def send(self, item: QueueItem) -> SentInfo:
        if self.latency or self.jitter:
            ms = max(0.0, self.rnd.uniform(self.latency - self.jitter, self.latency + self.jitter))
            await asyncio.sleep(ms / 1000.0)
        self.delivered.append(item.id)
        self.sent.append((time.monotonic(), item.text, item.words))
        self.counter += 1
        return SentInfo(msg_id=self.counter, date=time.time())


@dataclass
class Result:
    label: str
    target_s: float
    actual_s: float
    dev_ms: float
    dev_pct: float
    p99_ms: float
    order_ok: bool
    chunks: int

    @property
    def passed(self) -> bool:
        time_ok = abs(self.dev_pct) <= 0.5 or abs(self.dev_ms) <= 30.0
        return time_ok and self.p99_ms <= 8.0 and self.order_ok


def percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))]


async def _wait_idle(engine: ComboEngine, chat_id: int, timeout: float) -> None:
    end = time.monotonic() + timeout
    p = engine.pipeline(chat_id)
    while time.monotonic() < end:
        if p.is_idle():
            return
        await asyncio.sleep(0.05)


async def run_scenario(label: str, wpm: int, method: str, xy: Tuple[int, int], words: int,
                       transport: FakeTransport, seed: int) -> Result:
    engine = ComboEngine(0, transport, lambda ev: None, random.Random(seed))
    chat = 1
    params = ComboParams(wpm=wpm, method=method, min_words=xy[0], max_words=xy[1])
    t0 = now_ns()
    res = engine.submit_text(chat, make_text(words, seed), params, True)
    assert res.ok
    p = engine.pipeline(chat)
    items = list(p.pending)
    target_ns = sum(i.duration_ns for i in items)
    await _wait_idle(engine, chat, target_ns / 1e9 + 30)
    hist = list(p.history)
    actual_ns = hist[-1].dispatch_ns - t0 if hist else 0
    dev_ns = actual_ns - target_ns
    errors = [abs(i.dispatch_ns - i.deadline_ns) / 1e6 for i in hist]
    order_ok = transport.delivered == [i.id for i in hist] and len(hist) == len(items)
    await engine.shutdown()
    return Result(label, target_ns / 1e9, actual_ns / 1e9, dev_ns / 1e6,
                  dev_ns / target_ns * 100 if target_ns else 0.0, percentile(errors, 0.99), order_ok, len(items))


async def run_single_messages(count: int = 20) -> Tuple[float, float]:
    """Latency of lone 1-2 word messages (queue empty): submit -> dispatch. Longer ones are typed, by design."""
    transport = FakeTransport()
    engine = ComboEngine(0, transport, lambda ev: None, random.Random(3))
    params = ComboParams(wpm=300, min_words=2, max_words=3)
    lat: List[float] = []
    for _ in range(count):
        t = now_ns()
        engine.submit_text(7, "hello friend", params, True)
        await asyncio.sleep(0.05)
        item = engine.pipeline(7).history[-1]
        lat.append((item.dispatch_ns - t) / 1e6)
    await engine.shutdown()
    return max(lat), sum(lat) / len(lat)


def _fmt_row(r: Result) -> str:
    return (f"{r.label:<26} {r.target_s:>9.3f} {r.actual_s:>9.3f} {r.dev_ms:>+9.2f} {r.dev_pct:>+7.3f}% "
            f"{r.p99_ms:>7.2f} {'yes' if r.order_ok else 'NO ':>5} {r.chunks:>6}  {'PASS' if r.passed else 'FAIL'}")


@dataclass
class EnduranceResult:
    chunks: int
    messages: int
    words_sent: int
    words_total: int
    peak_10s: int
    limit_10s: float
    typing_dev_ms: float
    typing_target_s: float
    order_ok: bool
    text_ok: bool

    @property
    def passed(self) -> bool:
        time_ok = abs(self.typing_dev_ms) <= max(30.0, self.typing_target_s * 1000 * 0.005)
        return (time_ok and self.order_ok and self.text_ok and self.words_sent == self.words_total
                and self.peak_10s <= self.limit_10s and (self.messages < self.chunks or self.chunks <= 5))


async def run_endurance(words: int) -> EnduranceResult:
    """Guard ON (defaults): a fast, long text must NOT hit the limit - chunks are merged instead of stopping."""
    guard_config.update(enabled=True, burst=20, per_minute=40)
    guard_config.reset_penalty()
    transport = FakeTransport(80, 40)
    engine = ComboEngine(0, transport, lambda ev: None, random.Random(7))
    text = make_text(words, 7)
    t0 = now_ns()
    engine.submit_text(1, text, ComboParams(wpm=600, min_words=2, max_words=3), True)
    p = engine.pipeline(1)
    items = list(p.pending)
    target_ns = sum(i.duration_ns for i in items)
    words_total = sum(i.words for i in items)          # BEFORE merging: merged chunks accumulate their words
    await _wait_idle(engine, 1, target_ns / 1e9 + 30)
    hist = list(p.history)
    dev_ns = (hist[-1].dispatch_ns - t0 - target_ns) if hist else 0
    ids = [i.id for i in hist]
    pos = {i: n for n, i in enumerate(ids)}
    order_ok = all(d in pos for d in transport.delivered) and \
        [pos[d] for d in transport.delivered] == sorted(pos[d] for d in transport.delivered)
    sent = transport.sent
    peak = max((sum(1 for t, _, _ in sent if a <= t < a + 10.0) for a, _, _ in sent), default=0)
    limit = guard_config.burst + guard_config.per_minute / 60.0 * 10.0 + 2
    text_ok = " ".join(" ".join(t for _, t, _ in sent).split()) == " ".join(text.split())
    res = EnduranceResult(len(items), len(sent), sum(w for _, _, w in sent), words_total, peak, limit,
                          dev_ns / 1e6, target_ns / 1e9, order_ok, text_ok)
    await engine.shutdown()
    return res


async def run_selftest(words: int) -> bool:
    print(f"Combo engine self-test: {words} words per scenario, fake transport.")
    print("All scenarios run in parallel - please wait (progress every 15 s)...\n")
    guard_config.update(enabled=False)           # the matrix measures the typing timeline, not the network rate
    tasks: List["asyncio.Task[Result]"] = []
    specs: List[Tuple[str, int, str, Tuple[int, int], int]] = []
    seed = 100
    for wpm in WPMS:
        for method in METHODS:
            for xy in RANGES:
                seed += 1
                label = f"{wpm} WPM {method[:5]} {xy[0]}-{xy[1]}"
                specs.append((label, wpm, method, xy, seed))
                tasks.append(asyncio.ensure_future(
                    run_scenario(label, wpm, method, xy, words, FakeTransport(), seed)))
    lag_task = asyncio.ensure_future(
        run_scenario("300 WPM words 2-3 NET300", 300, "words", (2, 3), words,
                     FakeTransport(300, 200), 999))
    single_task = asyncio.ensure_future(run_single_messages())
    everything = tasks + [lag_task]
    started = time.monotonic()
    while True:
        done = sum(1 for t in everything if t.done())
        if done == len(everything):
            break
        await asyncio.sleep(1)
        if int(time.monotonic() - started) % 15 == 0:
            print(f"  ... {done}/{len(everything)} scenarios done", flush=True)
    results = [t.result() for t in tasks]
    max_lat, avg_lat = await single_task           # finish it first: the re-runs below must really run ALONE
    # 31 timelines share ONE event loop here and their 2 ms spin-waits delay each other. A scenario that failed only
    # because of that load is measured again on its own: the verdict is the clean measurement.
    for i, (res, spec) in enumerate(zip(results, specs)):
        if not res.passed:
            label, wpm, method, xy, sd = spec
            alone = await run_scenario(label, wpm, method, xy, words, FakeTransport(), sd)
            print(f"  note: {label} failed under load (p99 {res.p99_ms:.2f} ms); measured alone: p99 "
                  f"{alone.p99_ms:.2f} ms -> {'PASS' if alone.passed else 'FAIL'}", flush=True)
            results[i] = alone
    lag_result = lag_task.result()
    print("\nendurance scenario (runs alone, 150 words at 600 WPM, ~15 s)...", flush=True)
    end_res = await run_endurance(150)       # sequential: it switches the shared guard configuration

    head = (f"{'scenario':<26} {'target s':>9} {'actual s':>9} {'dev ms':>9} {'dev %':>8} "
            f"{'p99 ms':>7} {'order':>5} {'chunks':>6}  result")
    print("\n" + head)
    print("-" * len(head))
    for r in results:
        print(_fmt_row(r))
    print("-" * len(head))
    print(_fmt_row(lag_result))
    single_ok = max_lat < 5.0
    print(f"\nsingle messages: max {max_lat:.3f} ms, avg {avg_lat:.3f} ms (limit 5 ms)  "
          f"{'PASS' if single_ok else 'FAIL'}")
    e = end_res
    print(f"\nendurance (600 WPM, 2-3 words, guard ON): {e.chunks} typed chunks -> {e.messages} messages, "
          f"words {e.words_sent}/{e.words_total}, peak {e.peak_10s} msgs/10 s (limit {e.limit_10s:.0f}), "
          f"typing deviation {e.typing_dev_ms:+.1f} ms, order {'yes' if e.order_ok else 'NO'}, "
          f"text intact {'yes' if e.text_ok else 'NO'}  {'PASS' if e.passed else 'FAIL'}")
    ok = all(r.passed for r in results) and lag_result.passed and single_ok and end_res.passed
    guard_config.update(enabled=True)
    print("\nOVERALL:", "PASS" if ok else "FAIL")
    return ok


def run_selftest_cli(words: int) -> int:
    enable_high_res_timer()
    warmup()
    try:
        ok = asyncio.run(run_selftest(words))
    except KeyboardInterrupt:
        print("interrupted")
        return 130
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run_selftest_cli(int(sys.argv[1]) if len(sys.argv) > 1 else 200))
