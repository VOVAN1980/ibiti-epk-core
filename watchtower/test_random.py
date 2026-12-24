# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
# Copyright (c) 2026 Volodymyr Podkorytov (IBITI Labs). See LICENSE.
"""Hours of chance, in virtual time: two ordinary nodes that fail now and then, one that lies in a new way every few minutes, a thief
with the admin or the recovery key, and the program killed at any moment. No attack is written down here; this is for those nobody has thought of.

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
LIES = ["honest", "hide", "invent", "gone", "alive", "failed", "nonce", "high", "low", "bit", "error", "chaos", "far", "steps", "mine", "not mine",
        "before", "limit", "fixed", "fixed", "fixed"]
WORDS = ["nonce too low", "underpriced", "replacement transaction underpriced", "insufficient funds", "insufficient funds, too many", "already known", "x"]
FIXED = {"eth_gasPrice": [None, "0x0", "0x1", hex(10 ** 14)], "eth_getTransactionCount": [None, "0x0", hex(10 ** 6)],  # "fixed": one answer, kept up
         "eth_sendRawTransaction": [None, "taken", *WORDS], "eth_getTransactionReceipt": [None, False, "0x0", "0x1"],
         "eth_estimateGas": [None, "0x1", "x"], "eth_getStorageAt": [None, None, "0x" + "0" * 64], "eth_getLogs": [None, []]}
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
    def __init__(self, case, seed, minutes, thief, kill, together, starve=None, owner=False):
        self.case, self.minutes, self.thief, self.together, self.rnd = case, minutes, thief, together, random.Random(seed)
        self.clock, self.lock = Clock(self.rnd), threading.RLock()
        self.clock.moved, self.kill = self.sync, kill
        self.chain = chain = T.FakeChain()
        chain.block, chain.mining, self.first = 50_000, False, 50_000
        self.good, self.bad = chain.urls[:2], chain.urls[2]
        self.state, self.until = dict.fromkeys(self.good), dict.fromkeys(self.good, 0)
        self.lie, self.lie_until, self.inventions = "honest", 0, []
        chain.broken = {**{u: self.ordinary(u) for u in self.good}, self.bad: self.liar}
        self.born, self.wrong, self.odd, self.kills, self.own_said = {}, [], [], 0, -1000
        self.starve, self.soon, self.down = starve, [], 0  # soon: [when, data, salt, a panic does not end it]
        chain.min_price, chain.nonces["next"] = 5 * 10 ** 7, 7
        self.fixed = {}
        self.plans = [["0x" + wt.word(9_000 + k), 60 + 600 * k, None] for k in range(4)] if owner else []  # [salt, when, when it is ready]

    def sync(self):
        with self.lock:
            self.chain.now = 1_800_000_000 + int(self.clock.t)
            self.chain.block = max(self.chain.block, self.first + int(self.clock.t / 0.5))
            if self.chain.mempool and self.rnd.random() < 0.4:
                self.chain.mine_waiting()
            for s in [s for s in self.soon if s[0] <= self.clock.t]:
                self.soon.remove(s)
                self.born[self.chain.schedule(s[1], salt=s[2], exempt=s[3])] = self.clock.t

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
        latest = m == "eth_getBlockByNumber" and p[0] == "latest"
        if lie == "limit":
            raise OSError("node error: " + rnd.choice(["rate limit exceeded", "daily limit", "query returned more than 10000 results, limit"]))
        if lie == "fixed" and self.fixed.get(m) is not None:
            says = self.fixed[m]
            if m == "eth_getTransactionReceipt" and says:
                return {"status": says, "blockNumber": hex(chain.block + 1), "logs": []}
            if says == "taken":
                return "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex()
            if says in WORDS:
                raise OSError(f"node error: {says}")
            return says
        if lie in ("far", "steps") and latest:  # far below, at once or a little more every time
            self.down += 4_900
            return {"number": hex(max(0, 5 if lie == "far" else chain.block - self.down)), "timestamp": hex(chain.now)}
        if m == "eth_getStorageAt" and lie in ("mine", "not mine"):  # whom the vault does not let cancel it
            for op, o in chain.ops.items():
                if int(p[1], 16) == wt.operation_slot(op) + 1 and chain.exists(op, chain.block):
                    return "0x" + wt.word(o["version"] << 160 | (int(T.GUARDIAN, 16) if lie == "mine" else 0))
        if lie == "before" and latest:
            return {"number": hex(chain.block + 100), "timestamp": hex(chain.now)}
        if m == "eth_getLogs" and lie == "before":  # what will be scheduled soon, with somebody else's name on it
            for _, data, salt, _ in self.soon:
                if len(self.inventions) < 3000:
                    lg = T.scheduled_log(data, salt, by=rnd.choice([T.ADMIN, T.RECOVERY]))
                    self.inventions.append(dict(lg, blockNumber=hex(chain.block + 90), logIndex="0x0", transactionHash="0x" + wt.word(rnd.getrandbits(250))))
            return chain.asked(self.inventions[-50:] + chain.events, p)
        if m == "eth_gasPrice" and lie in ("mine", "not mine", "far", "gone"):
            return "0x1"
        if m == "eth_sendRawTransaction" and lie in ("mine", "not mine", "far", "gone"):
            raise OSError("node error: " + rnd.choice(["insufficient funds", "insufficient funds, too many", "nonce too low", "underpriced"]))
        if lie == "error":
            raise rnd.choice([OSError("node error: limit exceeded"), wt.NodeRefused("execution reverted"), ValueError("x"),
                              OSError("node error: nonce too low"), OSError("node error: already known")])
        if latest:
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
        t = self.case.tower(self.chain, start=False, confirmSeconds=20, receiptPollSeconds=0.5, lagSeconds=2, expected=[
            {"id": wt.operation_id(T.STOLEN_DATA, salt), "label": "the owner's"} for salt, _, _ in self.plans])

        def node(url, m, *p, **_):
            with self.lock:
                return self.chain(url, m, *p)
        node.many = lambda url, calls: [node(url, m, *p) for m, p in calls]
        t.nodes.raw, t.nodes.clock, t.alert = node, self.clock.time, self.heard
        return t

    def heard(self, level, text, force=False):
        if getattr(text, "key", "") == "own_removal":
            self.own_said = self.clock.t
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
        if self.starve:  # one of the honest nodes is hardly ever there
            self.state.update({self.good[0]: None, self.good[1]: self.starve if int(now // 600) % 4 != 3 else None})
        if now >= self.lie_until:
            self.lie, self.lie_until = rnd.choice(LIES), now + rnd.choice([10, 60, 300, 900])
            self.fixed = {m: rnd.choice(x) for m, x in FIXED.items()}

    def steal(self):
        removals = [self.case.removal(T.ADMIN), self.case.removal(T.GUARDIAN)]  # of a guardian: a panic does not end it
        data = NEW_ADMIN if self.thief == "recovery" else self.rnd.choice([T.STOLEN_DATA, *removals, NEW_ADMIN, T.STOLEN_DATA + "00" * 2_000])
        exempt = data in removals or self.thief == "recovery"
        self.soon.append([self.clock.t + self.rnd.choice([0, 5, 20]), data, "0x" + wt.word(self.rnd.getrandbits(240)), exempt])

    def own(self):
        """The owner's approved changes: scheduled, carried out ten minutes later, and scheduled again by the thief a moment after that."""
        for plan in self.plans:
            salt, when, ready = plan
            op = wt.operation_id(T.STOLEN_DATA, salt)
            with self.lock:
                if ready is None and self.clock.t >= when:
                    self.chain.schedule(T.STOLEN_DATA, salt=salt)
                    self.born[op], plan[2] = 10 ** 9, self.clock.t + 600
                elif ready and self.clock.t >= ready:
                    plan[2] = 10 ** 9
                    if self.chain.live(op):
                        self.chain.block += 1
                        self.chain.end(op, "OperationExecuted")
                        if self.thief is True:
                            self.soon.append([self.clock.t + self.rnd.choice([0, 0, 1, 6]), T.STOLEN_DATA, salt, False])

    def run(self):
        t = self.start()
        while self.clock.t < 60 * self.minutes:
            self.change_the_weather()
            self.own()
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
            again = [wt.operation_id(T.STOLEN_DATA, salt) for salt, _, _ in self.plans] if self.starve else []  # known: seen when the other node is back
            late = [op for op in self.chain.waiting() if self.clock.t - self.born[op] > (2_400 if op in again else 600) and (  # its own removal it can only talk about
                self.chain.ops[op]["shielded"] != int(T.GUARDIAN, 16) or self.clock.t - self.own_said > 900)]
            self.wrong += [("still waiting after ten minutes", int(self.clock.t), op) for op in late if op not in [w[2] for w in self.wrong]]
            self.clock.sleep(3)


class Chance(unittest.TestCase):
    def world(self, seed, minutes, thief=True, kill=0.0, together=False, starve=None, owner=False):
        case = T.RoundTheClock("test_cancels_once_and_forgets_only_when_the_vault_does")
        case.setUp()
        w = World(case, seed, minutes, thief, kill, together, starve, owner)
        try:
            wt.time = w.clock
            with contextlib.redirect_stdout(io.StringIO()):
                w.run()
        finally:
            wt.time = real
            case.doCleanups()
        told = f"seed {seed}: {len(w.born)} changes, {T.cancels(w.chain)} cancels, {T.panics(w.chain)} panics, killed {w.kills} times"
        self.assertEqual((w.wrong, w.odd), ([], []), told)
        if thief is not True:
            self.assertEqual(T.panics(w.chain), 0, told)
        if not thief:
            self.assertEqual(T.cancels(w.chain), 0, told)
        return told

    def test_a_thief_and_a_liar(self):
        self.world(154, 60)

    def test_both_honest_nodes_fail_together_now_and_then(self):
        self.world(102, 40, together=True, starve="limit")  # this hour, and the next two marked ones, were lost before R7-63 to R7-70

    def test_killed_at_any_moment(self):
        self.world(106, 40, kill=0.08, starve="down", owner=True)  # lost before

    def test_a_liar_but_no_thief(self):
        self.world(33, 40, thief=False, together=True)

    def test_one_honest_node_is_hardly_ever_there(self):
        self.world(7, 40, starve="limit")

    def test_approved_changes_and_a_thief_who_repeats_them(self):
        self.world(100, 40, starve="limit", owner=True)  # lost before

    def test_a_stolen_recovery_key(self):
        self.world(3, 40, thief="recovery", owner=True)


if __name__ == "__main__":
    first, last = int(sys.argv[1]), int(sys.argv[2])
    for n in range(first, last):
        print(Chance().world(n, 60, thief=[True, "recovery", True, False][n % 4], kill=0.08 * (n % 5 == 1), together=n % 3 == 0, starve=[
            None, "limit", "down"][n // 4 % 3], owner=n % 7 < 3), flush=True)
