# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
# Copyright (c) 2026 Volodymyr Podkorytov (IBITI Labs). See LICENSE.
"""The Watchtower as it really runs - two separate processes - against a real vault on a local chain (anvil).

Needs Foundry and `forge build`; skipped without them unless EPK_REQUIRE_ANVIL is set (CI sets it).
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import epk_watchtower as wt  # noqa: E402

OUT = os.path.join(HERE, "..", "out")
READY = shutil.which("anvil") and os.path.exists(os.path.join(OUT, "EPKVault.sol", "EPKVault.json"))
# anvil's public test keys no. 1 and 2, printed by anvil itself
KEYS = [0x59C6995E998F97A5A0044966F0945389DC9E86DAE88C7A8412F4603B6B78690D,
        0x5DE4111AFA1A4B94908F83103EB1F1706367C2E68CA870FC3FB9A804CDAB365A]


def code(path):
    with open(os.path.join(OUT, path), encoding="utf-8") as f:
        return json.load(f)["bytecode"]["object"]


@unittest.skipUnless(READY or os.environ.get("EPK_REQUIRE_ANVIL"), "needs anvil and forge build")
class TwoWatchtowersOnALocalChain(unittest.TestCase):
    def setUp(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url, self.tmp, self.procs = f"http://127.0.0.1:{port}", tempfile.mkdtemp(), []
        self.start(["anvil", "--port", str(port), "--chain-id", "97", "--block-time", "1", "--silent"])
        self.wait_for(lambda: self.rpc("eth_chainId") == "0x61", 20, "anvil")
        self.admin = self.rpc("eth_accounts")[0]
        self.guardians = [wt.address_of(k) for k in KEYS]
        impl = self.send(None, code("EPKVault.sol/EPKVault.json"))["contractAddress"]
        registry = self.send(None, code("EPKRegistry.sol/EPKRegistry.json") + wt.word(self.admin) + wt.word(impl) + wt.word(0))["contractAddress"]
        factory = self.send(None, code("EPKVaultFactory.sol/EPKVaultFactory.json") + wt.word(impl) + wt.word(registry))["contractAddress"]
        rc = self.send(factory, wt.selector("createVault(address[],uint256,address,bytes32)") + wt.word(128) + wt.word(300)
                       + wt.word("0x" + "ee" * 20) + wt.word(1) + wt.word(2) + "".join(wt.word(g) for g in self.guardians))
        created = wt.topic0("VaultCreated(address,address,uint256,address)")
        self.vault = next("0x" + lg["topics"][1][-40:] for lg in rc["logs"] if lg["topics"][0] == created)
        self.send(self.vault, wt.selector("finalizeSetup()"))

    def tearDown(self):
        for p in reversed(self.procs):
            p.kill()
            p.wait(10)

    def start(self, args, **kw):
        p = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, **kw)
        self.procs.append(p)
        return p

    def rpc(self, method, *params):
        return wt.rpc(self.url, method, *params)

    def wait_for(self, what, seconds, name):
        end = time.time() + seconds
        while time.time() < end:
            try:
                if what():
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(0.1)
        self.fail(f"timeout: {name}")

    def send(self, to, data):
        call = {"from": self.admin, "data": data, "gas": hex(20_000_000)}
        if to:
            call["to"] = to
        tx = self.rpc("eth_sendTransaction", call)
        self.wait_for(lambda: self.rpc("eth_getTransactionReceipt", tx), 15, "transaction")
        rc = self.rpc("eth_getTransactionReceipt", tx)
        self.assertEqual(rc["status"], "0x1")
        return rc

    def view(self, sig):
        return int(self.rpc("eth_call", {"to": self.vault, "data": wt.selector(sig)}, "latest"), 16)

    def tower(self, n):
        """One Watchtower process, as an owner would start it: three nodes, and the first one in the list is dead."""
        folder = os.path.join(self.tmp, str(n))
        os.makedirs(folder, exist_ok=True)
        cfg = os.path.join(folder, "config.json")
        with open(cfg, "w") as f:
            json.dump({"rpcs": ["http://127.0.0.1:9", self.url, self.url + "/?second"], "chainId": 97, "vault": self.vault, "guardianKeyEnv": "GUARDIAN",
                       "envFile": os.path.join(folder, "none"), "stateFile": os.path.join(folder, "state.json"), "pollSeconds": 0.2,
                       "alerts": {"logFile": os.path.join(folder, "alerts.log")}}, f)
        env = dict(os.environ, GUARDIAN=f"{KEYS[n]:#066x}")
        return self.start([sys.executable, os.path.join(HERE, "epk_watchtower.py"), "--config", cfg], env=env), cfg

    def log(self, n):
        try:
            with open(os.path.join(self.tmp, str(n), "alerts.log"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def schedule(self, address, salt):
        data = wt.selector("addDestination(address)") + wt.word(address)
        args = wt.word(64) + wt.word(salt) + wt.word(36) + data[2:].ljust(128, "0")
        self.send(self.vault, wt.selector("schedule(bytes,bytes32)") + args)
        return wt.operation_id(data, "0x" + wt.word(salt))

    def pending(self, op_id):
        """Can it still be executed? A panic does not delete a change, it kills it (the vault's epoch moves on)."""
        first, second = (int(self.rpc("eth_getStorageAt", self.vault, hex(wt.operation_slot(op_id) + k), "latest"), 16) for k in (0, 1))
        return second != 0 and first >> 64 & (2 ** 64 - 1) == self.view("epoch()")

    def test_stolen_admin_key(self):
        (first, _), (second, cfg) = self.tower(0), self.tower(1)
        self.wait_for(lambda: all("confirmed by the vault" in self.log(n) for n in (0, 1)), 30, "both watch")

        op = self.schedule("0x" + "ba" * 20, 1)
        self.wait_for(lambda: not self.pending(op), 30, "the change is cancelled")
        self.wait_for(lambda: all("STOPPED" in self.log(n) or "already gone" in self.log(n) for n in (0, 1)), 30, "both report")
        self.assertEqual(sum("STOPPED" in self.log(n) for n in (0, 1)), 1, "exactly one of them cancelled it")
        self.assertEqual(self.view("paused()"), 0, "the slower one must not press panic")

        # one server dies; the other one is enough, and its health check tells the truth
        first.kill()
        first.wait(10)
        op = self.schedule("0x" + "bb" * 20, 2)
        self.wait_for(lambda: not self.pending(op), 30, "the second change is cancelled")
        health = [sys.executable, os.path.join(HERE, "epk_watchtower.py"), "--config", cfg, "--health"]
        self.assertEqual(subprocess.run(health, capture_output=True).returncode, 0)

        # both are down when the thief comes; the change is stopped as soon as one is back
        second.kill()
        second.wait(10)
        op = self.schedule("0x" + "bc" * 20, 3)
        time.sleep(1)
        self.assertTrue(self.pending(op))
        self.tower(1)
        # it is also the third unexpected change of this hour, so the Watchtower stops the whole vault
        self.wait_for(lambda: not self.pending(op) and self.view("paused()") == 1, 30, "stopped after the restart")

        # a flood does not help the thief: one panic kills all of it
        ops = [self.schedule("0x" + "bd" * 20, n) for n in range(10, 18)]
        self.wait_for(lambda: not any(self.pending(op) for op in ops), 40, "the flood is stopped")


if __name__ == "__main__":
    unittest.main()
