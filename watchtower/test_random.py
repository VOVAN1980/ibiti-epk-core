# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
# Copyright (c) 2026 Volodymyr Podkorytov (IBITI Labs). See LICENSE.
"""Hours of chance, in virtual time: two ordinary nodes that fail now and then, one that lies in a new way every few minutes, a thief
with the admin key, and the program killed at any moment. No attack is written down here; this is for those nobody has thought of.

    python watchtower/test_random.py 100 160      # these seeds instead of the few that run every time
"""
import contextlib
import io
import os
import random
import sys
import threading
import time as real
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_watchtower as T  # noqa: E402

wt = T.wt
LIES = ["honest", "hide", "invent", "gone", "alive", "failed", "nonce", "high", "low", "bit", "error", "chaos"]
NEW_ADMIN = "0x" + wt.selector("setAdmin(address)")[2:] + wt.word(T.ATTACKER)


class Killed(BaseException):
    """The process ends here, wherever it is."""


class Clock:
    """Stands in for the module `time`: it moves only when the main thread sleeps."""

    def __init__(self, rnd):
        self.t, self.rnd, self.kill, self.moved = 0.0, rnd, 0, lambda: None

    def time(self):
        return 1_800_000_000 + self.t

    def monotonic(self):
        return 1000 + self.t

    def sleep(self, seconds):
        if threading.current_thread() is threading.main_thread():
            self.t += seconds
            self.moved()
            if self.kill and self.rnd.random() < self.kill:
                raise Killed
        real.sleep(0.0005)

    def __getattr__(self, name):
        return getattr(real, name)


class World:
    def __init__(self, case, seed, minutes, thief, kill, together):
        self.case, self.minutes, self.thief, self.together, self.rnd = case, minutes, thief, together, random.Random(seed)
        self.clock, self.lock = Clock(self.rnd), threading.RLock()
        self.clock.moved, self.kill = self.sync, kill
        self.chain = chain = T.FakeChain()
        chain.block, chain.mining, self.first = 50_000, False, 50_000
        self.good, self.bad = chain.urls[:2], chain.urls[2]
        self.state, self.until = dict.fromkeys(self.good), dict.fromkeys(self.good, 0)
        self.lie, self.lie_until, self.inventions = "honest", 0, []
        chain.broken = {**{u: self.ordinary(u) for u in self.good}, self.bad: self.liar}
        self.born, self.wrong, self.odd, self.kills = {}, [], [], 0

    def sync(self):
        with self.lock:
            self.chain.now = 1_800_000_000 + int(self.clock.t)
            self.chain.block = max(self.chain.block, self.first + int(self.clock.t / 0.5))
            if self.chain.mempool and self.rnd.random() < 0.4:
                self.chain.mine_waiting()

    # ---- the nodes
    def ordinary(self, url):
        def answer(m, _p):
            trouble = self.state[url]
            if trouble == "limit":
                raise OSError("node error: rate limit exceeded")
            if trouble == "down":
                raise OSError("connection refused")
            if (trouble == "no events" and m == "eth_getLogs") or (trouble == "flaky" and self.rnd.random() < 0.3):
                raise OSError("node error: internal error")
        return answer

    def invention(self):
        rnd, chain = self.rnd, self.chain
        what = rnd.choice(["change", "change", "execution", "admin"])
        if what == "change":
            data = rnd.choice([T.STOLEN_DATA, self.case.removal(T.GUARDIAN), self.case.removal(T.ADMIN), NEW_ADMIN])
            lg = T.scheduled_log(data, "0x" + wt.word(rnd.getrandbits(200)), by=rnd.choice([T.ADMIN, T.RECOVERY]))
        elif what == "execution":
            lg = T.executed_log(rnd.choice(list(chain.ops) or [T.STOLEN_ID]))
        else:
            lg = {"address": T.VAULT, "topics": [wt.EV["AdminChanged"], "0x" + wt.word(T.ADMIN), "0x" + wt.word(T.ATTACKER)], "data": "0x"}
        return dict(lg, blockNumber=hex(chain.block - rnd.randrange(3)), logIndex="0x0", transactionHash="0x" + wt.word(rnd.getrandbits(250)))

    def liar(self, m, p):
        lie, rnd, chain = self.lie, self.rnd, self.chain
        if lie == "honest":
            return None
        if lie == "error":
            raise rnd.choice([OSError("node error: limit exceeded"), wt.NodeRefused("execution reverted"), ValueError("x"),
                              OSError("node error: nonce too low"), OSError("node error: already known")])
        if m == "eth_getBlockByNumber" and p[0] == "latest":
            return {"number": hex(chain.block + {"high": 4000, "low": -500, "bit": 3}.get(lie, 0)),
                    "timestamp": hex(chain.now + (10 ** 9 if lie == "high" else 0))}
        if m == "eth_getLogs" and lie == "hide":
            return []
        if m == "eth_getLogs" and lie in ("invent", "bit", "chaos"):
            r = rnd.random()
            if len(self.inventions) < 3000 and r < 0.5:
                self.inventions.append(self.invention())
            return chain.asked(self.inventions[-50:] + (chain.events if r < 0.7 else []), p)
        if m == "eth_getStorageAt" and lie in ("gone", "chaos", "bit"):
            return "0x" + "0" * 64
        if m == "eth_getStorageAt" and lie == "alive":
            return "0x" + wt.word(chain.now + 3600 if rnd.random() < 0.5 else chain.version << 160 | int(T.GUARDIAN, 16))
        if m == "eth_getTransactionReceipt" and lie in ("failed", "chaos", "alive"):
            return {"status": rnd.choice(["0x0", "0x1"]), "blockNumber": hex(chain.block + rnd.choice([0, 0, 500])), "logs": []}
        if m == "eth_getTransactionReceipt" and lie in ("gone", "hide"):
            return False
        if m == "eth_getTransactionCount" and lie in ("nonce", "chaos"):
            return hex(rnd.choice([0, 7, 10 ** 6, chain.nonces.get("next", 0) + 1]))
        if m == "eth_gasPrice" and lie in ("nonce", "chaos"):
            return hex(rnd.choice([0, 10 ** 14]))
        if m == "eth_estimateGas" and lie in ("alive", "chaos", "failed"):
            return hex(rnd.choice([1, 10 ** 9]))
        if m == "eth_sendRawTransaction" and lie in ("nonce", "chaos", "failed"):
            raise OSError("node error: " + rnd.choice(["nonce too low", "underpriced", "insufficient funds", "already known"]))

    # ---- the program
    def start(self):
        t = self.case.tower(self.chain, start=False, confirmSeconds=20, receiptPollSeconds=0.5, lagSeconds=2)

        def node(url, m, *p, **_):
            with self.lock:
                return self.chain(url, m, *p)
        node.many = lambda url, calls: [node(url, m, *p) for m, p in calls]
        t.nodes.raw, t.nodes.clock, t.alert = node, self.clock.time, self.heard
        return t

    def heard(self, level, text, force=False):
        if getattr(text, "key", "") == "stopped" and text.params["id"] in self.chain.waiting():
            self.wrong.append(("said to be stopped and is not", int(self.clock.t), text.params["id"]))

    def change_the_weather(self):
        rnd, now = self.rnd, self.clock.t
        for u in self.good:
            if now >= self.until[u]:
                self.state[u] = rnd.choice(["limit", "down", "no events", "flaky"]) if rnd.random() < 0.35 and not self.state[u] else None
                self.until[u] = now + rnd.choice([5, 30, 120, 300]) * (1 if self.state[u] else 3)
            self.chain.behind[u] = rnd.choice([0, 0, 0, 1, 2, 5])
        if self.together and rnd.random() < 0.01:
            for u in self.good:
                self.state[u], self.until[u] = rnd.choice(["limit", "down"]), now + rnd.choice([4, 10, 30, 60])
        if now >= self.lie_until:
            self.lie, self.lie_until = rnd.choice(LIES), now + rnd.choice([10, 60, 300])

    def steal(self):
        removal = self.case.removal(T.ADMIN)  # of another guardian: a panic does not end it
        data = self.rnd.choice([T.STOLEN_DATA, removal, NEW_ADMIN, T.STOLEN_DATA + "00" * 2_000])
        with self.lock:
            self.born[self.chain.schedule(data, exempt=data == removal)] = self.clock.t

    def run(self):
        t = self.start()
        while self.clock.t < 60 * self.minutes:
            self.change_the_weather()
            if self.thief and self.rnd.random() < 0.012 and self.clock.t < 60 * self.minutes - 900:
                self.steal()
            self.clock.kill = self.kill
            try:
                t.poll()
            except Killed:
                self.kills += 1
                wt.SENDERS.clear()
                t = self.start()
            except wt.NodeRefused:  # no node could be read, and the last one said "reverted"
                pass
            except (KeyError, TypeError, AttributeError, IndexError, RuntimeError) as e:
                self.odd.append((int(self.clock.t), repr(e)[:100]))
            except Exception:  # noqa: BLE001 - no node could be read: that is allowed
                pass
            self.clock.kill = 0
            late = [op for op in self.chain.waiting() if self.clock.t - self.born[op] > 600]
            self.wrong += [("still waiting after ten minutes", int(self.clock.t), op) for op in late if op not in [w[2] for w in self.wrong]]
            self.clock.sleep(3)


class Chance(unittest.TestCase):
    def world(self, seed, minutes, thief=True, kill=0.0, together=False):
        case = T.RoundTheClock("test_cancels_once_and_forgets_only_when_the_vault_does")
        case.setUp()
        w = World(case, seed, minutes, thief, kill, together)
        try:
            wt.time = w.clock
            with contextlib.redirect_stdout(io.StringIO()):
                w.run()
        finally:
            wt.time = real
            case.doCleanups()
        told = f"seed {seed}: {len(w.born)} changes, {T.cancels(w.chain)} cancels, {T.panics(w.chain)} panics, killed {w.kills} times"
        self.assertEqual((w.wrong, w.odd), ([], []), told)
        if not thief:
            self.assertEqual((T.panics(w.chain), T.cancels(w.chain)), (0, 0), told)
        return told

    def test_a_thief_and_a_liar(self):
        self.world(154, 60)  # this hour of chance found R7-51

    def test_both_honest_nodes_fail_together_now_and_then(self):
        self.world(12, 40, together=True)

    def test_killed_at_any_moment(self):
        self.world(43, 40, kill=0.08, together=True)

    def test_a_liar_but_no_thief(self):
        self.world(33, 40, thief=False, together=True)


if __name__ == "__main__":
    first, last = int(sys.argv[1]), int(sys.argv[2])
    for n in range(first, last):
        print(Chance().world(n, 60, thief=n % 4 != 3, kill=0.08 * (n % 2), together=n % 3 == 0), flush=True)
