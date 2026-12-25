# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
# Copyright (c) 2026 Volodymyr Podkorytov (IBITI Labs). See LICENSE.
"""Unit tests for the Watchtower's hashing, decisions and alerts (no network, no keys).

Run: python -m unittest discover -s watchtower -p "test_*.py" -v
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import epk_watchtower as wt  # noqa: E402

VAULT = "0xb2166241d29c50f4678aebb5061504ee562fa340"
RELEASE = "0x6f3AFE980F6f0510581d85907e9a276D5996961b"
ATTACKER = "0x000000000000000000000000000000000000bad1"
ADMIN = "0xa2bd166173925e5b8e640f091b0f3becbbbe15f8"

# reference values computed independently: by the deployed vault itself (upgrade) and by Foundry's cast
UPGRADE_ID = "0x41e3edcc906bdc22a5d53e69089a7d08925d0740f878ae00cfd8d86fc0a5aca5"
STOLEN_DATA = "0x678f3ef3000000000000000000000000000000000000000000000000000000000000bad1"
STOLEN_SALT = "0x6e7388d82f1d779c21f76f5d8a887c177250fcb381444892453555330d9c14c5"
STOLEN_ID = "0x39dc2dd509b510b2d7c2899dc9d3e94cf3fd323df6aa0588200bb667bbe1d6f6"


def scheduled_log(data, salt, ready_at=1_800_000_000, by=ADMIN):
    """A synthetic OperationScheduled(bytes32 indexed id, bytes data, bytes32 salt, uint64 readyAt, address indexed by)."""
    raw = bytes.fromhex(data[2:])
    body = (wt.word(96) + wt.word(salt) + wt.word(ready_at) + wt.word(len(raw))
            + raw.hex().ljust(((len(raw) + 31) // 32) * 64, "0"))
    return {"address": VAULT, "topics": [wt.EV["OperationScheduled"], wt.operation_id(data, salt), "0x" + wt.word(by)],
            "data": "0x" + body, "blockNumber": "0x1", "logIndex": "0x0"}


def executed_log(op_id):
    return {"address": VAULT, "topics": [wt.EV["OperationExecuted"], op_id], "data": "0x", "blockNumber": "0x2", "logIndex": "0x0"}


def fresh_state():
    return {"lastBlock": None, "unexpected": [], "panicked": False, "seen": {}, "actions": []}


EXPECTED = wt.expected_ids([{"label": "upgrade 2.0.1", "upgradeTo": RELEASE, "salt": "EPK demo: upgrade to 2.0.1"}])
POLICY = {"panicAfterUnexpectedPerHour": 3}


def kinds(actions):
    return [a[0] for a in actions]


class Hashing(unittest.TestCase):
    def test_keccak_vectors(self):
        self.assertEqual(wt.keccak(b"").hex(), "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual(wt.selector("transfer(address,uint256)"), "0xa9059cbb")

    def test_upgrade_operation_id_matches_the_vault(self):
        self.assertEqual(list(EXPECTED), [UPGRADE_ID])

    def test_operation_id_matches_foundry(self):
        self.assertEqual(wt.salt_of("EPK demo: stolen admin key"), STOLEN_SALT)
        self.assertEqual(wt.operation_id(STOLEN_DATA, STOLEN_SALT), STOLEN_ID)

    def test_describe_and_decode(self):
        self.assertIn("allow payments to a new address", wt.describe_call(STOLEN_DATA))
        self.assertIn(ATTACKER, wt.describe_call(STOLEN_DATA))
        op = wt.decode_scheduled(scheduled_log(STOLEN_DATA, STOLEN_SALT, 1_800_000_123))
        self.assertEqual((op["id"], op["data"], op["salt"], op["readyAt"], op["by"]),
                         (STOLEN_ID, STOLEN_DATA, STOLEN_SALT, 1_800_000_123, ADMIN))


class Decisions(unittest.TestCase):
    def test_approved_change_is_left_alone(self):
        st = fresh_state()
        acts = wt.decide(scheduled_log(wt.upgrade_data(RELEASE), wt.salt_of("EPK demo: upgrade to 2.0.1")), EXPECTED, st, 0, POLICY)
        self.assertEqual(kinds(acts), ["alert"])
        self.assertEqual(acts[0][1], "info")
        self.assertEqual(st["seen"][UPGRADE_ID], "expected")

    def test_unexpected_change_is_cancelled(self):
        acts = wt.decide(scheduled_log(STOLEN_DATA, STOLEN_SALT), EXPECTED, fresh_state(), 0, POLICY)
        self.assertEqual(kinds(acts), ["alert", "cancel"])
        self.assertEqual(acts[0][1], "critical")
        self.assertEqual(acts[1][1], STOLEN_ID)

    def test_burst_of_unexpected_changes_triggers_panic_once(self):
        st = fresh_state()
        for i, now in enumerate((0, 600, 1200)):
            acts = wt.decide(scheduled_log(STOLEN_DATA, wt.salt_of(f"attempt {i}")), EXPECTED, st, now, POLICY)
        self.assertEqual(kinds(acts), ["alert", "cancel", "panic"])
        st["panicked"] = True
        acts = wt.decide(scheduled_log(STOLEN_DATA, wt.salt_of("attempt 3")), EXPECTED, st, 1300, POLICY)
        self.assertNotIn("panic", kinds(acts))

    def test_old_unexpected_changes_do_not_count(self):
        st = fresh_state()
        for i, now in enumerate((0, 4000, 8000)):
            acts = wt.decide(scheduled_log(STOLEN_DATA, wt.salt_of(f"slow {i}")), EXPECTED, st, now, POLICY)
        self.assertEqual(kinds(acts), ["alert", "cancel"])

    def test_unapproved_execution_panics(self):
        acts = wt.decide(executed_log(STOLEN_ID), EXPECTED, fresh_state(), 0, POLICY)
        self.assertEqual(kinds(acts), ["alert", "panic"])

    def test_approved_execution_is_fine(self):
        acts = wt.decide(executed_log(UPGRADE_ID), EXPECTED, fresh_state(), 0, POLICY)
        self.assertEqual(kinds(acts), ["alert"])
        self.assertEqual(acts[0][1], "info")

    def test_failed_cancel_escalates(self):
        state = fresh_state()
        self.assertEqual(kinds(wt.after_failed_cancel(STOLEN_ID, state)), ["alert", "panic"])
        state["open"] = {STOLEN_ID: {"tries": 2, "panicked": True}}  # one panic for each such change
        self.assertEqual(kinds(wt.after_failed_cancel(STOLEN_ID, state)), ["alert"])

    def test_guardian_removal_calls_for_another_guardian(self):
        g = "0x00000000000000000000000000000000000000aa"
        for data in ("0x" + wt.selector("replaceGuardian(address,address)")[2:] + wt.word(g) + wt.word(ATTACKER),
                     "0x" + wt.selector("setGuardian(address,bool)")[2:] + wt.word(g) + wt.word(0)):
            acts = wt.decide(scheduled_log(data, STOLEN_SALT), EXPECTED, fresh_state(), 0, POLICY)
            self.assertEqual(kinds(acts), ["alert", "alert", "cancel"])
            self.assertIn("GUARDIAN REMOVAL of " + g, acts[1][2])
        adding = "0x" + wt.selector("setGuardian(address,bool)")[2:] + wt.word(g) + wt.word(1)
        self.assertIsNone(wt.removed_guardian(adding))

    def test_recovery_replacement_raises_the_alarm(self):
        data = "0x" + wt.selector("setRecovery(address)")[2:] + wt.word(ATTACKER)
        acts = wt.decide(scheduled_log(data, STOLEN_SALT), EXPECTED, fresh_state(), 0, POLICY)
        self.assertEqual(kinds(acts), ["alert", "alert", "cancel"])
        self.assertIn("RECOVERY KEY REPLACEMENT", acts[1][2])

    def test_cold_wallet_change_raises_the_alarm(self):
        data = "0x" + wt.selector("setColdWallet(address)")[2:] + wt.word(ATTACKER)
        acts = wt.decide(scheduled_log(data, STOLEN_SALT), EXPECTED, fresh_state(), 0, POLICY)
        self.assertEqual(kinds(acts), ["alert", "alert", "cancel"])
        self.assertIn("COLD WALLET CHANGE", acts[1][2])

    def test_unpause_rearms_panic(self):
        st = fresh_state()
        st["panicked"] = True
        unpaused = {"address": VAULT, "topics": [wt.EV["Unpaused"]], "data": "0x"}
        wt.decide(unpaused, EXPECTED, st, 0, POLICY)
        self.assertFalse(st["panicked"])

    def test_other_events_only_alert(self):
        paused = {"address": VAULT, "topics": [wt.EV["Paused"], "0x" + wt.word(ADMIN)], "data": "0x"}
        self.assertEqual(kinds(wt.decide(paused, EXPECTED, fresh_state(), 0, POLICY)), ["alert"])


TOKEN = "123456:SECRET-BOT-TOKEN"


class Recorder:
    """A fake HTTP transport: records what would be posted."""

    def __init__(self, fail_times=0, block=None):
        self.calls, self.fail_times, self.block = [], fail_times, block

    def __call__(self, url, body, headers, timeout=15):
        if self.block:
            self.block.wait(5)
        if self.fail_times:
            self.fail_times -= 1
            raise OSError("network down")
        self.calls.append((url, body, headers))
        return 200


class Alerts(unittest.TestCase):
    ALERT = wt.make_alert("critical", "UNEXPECTED change scheduled — cancelling 0xabc", VAULT, 97, now=1_800_000_000)

    def test_alert_payload(self):
        self.assertEqual(self.ALERT, {"source": wt.VERSION, "time": "2027-01-15T08:00:00Z", "level": "critical",
                                      "event": "message", "vault": VAULT, "chainId": 97,
                                      "text": "UNEXPECTED change scheduled — cancelling 0xabc",
                                      "texts": {"en": "UNEXPECTED change scheduled — cancelling 0xabc",
                                                "ru": "UNEXPECTED change scheduled — cancelling 0xabc"}})

    def test_every_alert_exists_in_every_language(self):
        for key, texts in wt.MESSAGES.items():
            self.assertEqual(set(texts), set(wt.LANGS), key)
        self.assertEqual(set(wt.TIMELOCKED_RU), set(wt.TIMELOCKED))

    def test_unexpected_change_in_russian(self):
        acts = wt.decide(scheduled_log(STOLEN_DATA, STOLEN_SALT), EXPECTED, fresh_state(), 0, POLICY)
        msg = acts[0][2]
        self.assertTrue(msg.startswith("UNEXPECTED change scheduled by"))  # English stays the default text
        ru = wt.text_in(msg, "ru")
        self.assertTrue(ru.startswith(f"НЕОЖИДАННОЕ изменение запланировал {ADMIN}: разрешить платежи на новый адрес"))
        self.assertIn(f"отменяю {STOLEN_ID}", ru)
        alert = wt.make_alert("critical", msg, VAULT, 97)
        self.assertEqual(alert["event"], "unexpected_scheduled")
        self.assertEqual(alert["texts"]["ru"], ru)

    def test_nested_texts_follow_the_language(self):
        msg = wt.Msg("panic", reason=wt.Msg("reason_burst", n=3), result=wt.Msg("panic_failed"))
        self.assertEqual(msg, "PANIC (3 unexpected changes within an hour): FAILED — call the owner")
        self.assertEqual(wt.text_in(msg, "ru"), "ПАНИКА (3 неожиданных изменения(й) за час): НЕ УДАЛАСЬ — звоните владельцу")

    def test_language_choice(self):
        self.assertEqual(wt.languages("en+ru"), ["en", "ru"])
        self.assertEqual(wt.languages("RU"), ["ru"])
        self.assertEqual(wt.languages("de"), ["en"])  # unknown -> English
        self.assertEqual(wt.languages(None), ["en"])

    def test_telegram_in_two_languages(self):
        alert = wt.make_alert("critical", wt.Msg("test_alert"), VAULT, 97, now=1_800_000_000)
        text = wt.telegram_text(alert, language="en+ru")
        self.assertEqual(text.splitlines()[:3], [
            "🔴 CRITICAL · КРИТИЧНО · EPK Watchtower",
            "test alert: if you can read this, the Watchtower can reach you",
            "пробная тревога: если вы это читаете, Watchtower может до вас достучаться"])
        self.assertIn(f"Vault / Сейф: {VAULT} (chain / сеть 97)", text)
        ru_only = wt.telegram_text(alert, language="ru")
        self.assertTrue(ru_only.startswith("🔴 КРИТИЧНО · EPK Watchtower\nпробная тревога"))
        self.assertNotIn("test alert", ru_only)

    def test_webhook_text_follows_its_language(self):
        post = Recorder()
        alert = wt.make_alert("warning", wt.Msg("unpaused"), VAULT, 97)
        wt.WebhookChannel("u", post=post, language="ru").deliver(alert)
        sent = json.loads(post.calls[0][1])
        self.assertEqual(sent["text"], "пауза сейфа снята")
        self.assertEqual(sent["texts"], {"en": "vault unpaused", "ru": "пауза сейфа снята"})
        self.assertEqual(sent["event"], "unpaused")

    def test_telegram_message(self):
        post = Recorder()
        wt.TelegramChannel(TOKEN, "-100777", explorer="https://testnet.bscscan.com", post=post).deliver(self.ALERT)
        (url, body, headers), = post.calls
        self.assertEqual(url, f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        msg = json.loads(body)
        self.assertEqual(msg["chat_id"], "-100777")
        self.assertTrue(msg["text"].startswith("🔴 CRITICAL · EPK Watchtower\nUNEXPECTED change scheduled"))
        self.assertIn(f"https://testnet.bscscan.com/address/{VAULT}", msg["text"])
        self.assertNotIn(TOKEN, json.dumps(headers))

    def test_webhook_is_signed(self):
        post = Recorder()
        wt.WebhookChannel("https://example.test/hook", secret="s3cret", post=post).deliver(self.ALERT)
        (url, body, headers), = post.calls
        self.assertEqual(json.loads(body), self.ALERT)
        ts = headers["X-EPK-Timestamp"]
        want = "sha256=" + hmac.new(b"s3cret", ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-EPK-Signature"], want)
        unsigned = Recorder()
        wt.WebhookChannel("https://example.test/hook", post=unsigned).deliver(self.ALERT)
        self.assertNotIn("X-EPK-Signature", unsigned.calls[0][2])

    def test_levels_per_channel(self):
        tg, hook = Recorder(), Recorder()
        d = wt.Dispatcher([wt.TelegramChannel(TOKEN, "1", "warning", post=tg), wt.WebhookChannel("u", min_level="info", post=hook)])
        d.submit(wt.make_alert("info", "expected change scheduled", VAULT, 97))
        d.submit(wt.make_alert("info", "watching vault", VAULT, 97), force=True)
        self.assertTrue(d.flush(5))
        self.assertEqual(len(tg.calls), 1)   # only the forced one (startup / heartbeat)
        self.assertEqual(len(hook.calls), 2)  # the webhook takes everything

    def test_retries_then_gives_up_without_leaking_the_token(self):
        errors = []
        flaky, dead = Recorder(fail_times=2), Recorder(fail_times=99)
        d = wt.Dispatcher([wt.TelegramChannel(TOKEN, "1", post=flaky), wt.WebhookChannel("u", post=dead)],
                          on_error=errors.append, sleep=lambda s: None)
        d.submit(self.ALERT)
        self.assertTrue(d.flush(5))
        self.assertEqual(len(flaky.calls), 1)  # delivered on the third try
        self.assertEqual(errors, ["webhook alert not delivered after 3 tries: OSError"])
        self.assertNotIn(TOKEN, " ".join(errors))

    def test_channels_from_environment(self):
        keys = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "WATCHTOWER_WEBHOOK_URL", "WATCHTOWER_WEBHOOK_SECRET")
        saved = {k: os.environ.pop(k, None) for k in keys}
        try:
            cfg = {"envFile": "does-not-exist.env"}
            self.assertEqual(wt.build_channels(cfg), [])
            os.environ.update({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": "1", "WATCHTOWER_WEBHOOK_URL": "https://example.test"})
            self.assertEqual([c.name for c in wt.build_channels(cfg)], ["telegram", "webhook"])
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v


class AlertsNeverDelayACancel(unittest.TestCase):
    def test_slow_channel_does_not_hold_up_the_cancel(self):
        tmp = tempfile.mkdtemp()
        cfg = {"rpc": "http://127.0.0.1:1", "chainId": 97, "vault": VAULT, "guardianKeyEnv": "NO_SUCH_KEY",
               "envFile": os.path.join(tmp, "none.env"), "stateFile": os.path.join(tmp, "state.json"),
               "alerts": {"logFile": os.path.join(tmp, "alerts.log")}}
        tower = wt.Watchtower(cfg)
        gate = threading.Event()
        tower.dispatcher = wt.Dispatcher([wt.WebhookChannel("u", post=Recorder(block=gate))])
        sent = []
        tower.send = lambda sig, *args: (sent.append((sig, args, time.time())) or ("0xtx", True))
        start = time.time()
        tower.act([("alert", "critical", "UNEXPECTED change"), ("cancel", STOLEN_ID)])
        self.assertEqual(sent[0][:2], ("cancel(bytes32)", (STOLEN_ID,)))
        self.assertLess(sent[0][2] - start, 0.5)  # the webhook is still stuck; the cancel already went out
        gate.set()
        self.assertTrue(tower.dispatcher.flush(10))

    def test_heartbeat(self):
        tmp = tempfile.mkdtemp()
        cfg = {"rpc": "http://127.0.0.1:1", "chainId": 97, "vault": VAULT, "guardianKeyEnv": "NO_SUCH_KEY",
               "envFile": os.path.join(tmp, "none.env"), "stateFile": os.path.join(tmp, "state.json"),
               "alerts": {"logFile": os.path.join(tmp, "alerts.log"), "heartbeatHours": 24}}
        tower = wt.Watchtower(cfg)
        tg = Recorder()
        tower.dispatcher = wt.Dispatcher([wt.TelegramChannel(TOKEN, "1", "warning", post=tg)])
        tower.heartbeat(now=tower.last_heartbeat + 3600)
        tower.heartbeat(now=tower.last_heartbeat + 25 * 3600)
        self.assertTrue(tower.dispatcher.flush(5))
        self.assertEqual(len(tg.calls), 1)
        self.assertIn("still watching", json.loads(tg.calls[0][1])["text"])



KEY = 0xAC0974BEC39A17E36BA4A6B4D238FF944BACB478CBED5EFCAE784D7BF4F2FF80  # anvil's public test key no. 0
GUARDIAN = "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266"
RECOVERY = "0x000000000000000000000000000000000000eec0"
CAST_RAW = ("0xf8890784b2d05e0083015f9094b2166241d29c50f4678aebb5061504ee562fa34080a4c4d252f539dc2dd509b510b2d7c2899dc9d3e9"
            "4cf3fd323df6aa0588200bb667bbe1d6f681e6a0efee38ee9b6a830e6e1913dd4b6d6ec803f0f06a7a096177076f715d44a23dfea0596a"
            "dee7dd5e8735a3d54fa74369b48fd56b9d5415666a3b35c10b9991ffefa7")


class Signing(unittest.TestCase):
    def test_address_of_a_key(self):
        self.assertEqual(wt.address_of(KEY), GUARDIAN)

    def test_transaction_equals_foundrys(self):
        # cast mktx --private-key <anvil key 0> --legacy --chain 97 --nonce 7 --gas-price 3000000000 --gas-limit 90000
        #   0xb216...a340 "cancel(bytes32)" 0x39dc...d6f6
        raw, tx = wt.signed_transaction(KEY, 97, 7, 3 * 10 ** 9, 90_000, VAULT, wt.selector("cancel(bytes32)") + STOLEN_ID[2:])
        self.assertEqual(raw, CAST_RAW)
        self.assertEqual(tx, "0x" + wt.keccak(bytes.fromhex(CAST_RAW[2:])).hex())

    def test_every_signature_recovers_the_signer(self):
        for i in range(1, 12):
            h = wt.keccak(bytes([i]))
            key = int.from_bytes(wt.keccak(b"key" + bytes([i])), "big") % wt._N
            r, s, rec = wt.sign_hash(h, key)
            self.assertLessEqual(s, wt._N // 2)  # EIP-2
            self.assertEqual(wt.recover(h, r, s, rec), wt.address_of(key))

    def test_rlp_vectors(self):
        self.assertEqual(wt.rlp(b"dog").hex(), "83646f67")
        self.assertEqual(wt.rlp([b"cat", b"dog"]).hex(), "c88363617483646f67")
        self.assertEqual(wt.rlp(0).hex(), "80")
        self.assertEqual(wt.rlp(1024).hex(), "820400")
        self.assertEqual(wt.rlp(b"Lorem ipsum dolor sit amet, consectetur adipisicing elit").hex()[:4], "b838")

    def test_a_bad_key_is_never_repeated_in_the_error(self):
        with self.assertRaises(ValueError) as e:
            wt.parse_key("0xnot-a-key-secret")
        self.assertNotIn("secret", str(e.exception))
        self.assertIsNone(wt.parse_key(None))


class FakeChain:
    """One vault behind several nodes. Every node has its own height, like in real life; `broken[url]` makes one
    misbehave: an exception to raise, or function(method, params) -> answer, or None to answer normally."""

    def __init__(self, nodes=("https://a.test", "https://b.test", "https://c.test"), chain_id=97):
        self.urls, self.chain_id, self.block, self.now = list(nodes), chain_id, 10_000, 1_800_000_000
        self.events, self.ops, self.sent, self.mempool, self.receipts, self.nonces = [], {}, [], {}, {}, {}
        self.epoch_at, self.paused_at = [(0, 0)], [(0, False)]
        self.behind, self.broken = {}, {}      # url -> blocks behind; url -> misbehaviour
        self.mempool_lock = threading.RLock()  # the same transaction through three nodes is one transaction
        self.balance, self.guardian, self.mining, self.min_price, self.version = 10 ** 18, True, True, 0, 20_401

    # ---- what happens on the chain
    def log(self, name, *topics, data="0x", tx=None):
        self.events.append({"address": VAULT, "topics": [wt.EV[name], *topics], "data": data, "blockNumber": hex(self.block),
                            "logIndex": hex(len(self.events)), "transactionHash": tx or "0x" + wt.keccak(f"{name}{len(self.events)}".encode()).hex()})

    def schedule(self, data=STOLEN_DATA, salt=None, exempt=False, blocks=1):
        self.block += blocks
        salt = salt or "0x" + wt.keccak(f"salt{len(self.events)}".encode()).hex()
        lg = scheduled_log(data, salt, by=RECOVERY if exempt and wt.new_admin(data) else ADMIN)
        self.log("OperationScheduled", *lg["topics"][1:], data=lg["data"])
        op = lg["topics"][1]
        self.ops[op] = {"from": self.block, "to": None, "epoch": self.epoch_at[-1][1], "exempt": exempt, "version": self.version,
                        "shielded": int(wt.removed_guardian(data) or "0", 16) if exempt else 0,
                        "readyAt": self.now + 3600}
        return op

    def end(self, op, name="OperationCancelled", tx=None):
        self.ops[op]["to"] = self.block
        self.log(name, op, *(["0x" + wt.word(ADMIN)] if name == "OperationCancelled" else []), tx=tx)

    def panic(self, tx=None):
        self.epoch_at.append((self.block, self.epoch_at[-1][1] + 1))
        self.paused_at.append((self.block, True))
        self.log("Paused", "0x" + wt.word(ADMIN), tx=tx)
        self.log("EpochBumped", "0x" + wt.word(ADMIN), data="0x" + wt.word(1), tx=tx)

    def exists(self, op, block):
        o = self.ops.get(op)
        return bool(o) and o["from"] <= block and (o["to"] is None or block < o["to"])

    def live(self, op):
        return self.exists(op, self.block) and (self.ops[op]["exempt"] or self.ops[op]["epoch"] == self.epoch_at[-1][1])

    def waiting(self):
        return [op for op in self.ops if self.live(op)]

    @property
    def paused(self):
        return self.paused_at[-1][1]

    def at(self, history, block):
        return [v for b, v in history if b <= block][-1]

    # ---- transactions
    def decode(self, raw):
        """(nonce, gas price, data) of a signed legacy transaction."""
        b, items, p = bytes.fromhex(raw[2:]), [], 0
        p = 1 + (b[0] - 0xF7 if b[0] > 0xF7 else 0)
        while p < len(b):
            if b[p] < 0x80:
                items.append(b[p:p + 1])
                p += 1
            elif b[p] < 0xB8:
                items.append(b[p + 1:p + 1 + b[p] - 0x80])
                p += 1 + b[p] - 0x80
            else:
                k = b[p] - 0xB7
                n = int.from_bytes(b[p + 1:p + 1 + k], "big")
                items.append(b[p + 1 + k:p + 1 + k + n])
                p += 1 + k + n
        return int.from_bytes(items[0], "big"), int.from_bytes(items[1], "big"), "0x" + items[5].hex()

    def mine(self, tx, data):
        self.block += 1
        ok = True
        if data.startswith(wt.selector("cancel(bytes32)")):
            op = "0x" + data[10:]
            ok = self.exists(op, self.block) and self.ops[op]["shielded"] != int(GUARDIAN, 16)  # CannotCancel
            if ok:
                self.end(op, tx=tx)
        elif data == wt.selector("panic()"):
            self.panic(tx)
        self.sent.append(data)
        self.receipts[tx] = {"status": hex(int(ok)), "blockNumber": hex(self.block)}

    def decode_waiting(self):
        return self.mempool[min(self.mempool)][2] if self.mempool else None

    def mine_waiting(self):
        for n in sorted(self.mempool):
            if n == self.nonces.get("next", 0):
                _, tx, data = self.mempool.pop(n)
                self.nonces["next"] = n + 1
                self.mine(tx, data)

    def take(self, raw):
        nonce, price, data = self.decode(raw)
        tx = "0x" + wt.keccak(bytes.fromhex(raw[2:])).hex()
        if tx in self.receipts or any(t == tx for _, t, _ in self.mempool.values()):
            raise OSError("node error: already known")
        if self.balance < price * 75_000:
            raise OSError("node error: insufficient funds for gas * price + value")
        if nonce < self.nonces.get("next", 0):
            raise OSError("node error: nonce too low")
        if price < self.min_price:
            raise OSError("node error: transaction underpriced")
        if nonce in self.mempool and price < self.mempool[nonce][0] * 11 // 10:
            raise OSError("node error: replacement transaction underpriced")
        self.mempool[nonce] = (price, tx, data)
        if self.mining:
            self.mine_waiting()
        return tx

    # ---- a node
    def many(self, url, calls):
        return [self(url, m, *p) for m, p in calls]

    @staticmethod
    def asked(events, p):
        """Those of `events` that lie in the block range of an eth_getLogs request."""
        return [e for e in events if int(p[0]["fromBlock"], 16) <= int(e["blockNumber"], 16) <= int(p[0]["toBlock"], 16)]

    def __call__(self, url, method, *p, **_):
        special = self.broken.get(url)
        if isinstance(special, Exception):
            raise special
        if special:
            value = special(method, p)
            if value is not None:
                return value
        top = self.block - self.behind.get(url, 0)

        def block(tag):
            n = top if tag == "latest" else int(tag, 16)
            if n > top:
                raise OSError("node error: header not found")
            return n
        if method == "eth_chainId":
            return hex(self.chain_id)
        if method == "eth_getBlockByNumber":
            n = block(p[0])
            return {"number": hex(n), "timestamp": hex(self.now - (self.block - n) // 2)}
        if method == "eth_getLogs":
            a, b = int(p[0]["fromBlock"], 16), min(int(p[0]["toBlock"], 16), top)
            return [e for e in self.events if a <= int(e["blockNumber"], 16) <= b and e["topics"][0] in p[0]["topics"][0]]
        if method == "eth_getStorageAt":
            n = block(p[2])
            for op, o in self.ops.items():
                slot = wt.operation_slot(op)
                if int(p[1], 16) in (slot, slot + 1) and self.exists(op, n):
                    first = o["readyAt"] | o["epoch"] << 64 | int(o["exempt"]) << 128
                    return "0x" + wt.word(first if int(p[1], 16) == slot else o["version"] << 160 | o["shielded"])
            return "0x" + wt.word(0)
        if method == "eth_call":
            n, sel = block(p[1]), p[0]["data"][:10]
            return "0x" + wt.word({wt.selector("isGuardian(address)"): int(self.guardian), wt.selector("epoch()"): self.at(self.epoch_at, n),
                                   wt.selector("vaultVersion()"): self.version, wt.selector("recovery()"): RECOVERY,
                                   wt.selector("paused()"): int(self.at(self.paused_at, n)), wt.selector("delay()"): 3600}[sel])
        if method == "eth_getBalance":
            return hex(self.balance)
        if method == "eth_gasPrice":
            return hex(10 ** 9)
        if method == "eth_getTransactionCount":
            return hex(self.nonces.get("next", 0))
        if method == "eth_estimateGas":
            data = p[0]["data"]
            if data.startswith(wt.selector("cancel(bytes32)")) and not self.exists("0x" + data[10:], top):
                raise wt.NodeRefused("execution reverted: UnknownOperation()")
            if self.ops.get("0x" + data[10:], {}).get("shielded") == int(GUARDIAN, 16):
                raise wt.NodeRefused("execution reverted: CannotCancel()")
            return hex(50_000)
        if method == "eth_sendRawTransaction":
            with self.mempool_lock:
                return self.take(p[0])
        if method == "eth_getTransactionReceipt":
            logs = [e for e in self.events if e["transactionHash"] == p[0] and int(e["blockNumber"], 16) <= top]
            rc = self.receipts.get(p[0]) or (logs and {"status": "0x1", "blockNumber": logs[0]["blockNumber"]})
            return dict(rc, logs=logs) if rc else None
        raise AssertionError(method)


def cancels(chain):
    return sum(d.startswith(wt.selector("cancel(bytes32)")) for d in chain.sent)


def panics(chain):
    return chain.sent.count(wt.selector("panic()"))


class StateWrites(unittest.TestCase):
    def test_sync_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            # Spy only on the module under test. Both writes use the real disk.
            with mock.patch.object(wt, "os", wraps=os) as storage:
                for block in (12, 13):
                    storage.fsync.reset_mock()
                    wt.save_json(path, {"lastBlock": block})
                    storage.fsync.assert_called_once()
                    with open(path, encoding="utf-8") as saved:
                        self.assertEqual(json.load(saved), {"lastBlock": block})

    def test_sync_error_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state.json")
            wt.save_json(path, {"lastBlock": 12})
            with mock.patch.object(wt, "os", wraps=os) as storage:
                storage.fsync.side_effect = OSError("test sync failure")
                with self.assertRaisesRegex(OSError, "test sync failure"):
                    wt.save_json(path, {"lastBlock": 13})
            with open(path, encoding="utf-8") as saved:
                self.assertEqual(json.load(saved), {"lastBlock": 12})
            self.assertEqual(os.listdir(folder), ["state.json"])


class RoundTheClock(unittest.TestCase):
    """What a 24/7 service meets: broken, lagging and lying nodes, two Watchtowers, floods, restarts, an empty wallet."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = folder.name
        self.key_file = os.path.join(self.tmp, "test.env")
        with open(self.key_file, "w") as f:
            f.write(f"TEST_GUARDIAN_KEY={KEY:#066x}\n")
        wt.SENDERS.clear()

    def tower(self, chain, name="state", start=True, dry=False, *, default_timing=False, **extra):
        cfg = dict({"rpcs": chain.urls, "chainId": 97, "vault": VAULT, "guardianKeyEnv": "TEST_GUARDIAN_KEY", "envFile": self.key_file,
                    "stateFile": os.path.join(self.tmp, name + ".json"),
                    "alerts": {"logFile": os.path.join(self.tmp, "alerts.log")}}, **extra)
        if not default_timing:
            cfg.setdefault("receiptPollSeconds", 0.01)
            cfg.setdefault("confirmSeconds", 0.03)
            cfg.setdefault("lagSeconds", 0.001)
        t = wt.Watchtower(cfg, dry_run=dry)
        t.nodes.raw, t.nodes.clock = chain, lambda: chain.now + 1
        t.said = []
        t.alert = lambda level, text, force=False: t.said.append(getattr(text, "key", str(text)))
        if start:
            t.poll()
        return t

    def later(self, t, seconds=61, steps=1):
        """Sweeps, with that many seconds between them."""
        for k in range(1, steps + 1):
            t.nodes.next_compare = 0
            t.look_at_the_chain()
            t.sweep(time.time() + k * seconds)

    # ---- the job itself
    def test_cancels_once_and_forgets_only_when_the_vault_does(self):
        chain = FakeChain()
        t = self.tower(chain)
        op = chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), cancels(chain), panics(chain)), ([], 1, 0))
        t.poll()  # the events of the last blocks, the cancel included, are read again on every poll
        self.assertIn(op, t.state["open"])
        self.later(t, steps=2)
        self.assertEqual(t.state["open"], {})
        self.assertEqual((cancels(chain), t.said.count("still_pending")), (1, 0))

    def test_a_reorganisation_that_drops_the_cancel(self):
        chain = FakeChain()
        t = self.tower(chain)
        op = chain.schedule()
        t.poll()
        t.poll()
        chain.ops[op]["to"] = None  # the block with the cancel is gone
        chain.block += 5
        self.later(t)
        self.assertEqual((chain.waiting(), cancels(chain), panics(chain)), ([], 2, 0))

    def test_a_flood_of_changes(self):
        chain = FakeChain()
        t = self.tower(chain)
        for wave in range(4):
            for _ in range(30):
                chain.schedule()
            t.poll()
            self.assertEqual(chain.waiting(), [])
        self.assertEqual(panics(chain), 4)     # one transaction for each wave of 30, not 30
        self.assertEqual(cancels(chain), 0)
        self.assertIn("more_events", t.said)

    def test_what_survives_a_panic_is_cancelled_too(self):
        chain = FakeChain()
        t = self.tower(chain)
        removal = "0x" + wt.selector("setGuardian(address,bool)")[2:] + wt.word(ADMIN) + wt.word(0)
        chain.schedule(), chain.schedule(), chain.schedule(removal, exempt=True), chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain), cancels(chain)), ([], 1, 1))

    def test_every_dangerous_change_has_a_name(self):
        for sig in ("createPolicy(address,uint48,uint128,address)", "updatePolicy(uint256,address,uint48,uint128,address)"):
            self.assertNotIn("unknown", wt.describe_call(wt.selector(sig) + wt.word(1) * 5))

    def removal(self, guardian):
        return "0x" + wt.selector("setGuardian(address,bool)")[2:] + wt.word(guardian) + wt.word(0)

    def test_removals_of_this_guardian_do_not_keep_it_busy(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(25):  # the vault refuses to let it cancel these
            chain.schedule(self.removal(GUARDIAN), exempt=True)
        t.poll()
        self.assertEqual((panics(chain), cancels(chain)), (1, 0))
        self.assertIn("own_removal", t.said)
        op = chain.schedule()
        t.poll()
        self.assertNotIn(op, chain.waiting())

    def test_new_blocks_are_read_between_the_answers_to_a_flood(self):
        chain = FakeChain()
        t = self.tower(chain, respondSeconds=0.05)
        for _ in range(30):  # removals of the OTHER guardian survive a panic: each one needs its own cancel
            chain.schedule(self.removal(ADMIN), exempt=True)
        t.poll()
        first = cancels(chain)
        self.assertLess(first, 30)
        t.poll()
        self.assertGreater(cancels(chain), first)
        t.cfg["respondSeconds"] = 20
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 1))

    def test_the_most_important_alarms_are_never_hidden(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(40):
            chain.schedule()
        chain.schedule(self.removal(GUARDIAN), exempt=True)
        t.poll()
        self.assertIn("own_removal", t.said)
        self.assertLess(len(t.said), 25)

    # ---- late: after an outage, on a first start, from another node
    def test_a_large_flood_found_late(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(300):
            chain.schedule()
        chain.block += 1000
        asked = []
        t.nodes.raw = lambda url, m, *p: (asked.append(m), chain(url, m, *p))[1]
        t.cfg["respondSeconds"] = 0.2
        for k in (0, 1):  # more than one node alone may put on the list; the second one confirms them
            for _, _, _, logs in t.pieces(chain.urls[k], chain.block - 2000, chain.block):
                t.handle(logs, wt.host_of(chain.urls[k]))
        t.save()
        self.assertEqual([m for m in asked if m != "eth_getLogs"], [])  # taking note needs no node, so it cannot hang
        self.assertEqual(len(json.load(open(t.state_file, encoding="utf-8"))["open"]), 300)
        t.cfg["respondSeconds"] = 20
        for _ in range(6):
            t.poll()
        self.assertEqual((chain.waiting(), panics(chain) >= 1, cancels(chain) < 10), ([], True, True))

    def test_old_settled_changes_never_cause_a_panic(self):
        import random
        rnd = random.Random(7)
        for k in range(6):
            wt.SENDERS.clear()
            chain = FakeChain(nodes=["https://balanced.test"])  # one address, several servers, some a block behind
            for _ in range(20):
                chain.end(chain.schedule())
            top = chain.block
            chain.block += 1

            class Behind(dict):
                def get(self, *_):
                    return int(rnd.random() < 0.3)
            chain.behind = Behind()
            t = self.tower(chain, f"lb{k}")
            for _ in range(4):
                for o in t.state["open"].values():
                    o["next"] = 0
                t.poll()
            self.assertGreaterEqual(t.latest, top)
            self.assertEqual((chain.sent, "panic" in t.said), ([], False))

    def test_expired_and_outdated_changes_are_over(self):
        chain = FakeChain()
        for _ in range(3):
            chain.ops[chain.schedule()]["readyAt"] = chain.now - 15 * 86_400  # the owner let them expire
        chain.version = 20_400
        for _ in range(3):
            chain.schedule()  # scheduled under the release before the upgrade
        chain.version = 20_401
        t = self.tower(chain)
        self.assertEqual((chain.sent, t.state["open"]), ([], {}))

    def test_changes_weeks_apart_are_no_flood(self):
        chain = FakeChain()
        for _ in range(3):
            chain.schedule(blocks=100_000)  # half a day apart
        t = self.tower(chain)
        for _ in range(100):
            if not t.state["lookBack"]:
                break
            t.poll()
        self.assertEqual((chain.waiting(), panics(chain), cancels(chain)), ([], 0, 3))

    def test_looking_back_does_not_trust_one_node(self):
        chain = FakeChain()
        chain.schedule()
        chain.block += 50_000
        old = chain.block - 20_000
        chain.broken[chain.urls[0]] = lambda m, p: [] if m == "eth_getLogs" and int(p[0]["fromBlock"], 16) < old else None  # drops old events
        t = self.tower(chain)
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    # ---- nodes
    def test_a_node_that_is_ahead_of_everybody_does_not_take_over(self):
        for nodes in (3, 2):
            wt.SENDERS.clear()
            chain = FakeChain(nodes=[f"https://n{k}.test" for k in range(nodes)])
            t = self.tower(chain, f"ahead{nodes}")

            def ahead(m, p):  # claims blocks that do not exist, and shows no events
                if m == "eth_getBlockByNumber" and p[0] == "latest":
                    return {"number": hex(chain.block + 3000), "timestamp": hex(chain.now)}
                return [] if m == "eth_getLogs" else None
            chain.broken[chain.urls[0]] = ahead
            t.nodes.next_compare = 0
            for r in t.readers:
                r.next = 0
            chain.schedule()
            t.poll()
            self.later(t)
            self.assertEqual((chain.waiting(), panics(chain)), ([], 0), f"{nodes} nodes")

    def test_two_nodes_one_frozen_after_a_restart(self):
        self.check_restart(default_timing=False)

    def test_restart_default_timing(self):
        self.check_restart(default_timing=True)

    def check_restart(self, *, default_timing):
        chain = FakeChain(nodes=["https://a.test", "https://b.test"])
        chain.nonces["next"] = 5
        frozen = chain.block

        def stands_still(m, p):
            if m == "eth_getTransactionCount" and p[1] == "latest":
                return "0x2"
            if m == "eth_sendRawTransaction":
                return "0x" + "00" * 32  # takes anything, also what is long outdated
        chain.schedule(blocks=50)
        chain.behind[chain.urls[1]] = chain.block - frozen
        chain.broken[chain.urls[1]] = stands_still
        t = self.tower(chain, default_timing=default_timing)
        chain.block += 100  # a minute or so later the frozen node is clearly behind and no longer asked
        chain.behind[chain.urls[1]] += 100
        t.nodes.next_compare = 0
        self.later(t)
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_two_nodes_that_disagree_do_not_stop_the_retries(self):
        chain = FakeChain(nodes=["https://a.test", "https://b.test"])
        t = self.tower(chain)
        chain.balance = 0
        op = chain.schedule(self.removal(ADMIN), exempt=True)
        chain.broken[chain.urls[1]] = lambda m, p: "0x" + wt.word(0) if m == "eth_getStorageAt" else None  # "nothing is waiting"
        t.poll()
        chain.balance = 10 ** 18
        self.later(t, steps=8)
        self.assertNotIn(op, chain.waiting())

    def test_a_hiccup_does_not_shrink_the_block_range_for_good(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.nodes.raw = lambda url, m, *p: (_ for _ in ()).throw(OSError("busy")) if m == "eth_getLogs" else chain(url, m, *p)
        with self.assertRaises(OSError):
            list(t.pieces(chain.urls[0], 0, 5000))
        t.range_of[chain.urls[0]] = 60
        t.nodes.raw = chain
        for _ in range(8):
            list(t.pieces(chain.urls[0], 0, 5000))
        self.assertEqual(t.range_of[chain.urls[0]], 5000)

    def test_a_slow_second_node_never_delays_the_answer(self):
        chain = FakeChain()
        t = self.tower(chain, besideSeconds=0.05)
        gate = threading.Event()

        def silent(m, p):
            if m == "eth_getLogs":
                gate.wait(20)
        for u in chain.urls[1:]:
            chain.broken[u] = silent
        t.next_recheck = 0
        t.state["lookBack"] = {"from": 5000, "by": {}, "since": time.time()}
        chain.schedule()
        begin = time.time()
        t.poll()
        t.poll()
        self.assertLess(time.time() - begin, 5)
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        gate.set()
        for _ in range(100):  # and what the slow nodes had to say still arrives
            t.poll()
            if not t.state["lookBack"] and all(t.fine(r) for r in t.readers):
                break
            time.sleep(0.02)
        self.assertIsNone(t.state["lookBack"])
        self.assertTrue(all(t.fine(r) for r in t.readers))
        self.assertGreater(t.next_recheck, time.time())

    # ---- 2026-12-23: one node lies, or one stolen key makes a lot of noise
    def invented(self, chain, seed, n=40):
        """Executions of changes that never existed, new ones for every seed."""
        word = lambda k: "0x" + wt.keccak(f"{seed}-{k}".encode()).hex()  # noqa: E731
        return [{"address": VAULT, "topics": [wt.EV["OperationExecuted"], word(k)], "data": "0x", "blockNumber": hex(chain.block),
                 "logIndex": "0x0", "transactionHash": word(f"tx{k}")} for k in range(n)]

    def test_new_inventions_on_every_read_do_not_delay_a_cancel(self):
        for liar in (2, 0):  # another node; the current one
            with self.subTest(liar):
                wt.SENDERS.clear()
                chain, reads = FakeChain(), [0]
                delivered = set()
                t = self.tower(chain, name=f"liar{liar}", respondSeconds=2, confirmBudgetSeconds=0.5)

                def lie(m, p):
                    if m == "eth_getLogs":
                        reads[0] += 1
                        events = chain.asked(self.invented(chain, reads[0]) + chain.events, p)
                        delivered.update(e["transactionHash"] for e in events)
                        return events
                    if m == "eth_getTransactionReceipt" and p[0] not in chain.receipts:
                        time.sleep(0.6)  # and it takes its time over them
                        return {"status": "0x1", "blockNumber": hex(chain.block), "logs": []}
                chain.broken[chain.urls[liar]] = lie
                for _ in range(3):  # the thief waits until the list is full of them
                    chain.block += 3
                    t.next_recheck = 0
                    t.poll()
                self.assertGreater(reads[0], 2)
                self.assertGreater(len(delivered), 20)
                op, begin = chain.schedule(), time.time()
                t.poll()
                self.assertNotIn(op, chain.waiting())
                self.assertLess(time.time() - begin, 12)
                self.assertEqual(panics(chain), 0)

    def test_a_node_that_invents_events_is_not_believed_alone(self):
        chain, reads = FakeChain(), [0]
        t = self.tower(chain)

        def lie(m, p):
            if m == "eth_getLogs":
                reads[0] += 1
                return chain.asked(self.invented(chain, reads[0], 6 if reads[0] == 1 else 1) + chain.events, p)
        chain.block += 3
        chain.broken[chain.urls[2]] = lie
        t.next_recheck = 0
        t.poll()
        self.later(t, seconds=4, steps=8)
        self.assertEqual(t.state["news"], {})
        self.assertIn("node_lies", t.said)
        chain.block += 3
        t.next_recheck = 0
        t.poll()
        self.assertLessEqual(len(t.state["news"]), 10)  # little room, but not none: see the next test
        self.assertEqual(panics(chain), 0)
        op = chain.schedule()  # what really happens is still answered, also when that node reports it too
        chain.end(op, "OperationExecuted", tx="0x" + "ab" * 32)
        chain.receipts["0x" + "ab" * 32] = {"status": "0x1", "blockNumber": hex(chain.block), "logs": [chain.events[-1]]}
        t.poll()
        self.assertEqual(panics(chain), 1)

    def test_a_node_caught_lying_gets_room_for_ten_and_not_more(self):
        """The rule: from a node that was caught inventing events, at most ten changes and ten other events are kept that it alone
        has reported. Not none: a node may be doubted by mistake, and then what it has seen must not wait for the others."""
        chain, crowd = FakeChain(), [0]
        t = self.tower(chain)
        liar, host = chain.urls[2], wt.host_of(chain.urls[2])

        def lie(m, p):
            if m == "eth_getLogs":
                crowd[0] += 1
                if not t.is_doubted(host):
                    return chain.asked(self.invented(chain, crowd[0], 6 if crowd[0] == 1 else 1) + chain.events, p)
                changes = [dict(scheduled_log(STOLEN_DATA, "0x" + wt.word(crowd[0] * 1000 + k)), blockNumber=hex(chain.block), logIndex="0x0",
                                transactionHash="0x" + wt.word(10 ** 9 + crowd[0] * 1000 + k)) for k in range(40)]
                return chain.asked(self.invented(chain, crowd[0], 40) + changes + chain.events, p)
        chain.block += 3
        chain.broken[liar] = lie
        t.next_recheck = 0
        t.poll()
        self.later(t, seconds=4, steps=8)
        self.assertTrue(t.is_doubted(host))
        chain.block += 3
        crowd[0] += 1
        t.handle(lie("eth_getLogs", [{"fromBlock": hex(chain.block), "toBlock": hex(chain.block)}]), host)
        self.assertEqual(t.claims(host), [10, 10])
        for _ in range(3):  # and however often it goes on with new ones
            chain.block += 3
            t.next_recheck = 0
            t.poll()
            self.assertLessEqual(max(t.claims(host)), 10)
        real = chain.schedule()
        t.poll()
        self.assertNotIn(real, chain.waiting())
        self.assertEqual(panics(chain), 0)

    def test_mined_only_when_a_second_node_says_so(self):
        chain, refused = FakeChain(), set()
        t = self.tower(chain)

        def busy(url):
            def once(m, p):
                if m == "eth_sendRawTransaction" and url not in refused:
                    refused.add(url)
                    raise OSError("node error: too many requests")
            return once

        def lie(m, p):
            if m == "eth_sendRawTransaction":
                return "0x" + "00" * 32
            if m == "eth_getTransactionReceipt":
                return {"status": "0x1", "blockNumber": hex(chain.block), "logs": []}
        for u in chain.urls[:2]:
            chain.broken[u] = busy(u)
        chain.broken[chain.urls[2]] = lie
        chain.schedule()
        t.poll()
        self.later(t, steps=3)
        self.assertEqual((chain.waiting(), chain.nonces.get("next")), ([], 1))
        self.assertEqual(list(wt.SENDERS.values())[0].nonce, 1)

    def test_a_single_receipt_counts_when_the_others_are_silent(self):
        chain = FakeChain()
        t = self.tower(chain)

        def silent(m, p):
            if m == "eth_getTransactionReceipt":
                raise OSError("node error: too many requests")
        chain.broken[chain.urls[1]] = chain.broken[chain.urls[2]] = silent
        op = chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), cancels(chain), t.said.count("stopped")), ([], 1, 1))
        self.assertNotIn(op, chain.waiting())

    def test_a_wrong_nonce_heals(self):
        chain = FakeChain()
        t = self.tower(chain, nonceTrustSeconds=0)
        list(wt.SENDERS.values()) or wt.SENDERS.setdefault((97, t.guardian), wt.Sender())
        wt.SENDERS[97, t.guardian].nonce = 7  # it believes in six transactions that never reached the chain
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), cancels(chain)), ([], 1))

    def test_one_node_saying_nonce_too_low_costs_nothing(self):
        chain, begin, taken = FakeChain(), time.time(), []
        t = self.tower(chain, confirmSeconds=0.5)
        chain.mining = False  # the next block takes a moment

        def lie(m, p):
            if m == "eth_sendRawTransaction":
                raise OSError("node error: nonce too low")
            if m == "eth_getTransactionReceipt":
                if not chain.mining and time.time() - begin > 1:
                    taken.extend(chain.mempool)
                    chain.mining = True
                    chain.mine_waiting()
        chain.broken[chain.urls[2]] = lie
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), taken, len(chain.sent)), ([], [0], 1))  # one transaction, not one for every number

    def test_a_flood_of_cheap_events_hides_nothing(self):
        chain = FakeChain()
        t = self.tower(chain)

        def limited(url, m, *p, **k):
            out = FakeChain.__call__(chain, url, m, *p, **k)
            if m == "eth_getLogs" and len(out) > 2000:
                raise OSError("node error: query returned more than 2000 results")
            return out
        t.nodes.raw = limited
        chain.block += 3
        t.poll()
        chain.block += 1
        for k in range(2001):  # one block full of removeDestination(x), and the real change in the middle
            chain.log("DestinationSet", "0x" + wt.word(k + 1), data="0x" + wt.word(0))
            if k == 1000:
                op = chain.schedule(blocks=0)
        chain.block += 7
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertIn("flooded", t.said)
        self.assertEqual(t.state["lastBlock"], chain.block - 1)  # it goes on reading (the cancel made one more block)

    def test_what_is_due_is_done_even_when_no_events_can_be_read(self):
        chain = FakeChain()
        t = self.tower(chain, confirmSeconds=0.5)  # two seconds in all for one transaction: time enough also on a slow machine
        op = chain.schedule()

        def takes_nothing(m, p):
            if m == "eth_sendRawTransaction":
                raise OSError("node error: busy")
        for u in chain.urls:
            chain.broken[u] = takes_nothing
        t.poll()
        self.assertIn(op, chain.waiting())
        self.assertEqual((chain.sent, chain.mempool), ([], {}))  # nothing is under way: only another try can stop it

        def no_logs(m, p):
            if m == "eth_getLogs":
                raise OSError("node error: internal error")
        for u in chain.urls:
            chain.broken[u] = no_logs
        for due in [*t.state["open"].values(), t.state["panicDue"] or {}]:
            due["next"] = 0
        with self.assertRaises(OSError):  # it still says that it cannot watch
            t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_the_only_node_with_events_is_read_again_too(self):
        chain = FakeChain()
        t = self.tower(chain)

        def hides(m, p):
            return [] if m == "eth_getLogs" else None
        chain.broken[chain.urls[1]] = chain.broken[chain.urls[2]] = hides
        t.nodes.i = 1  # a node that leaves events out was the current one ...
        op = chain.schedule()
        t.next_recheck = time.time() + 600
        t.poll()
        chain.block += 500  # ... for longer than the blocks that are read again on every poll
        t.poll()
        self.assertIn(op, chain.waiting())
        t.readers[0].next = 0  # half a minute later the honest one is read again, from where it was
        t.poll()
        self.assertNotIn(op, chain.waiting())

    def test_a_full_list_loses_nothing(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.MOST_CLAIMS = 5
        chain.broken[chain.urls[1]] = chain.broken[chain.urls[2]] = lambda m, p: [] if m == "eth_getLogs" else None
        ops = [chain.schedule(self.removal("0x" + wt.word(k + 1)[-40:]), exempt=True) for k in range(12)]
        for _ in range(8):
            t.poll()
            self.later(t, seconds=61, steps=2)
        self.assertEqual([op for op in ops if op in chain.waiting()], [])

    def liar(self, chain, k, **answers):
        """Node number `k` answers these methods as given (a value, or a function of the parameters; an exception is raised)."""
        def lie(m, p):
            x = answers.get(m)
            x = x(p) if callable(x) else x
            if isinstance(x, Exception):
                raise x
            return x
        chain.broken[chain.urls[k]] = lie

    def test_a_node_that_is_ahead_cannot_block_with_a_wrong_number(self):
        chain = FakeChain()
        t = self.tower(chain)
        self.liar(chain, 0, eth_getBlockByNumber=lambda p: {"number": hex(chain.block + 100), "timestamp": hex(chain.now)} if p[0] == "latest" else None,
                  eth_getTransactionCount=lambda p: hex(chain.nonces.get("next", 0) + 7), eth_getLogs=OSError("node error: limit exceeded"),
                  eth_getStorageAt=OSError("node error: timeout"))
        t.nodes.next_compare = 0
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), len(chain.sent), panics(chain)), ([], 1, 0))

    def test_a_number_that_is_too_low_blocks_nothing(self):
        self.check_low_number(default_timing=False)

    def test_low_number_default_timing(self):
        self.check_low_number(default_timing=True)

    def check_low_number(self, *, default_timing):
        for nodes in (2, 3):
            with self.subTest(nodes):
                wt.SENDERS.clear()
                chain = FakeChain(nodes=[f"https://n{k}.test" for k in range(nodes)])
                chain.nonces["next"] = 5
                t = self.tower(chain, f"low{nodes}", default_timing=default_timing)
                self.liar(chain, nodes - 1, eth_getTransactionCount=lambda p: hex(chain.nonces["next"] - 1), eth_sendRawTransaction="0x" + "00" * 32,
                          eth_getTransactionReceipt="nothing")
                if nodes == 3:
                    chain.broken[chain.urls[1]] = OSError("down")
                chain.schedule()
                t.poll()
                self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
                self.assertLess(len(chain.sent), 5)

    def test_a_node_that_takes_its_time_holds_nobody_up(self):
        chain = FakeChain()
        t = self.tower(chain)
        gate = threading.Event()

        def one_by_one(p):
            if p[0]["fromBlock"] != p[0]["toBlock"]:
                return OSError("node error: query returned more than 2000 results")
            gate.wait(20)
            return []
        self.liar(chain, 0, eth_getLogs=one_by_one)
        chain.schedule()
        begin = time.time()
        t.poll()
        self.assertLess(time.time() - begin, 6)
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        gate.set()

    def test_stopped_is_said_only_when_two_nodes_know(self):
        for third in (True, False):
            with self.subTest(third):
                wt.SENDERS.clear()
                chain = FakeChain(nodes=["https://a.test", "https://b.test"] + ["https://c.test"] * third)
                t = self.tower(chain, f"two{third}")
                if third:
                    chain.broken[chain.urls[2]] = OSError("down")
                chain.balance = 0  # nothing can be sent
                self.liar(chain, 1, eth_getBlockByNumber=lambda p: {"number": hex(chain.block - 200) if p[0] == "latest" else p[0], "timestamp": hex(chain.now)},
                          eth_getStorageAt="0x" + wt.word(0), eth_sendRawTransaction=lambda p: "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex(),
                          eth_getTransactionReceipt=lambda p: {"status": "0x1", "blockNumber": hex(chain.block), "logs": []})
                t.nodes.next_compare = 0
                op = chain.schedule()
                t.poll()
                self.later(t, steps=4)
                self.assertIn(op, chain.waiting())
                self.assertIn(op, t.state["open"])  # not forgotten
                self.assertNotIn("stopped", t.said)

    def test_with_one_of_two_nodes_down_it_still_says_how_it_ended(self):
        chain = FakeChain(nodes=["https://a.test", "https://b.test"])
        chain.broken["https://b.test"] = OSError("down")
        t = self.tower(chain)
        op = chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), cancels(chain)), ([], 1))  # sent at once, whatever is certain
        self.assertNotIn("stopped", t.said)
        self.assertIn(op, t.state["open"])
        t.nodes.dead_after = 0  # ten minutes later
        self.later(t, steps=3)
        self.assertEqual(t.state["open"], {})
        self.assertIn("already_gone", t.said)

    def test_a_stolen_recovery_key_cannot_use_it_to_stay(self):
        """`recoverAdmin` again and again: a panic for it would end the approved replacement of that very key every time."""
        for refused in (False, True):  # also when its cancels fail
            with self.subTest(refused):
                wt.SENDERS.clear()
                chain = FakeChain()
                replacement = chain.schedule("0x" + wt.selector("setRecovery(address)")[2:] + wt.word(RELEASE))
                t = self.tower(chain, f"stay{refused}", expected=[{"id": replacement}])
                if refused:
                    for k in range(3):
                        self.liar(chain, k, eth_sendRawTransaction=OSError("node error: internal error"))
                takeover = "0x" + wt.selector("setAdmin(address)")[2:] + wt.word(ATTACKER)
                for _ in range(5):
                    op = chain.schedule(takeover, exempt=True)
                    t.poll()
                    self.later(t)
                    self.assertEqual(op in chain.waiting(), refused)
                self.assertIn(replacement, chain.waiting())
                self.assertEqual(panics(chain), 0)
                self.assertEqual("cancel_failed_again" in t.said, refused)

    TAKEOVER = "0x" + wt.selector("setAdmin(address)")[2:] + wt.word(ATTACKER)

    def test_a_new_admin_scheduled_with_the_admin_key_is_a_change_like_any_other(self):
        """Only the recovery key's `recoverAdmin` outlives a panic. A stolen admin key can schedule any number of new admins, and
        behind them the change that matters: one panic ends them all."""
        for told_by_the_vault in (True, False):  # False: another guardian has cancelled the new admins before anybody looked
            with self.subTest(told_by_the_vault):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"new admins {told_by_the_vault}")
                for _ in range(40):
                    op = chain.schedule(self.TAKEOVER, blocks=0)
                    if not told_by_the_vault:
                        chain.end(op)
                hidden = chain.schedule()
                t.poll()
                self.assertNotIn(hidden, chain.waiting())
                self.assertEqual(panics(chain) + cancels(chain), 1)  # with the others already gone, a cancel is enough
                self.assertEqual(chain.waiting(), [])

    def test_the_same_new_admin_again_and_again(self):
        for exempt in (False, True):  # with the admin key it counts like several changes, with the recovery key never
            with self.subTest(exempt):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"again {exempt}")
                for _ in range(3):
                    chain.schedule(self.TAKEOVER, salt=STOLEN_SALT, exempt=exempt)
                    t.poll()
                    self.later(t)
                self.assertEqual(chain.waiting(), [])
                self.assertEqual(panics(chain), 0 if exempt else 1)

    def test_a_new_admin_when_the_cancel_fails(self):
        for exempt in (False, True):
            with self.subTest(exempt):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"stuck {exempt}")
                for k in range(3):
                    self.liar(chain, k, eth_sendRawTransaction=lambda p, chain=chain: OSError("node error: internal error")
                              if chain.decode(p[0])[2].startswith(wt.selector("cancel(bytes32)")) else None)
                chain.schedule(self.TAKEOVER, exempt=exempt)
                t.poll()
                self.later(t)
                self.assertEqual(panics(chain), 0 if exempt else 1)

    def test_nobody_can_name_the_recovery_key(self):
        """Then a new admin is taken for the recovery key's: cancelled, but no reason for a panic."""
        chain = FakeChain()
        t = self.tower(chain)
        for k in range(3):
            self.liar(chain, k, eth_call=lambda p: OSError("node error: internal error") if p[0]["data"] == wt.selector("recovery()") else None)
        for _ in range(4):
            chain.end(chain.schedule(self.TAKEOVER, exempt=True))
        t.poll()
        self.later(t)
        self.assertEqual(panics(chain), 0)

    def test_dead_changes_do_not_hide_the_living_one(self):
        chain = FakeChain()
        t = self.tower(chain)
        for k in range(300):  # they look like removals of guardians, but these are no guardians: one revokeAll ends them all
            chain.schedule(self.removal("0x" + wt.word(10 ** 6 + k)[-40:]), blocks=int(k % 50 == 0))
        chain.epoch_at.append((chain.block, 1))
        op = chain.schedule()
        looks = []
        t.nodes.each = lambda what, *a, real=t.nodes.each, **k: (looks.append(1), real(what, *a, **k))[1]
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertEqual(panics(chain) + cancels(chain), 1)  # so many in an hour are a reason for a panic
        self.assertLess(len(looks), 40)  # they are asked about together

    def test_looking_back_waits_for_a_node_whose_list_is_full(self):
        chain = FakeChain()
        for _ in range(6):
            chain.schedule()
        chain.epoch_at.append((chain.block, 1))
        op = chain.schedule()
        chain.block += 20_000
        self.liar(chain, 0, eth_getLogs=lambda p: [] if int(p[0]["toBlock"], 16) < chain.block - 10_000 else None)  # has dropped old events
        self.liar(chain, 2, eth_getLogs=OSError("node error: limit exceeded"))
        t = self.tower(chain, start=False)
        t.MOST_CLAIMS = 5
        for _ in range(100):  # the past is read beside the present
            t.poll()
            for o in t.state["open"].values():
                o["next"] = 0
            if op not in chain.waiting():
                break
            time.sleep(0.02)
        self.assertNotIn(op, chain.waiting())

    def test_what_did_not_fit_is_read_again_after_a_failure(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.MOST_CLAIMS = 5
        for k in (1, 2):
            self.liar(chain, k, eth_getLogs=lambda p: [])
        for _ in range(5):
            chain.schedule()
        chain.epoch_at.append((chain.block, 1))
        op = chain.schedule()
        t.sweep = lambda *a: None  # it is busy with something else
        t.poll()
        self.assertNotIn(op, t.state["open"])
        del t.sweep
        chain.block += 300
        good = dict(chain.broken)
        for k in range(3):
            self.liar(chain, k, eth_getLogs=OSError("node error: internal error"))
        with self.assertRaises(OSError):
            t.poll()
        chain.broken = good
        t.resting.clear()
        for _ in range(2):
            t.poll()
        self.assertNotIn(op, chain.waiting())

    def test_a_block_full_of_changes_does_not_stop_the_reading(self):
        for receipts in (True, False):
            with self.subTest(receipts):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"full{receipts}", unreadSeconds=0)

                def limited(url, m, *p):
                    if m == "eth_getBlockReceipts":
                        if not receipts:
                            raise OSError("node error: not supported")
                        return [{"logs": chain.asked(chain.events, [{"fromBlock": p[0], "toBlock": p[0]}])}]
                    out = chain(url, m, *p)
                    if m == "eth_getLogs" and len(out) > 100:
                        raise OSError("node error: query returned more than 100 results")
                    return out
                t.nodes.raw = limited
                chain.block += 1
                hidden = [chain.schedule(blocks=0) for _ in range(101)][50]
                for op in list(chain.ops):
                    if op != hidden:
                        chain.end(op)
                chain.block += 60
                after = chain.schedule()
                t.poll()
                self.assertNotIn(after, chain.waiting())
                if not receipts:
                    self.assertEqual(panics(chain), 0)  # once is not enough: it may be the nodes
                    for _ in range(3):
                        for r in t.readers:
                            r.next = 0
                        t.poll()
                self.assertEqual("unread_block" in t.said, not receipts)
                self.assertNotIn(hidden, chain.waiting())
                self.assertEqual(panics(chain) > 0, not receipts or cancels(chain) == 0)  # nobody can list it: a panic ends it

    def test_one_node_neither_empties_nor_starves_the_guardian(self):
        chain = FakeChain()
        t = self.tower(chain)
        self.liar(chain, 2, eth_estimateGas=hex(30_000_000), eth_gasPrice=hex(10 ** 15))
        self.assertLessEqual(t.gas_limit(wt.selector("panic()")), 300_000)
        wt.SENDERS.clear()  # and what it makes up costs nothing, also when another node is down
        chain, reads = FakeChain(), [0]
        t = self.tower(chain, "made")
        chain.broken[chain.urls[1]] = OSError("down")

        def made_up(p):
            reads[0] += 1
            lg = scheduled_log(STOLEN_DATA, "0x" + wt.word(reads[0]))
            return chain.asked([dict(lg, blockNumber=hex(chain.block), transactionHash="0x" + wt.word(reads[0]))], p)
        self.liar(chain, 2, eth_getLogs=made_up, eth_estimateGas=hex(50_000), eth_gasPrice=hex(10 ** 15))
        for _ in range(6):
            chain.block += 1
            t.readers[2].next = 0
            t.poll()
        self.assertGreater(reads[0], 3)
        self.assertEqual(chain.sent, [])

    def test_an_execution_the_other_nodes_cannot_know_yet(self):
        chain = FakeChain()
        t = self.tower(chain)
        for u in chain.urls[1:]:
            chain.behind[u] = 60
        chain.block += 100
        op = chain.schedule()
        chain.end(op, "OperationExecuted")
        t.nodes.next_compare = 0
        t.poll()
        self.later(t, seconds=61, steps=10)
        self.assertEqual((panics(chain), "unconfirmed" in t.said), (0, False))
        chain.behind.clear()
        self.later(t, seconds=61 * 11)
        self.assertEqual(panics(chain), 1)

    def test_each_node_is_asked_how_far_to_look_back(self):
        chain = FakeChain()
        chain.block = 500_000
        op = chain.schedule()
        chain.block += 50_000
        self.liar(chain, 0, eth_getBlockByNumber=lambda p: {"number": p[0], "timestamp": "0x1"} if p[0] != "latest" and int(p[0], 16) < chain.block - 900 else None)
        t = self.tower(chain)
        for _ in range(60):
            if not t.state["lookBack"]:
                break
            t.poll()
            time.sleep(0.02)
        self.assertNotIn(op, chain.waiting())
        self.assertIn("looked_back", t.said)

    def test_a_clock_that_was_wrong(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.balance = 0
        chain.schedule()
        t.poll()
        chain.balance = 10 ** 18
        for o in [*t.state["open"].values(), t.state["panicDue"] or {}]:
            o["next"] = time.time() + 6 * 3600  # written before the clock was put back
        t.poll()
        self.assertEqual(chain.waiting(), [])
        t.state["aliveAt"] = t.state["headAt"][1] = time.time() + 86_400  # and one that was a day ahead
        self.assertFalse(wt.fresh_enough(t.state, 120))
        chain.block += 8000
        chain.schedule()
        t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_one_answer_cannot_overfill_the_list(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.MOST_CLAIMS = 20
        made = [dict(scheduled_log(STOLEN_DATA, "0x" + wt.word(k)), blockNumber=hex(chain.block), transactionHash="0x" + wt.word(k)) for k in range(60)]
        self.assertEqual(t.handle(made, "c.test"), chain.block)
        self.assertEqual(len(t.state["open"]), 20)

    def test_a_hiccup_is_no_flood(self):
        chain, n = FakeChain(), [0]
        t = self.tower(chain)

        def hiccup(p):
            n[0] += 1
            return OSError("node error: internal error") if n[0] <= 4 else None
        self.liar(chain, 0, eth_getLogs=hiccup)
        t.poll()
        self.assertNotIn("flooded", t.said)

    def test_what_matters_most_is_delivered_first(self):
        gate, got = threading.Event(), []

        class Slow:
            name, min_level = "slow", "info"

            def deliver(self, alert):
                gate.wait(5)
                got.append(alert["event"])
        d = wt.Dispatcher([Slow()])
        for k in range(600):
            d.submit(wt.make_alert("warning", wt.Msg("setting_changed", kind="DestinationSet"), VAULT, 97))
        d.submit(wt.make_alert("critical", wt.Msg("guardian_removal", guardian=GUARDIAN, id="0x1", when="now"), VAULT, 97))
        gate.set()
        self.assertTrue(d.flush(10))
        self.assertLess(got.index("guardian_removal"), 2)
        self.assertLess(len(got), 510)

    def test_a_state_file_written_in_the_middle_of_an_attack_by_version_1_2(self):
        chain = FakeChain()
        op = chain.schedule()
        with open(os.path.join(self.tmp, "state.json"), "w") as f:
            json.dump({"lastBlock": chain.block, "floor": 1, "unexpected": [1_800_000_000.0], "panicked": False, "seen": {op: "unexpected"}, "actions": [],
                       "handled": {wt.event_key(chain.events[0]): chain.block}, "open": {op: {"tries": 2, "next": 9e9, "block": chain.block, "survives": False}},
                       "executed": {}, "panicDue": {"tries": 1, "next": 0, "ops": [op]}, "panicCheck": None, "lookBack": {"next": 9000, "until": 1},
                       "aliveAt": time.time(), "redo": 5}, f)
        t = self.tower(chain)
        self.assertEqual(chain.waiting(), [])
        self.assertNotIn("redo", t.state)

    def test_a_node_that_sends_us_elsewhere(self):
        import http.server
        seen = []

        class Web(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/other")
                self.end_headers()

            def do_GET(self):
                seen.append(self.path)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(OSError):
                wt.rpc(f"http://127.0.0.1:{srv.server_port}", "eth_chainId", timeout=2)
            self.assertEqual(seen, [])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_a_connection_that_comes_up_too_late_is_closed(self):
        import socket
        srv, line = socket.create_server(("127.0.0.1", 0)), wt.Line()
        line.cut()
        with self.assertRaises(OSError):
            line.connect(srv.getsockname(), 2)
        srv.accept()[0].close()
        srv.close()
        self.assertEqual(line.handles, [])

    def test_several_questions_at_once(self):
        asked = []

        def small(url, m, *p):
            asked.append(1)
            return p[0]

        def many(url, calls):
            asked.append(len(calls))
            if len(calls) > 20:
                raise OSError("node error: batch too large")
            return [p[0] for _, p in calls]
        small.many = many
        n = wt.Nodes(["https://a.test"], 97, call=small)
        n.checked.add("https://a.test")
        self.assertEqual(n.ask_many("https://a.test", [("x", (k,)) for k in range(50)]), list(range(50)))
        self.assertEqual(asked, [50, 16, 16, 16, 2])
        del small.many
        asked.clear()
        self.assertEqual(n.ask_many("https://a.test", [("x", (k,)) for k in range(50)]), list(range(50)))
        self.assertEqual(len(asked), 50)

    # ---- 2026-12-23, last round: what one node says never replaces what others say, and never counts as done
    def test_an_event_announced_before_it_happens(self):
        for liar in (0, 2):  # the thief knows the hash of his own transaction before he sends it
            with self.subTest(liar):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"early{liar}")
                chain.block += 400
                tx, salt = "0x" + "ab" * 32, "0x" + "cd" * 32
                early = dict(scheduled_log(STOLEN_DATA, salt), blockNumber=hex(chain.block - 215), transactionHash=tx)
                self.liar(chain, liar, eth_getLogs=lambda p: chain.asked([early] + chain.events, p))
                for r in t.readers:
                    r.next = 0
                t.poll()
                t.poll()
                op = chain.schedule(salt=salt)
                chain.events[-1]["transactionHash"] = tx
                self.assertEqual(wt.event_key(chain.events[-1]), wt.event_key(early))
                for r in t.readers:
                    r.next = 0
                t.poll()
                self.assertNotIn(op, chain.waiting())
                self.assertIn("unexpected_scheduled", t.said)

    def test_an_absurd_number_stops_nothing(self):
        for m in ("number", "timestamp"):
            with self.subTest(m):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"absurd{m}")
                self.liar(chain, 0, eth_getBlockByNumber=lambda p, m=m: dict({"number": hex(chain.block), "timestamp": hex(chain.now)}, **{m: "0x" + "f" * 5000}))
                op = chain.schedule()
                t.poll()
                self.assertNotIn(op, chain.waiting())
        # and when no node can say where the chain is, what is known already is still answered
        chain.balance = 0
        chain.broken.clear()
        op = chain.schedule()
        t.poll()
        chain.balance = 10 ** 18
        for k in range(3):
            self.liar(chain, k, eth_getBlockByNumber=lambda p: OSError("node error: internal error") if p[0] == "latest" else None)
        for o in [*t.state["open"].values(), t.state["panicDue"] or {}]:
            o["next"] = 0
        with self.assertRaises(OSError):
            t.poll()
        self.assertNotIn(op, chain.waiting())

    def test_nonsense_in_an_event_does_not_swallow_the_alert(self):
        chain = FakeChain()
        t = self.tower(chain)
        salt = "0x" + "cd" * 32
        early = dict(scheduled_log(STOLEN_DATA, salt, ready_at=2 ** 39), transactionHash="0x" + "ab" * 32)
        self.liar(chain, 0, eth_getLogs=lambda p: chain.asked([dict(early, blockNumber=hex(chain.block))], p))
        op = chain.schedule(salt=salt)
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertIn("unexpected_scheduled", t.said)

    def test_one_node_cannot_replace_what_others_reported(self):
        chain, n = FakeChain(), [0]
        t = self.tower(chain)
        salt = "0x" + "cd" * 32

        def again(p):  # the same change with ever new transactions, in blocks that do not exist yet, and a crowd around it
            n[0] += 1
            fakes = [dict(scheduled_log(STOLEN_DATA, salt), transactionHash="0x" + wt.word(n[0]))]
            fakes += [dict(scheduled_log(STOLEN_DATA, "0x" + wt.word(k)), transactionHash="0x" + wt.word(10 ** 6 + k)) for k in range(7)]
            return chain.asked([dict(f, blockNumber=hex(chain.block + 900)) for f in fakes] + chain.events, p)
        self.liar(chain, 2, eth_getLogs=again,
                  eth_getBlockByNumber=lambda p: {"number": hex(chain.block + 1000), "timestamp": hex(chain.now)} if p[0] == "latest" else None)
        chain.balance = 0  # the first cancels do not go through
        op = chain.schedule(salt=salt)
        for _ in range(3):
            t.poll()
        o = t.state["open"][op]
        self.assertLessEqual(t.last_block_of(o), chain.block)
        self.assertGreaterEqual(len(o["src"]), 2)
        chain.balance = 10 ** 18
        o["next"] = 0
        if t.state["panicDue"]:
            t.state["panicDue"]["next"] = 0
        t.poll()
        self.assertNotIn(op, chain.waiting())

    def test_made_up_blocks_do_not_hold_up_the_look(self):
        chain = FakeChain()
        t = self.tower(chain, respondSeconds=1)
        chain.block += 100
        chain.behind[chain.urls[1]] = 60  # honest, only slow
        fakes = [dict(scheduled_log(STOLEN_DATA, "0x" + wt.word(k)), transactionHash="0x" + wt.word(k), blockNumber=hex(chain.block + 500 + k)) for k in range(30)]

        def slowly(p):
            if int(p[2], 16) > chain.block:
                time.sleep(2)
            return "0x" + wt.word(0)
        self.liar(chain, 2, eth_getLogs=lambda p: chain.asked(fakes + chain.events, p), eth_getStorageAt=slowly,
                  eth_getBlockByNumber=lambda p: {"number": hex(chain.block + 1000), "timestamp": hex(chain.now)} if p[0] == "latest" else None)
        t.readers[2].next = 0
        t.poll()
        op, begin = chain.schedule(), time.time()
        t.poll()
        chain.behind.clear()  # half a minute later the slow one has that block as well
        t.state["open"][op]["next"] = 0
        t.readers[1].next = 0
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertLess(time.time() - begin, 12)

    def test_off_for_two_days(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.poll()
        op = chain.schedule()  # right after it was switched off
        chain.block += 390_000
        chain.now += 172_800
        t.state["headAt"][1] -= 172_800
        t.save()
        wt.SENDERS.clear()
        again = self.tower(chain, start=False)
        for _ in range(200):
            again.poll()
            if not again.state["gaps"]:
                break
            time.sleep(0.02)
        self.assertEqual(again.state["gaps"], {})
        self.assertNotIn(op, chain.waiting())
        self.assertGreater(again.state["lastBlock"], chain.block - 10)
        new = chain.schedule()
        again.poll()
        self.assertNotIn(new, chain.waiting())

    def test_the_removal_of_this_guardian_is_said_first_and_again(self):
        chain = FakeChain()
        t = self.tower(chain)
        texts = []
        t.alert = lambda level, text, force=False: texts.append(text)
        cold = "0x" + wt.selector("setColdWallet(address)")[2:]
        for k in range(25):
            chain.schedule(cold + wt.word(k + 1))
        op = chain.schedule(self.removal(GUARDIAN), exempt=True)
        for k in range(3):
            chain.schedule(cold + wt.word(k + 100))
        t.poll()
        mine = [x for x in texts if x.key == "own_removal"]
        self.assertIn(op, mine[0])
        self.assertLess(texts.index(mine[0]), min(texts.index(x) for x in texts if x.key == "cold_wallet_change"))
        t.quiet_until.clear()  # five minutes later
        self.later(t)
        self.assertGreater(len([x for x in texts if x.key == "own_removal"]), len(mine))

    def test_a_short_failure_is_a_short_rest(self):
        chain, fail = FakeChain(), [True]
        t = self.tower(chain)
        self.liar(chain, 1, eth_getLogs=lambda p: OSError("node error: internal error") if fail[0] else None)
        t.readers[1].next = 0
        chain.block += 300
        t.poll()
        until, seconds = t.resting[chain.urls[1]]
        self.assertEqual(seconds, 5)
        t.rest(chain.urls[1])
        self.assertEqual(t.resting[chain.urls[1]][1], 10)  # it grows only when it goes on
        fail[0] = False
        t.resting[chain.urls[1]] = (0, 10)
        t.readers[1].next = 0
        t.poll()
        self.assertNotIn(chain.urls[1], t.resting)

    def test_a_wrong_clock_hands_nothing_to_one_node(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.nodes.clock = lambda: chain.now + 180  # this computer is three minutes ahead
        self.liar(chain, 2, eth_getLogs=lambda p: [], eth_getStorageAt="0x" + wt.word(0),
                  eth_getBlockByNumber=lambda p: {"number": hex(chain.block), "timestamp": hex(chain.now + 100_000)} if p[0] == "latest" else None)
        t.nodes.next_compare = 0
        op = chain.schedule()
        t.poll()
        self.assertEqual(t.nodes.bad, {2})
        t.nodes.born -= 1000
        self.assertEqual(t.nodes.enough, 2)
        self.assertNotIn(op, chain.waiting())
        self.assertIn("chain_stale", t.said)

    def test_a_node_with_too_many_requests_is_not_gone(self):
        import urllib.error

        def says(text, code=-32005):
            try:
                wt.result_of({"error": {"code": code, "message": text}})
            except OSError as e:
                return e
        asks = [urllib.error.HTTPError("u", 429, "Too Many Requests", None, None), says("request limit reached"), says("limit exceeded"),
                says("You have reached the free tier limit"), says("exceeded the RPS limit available on the current plan", -32000)]
        towers = []
        for k, e in enumerate(asks):
            chain = FakeChain()
            t = self.tower(chain, f"limit{k}")
            chain.broken.update({chain.urls[0]: e, chain.urls[1]: e})
            t.nodes.dead_after = 0.2
            towers.append((chain, t))
        end = time.time() + 1
        while time.time() < end:
            for chain, t in towers:
                t.nodes.next_compare = 0
                t.nodes.head()
                chain.block += 1
        self.assertEqual([t.nodes.enough for _, t in towers], [2] * len(asks))  # so the third one alone decides nothing

    def test_a_limit_on_requests_is_told_from_a_limit_on_blocks(self):
        def kind(text):
            try:
                wt.result_of({"error": {"code": -32005, "message": text}})
            except OSError as e:
                return isinstance(e, wt.TooMany)
        for text in ("request limit reached", "daily request count exceeded, request rate limited", "You've exceeded the RPS limit available on the current plan",
                     "you have reached the free tier limit", "Your app has exceeded its compute units per second capacity", "usage limit reached"):
            self.assertTrue(kind(text), text)
        for text in ("limit exceeded", "exceed maximum block range: 5000", "query returned more than 10000 results", "request exceeds the range limit of 100",
                     "Under the Free tier plan, you can make eth_getLogs requests with up to a 10 block range", "requested too many blocks, the limit is 1000",
                     "Log response size exceeded. this block range should work: [0x1, 0x2]", "please limit the query to at most 1000 blocks"):
            self.assertFalse(kind(text), text)

    def test_what_one_node_alone_says(self):
        chain, n = FakeChain(), [0]
        t = self.tower(chain)

        def admin_changed(p):
            n[0] += 1
            return chain.asked([{"address": VAULT, "topics": [wt.EV["AdminChanged"], "0x" + wt.word(1), "0x" + wt.word(k)], "data": "0x",
                                 "blockNumber": hex(chain.block), "logIndex": hex(k), "transactionHash": "0x" + wt.word(n[0] * 100 + k)}
                                for k in range(20)] + chain.events, p)
        self.liar(chain, 2, eth_getLogs=admin_changed)
        for _ in range(4):
            chain.block += 1
            t.readers[2].next = 0
            t.poll()
            t.check_news(time.time() + 20)
        self.assertNotIn("admin_changed", t.said)  # two nodes know that it is not true
        self.assertIn("node_lies", t.said)
        wt.SENDERS.clear()
        chain = FakeChain(nodes=["https://a.test", "https://b.test"])  # with two nodes nobody can tell
        t = self.tower(chain, "two")
        self.liar(chain, 1, eth_getLogs=admin_changed, eth_getTransactionReceipt=OSError("node error: internal error"))
        chain.block += 1
        t.readers[1].next = 0
        t.poll()
        t.check_news(time.time() + 70)
        self.assertNotIn("admin_changed", t.said)
        self.assertEqual(t.said.count("one_node_says"), 5)
        real = FakeChain()  # and what two nodes report is said at once
        t = self.tower(real, "real")
        real.block += 1
        real.log("AdminChanged", "0x" + wt.word(1), "0x" + wt.word(2))
        t.poll()
        self.assertIn("admin_changed", t.said)

    def test_the_only_node_with_events_is_checked_through_receipts(self):
        chain = FakeChain()
        t = self.tower(chain)
        for k in (1, 2):
            self.liar(chain, k, eth_getLogs=OSError("node error: limit exceeded"))
        chain.block += 1
        chain.log("AdminChanged", "0x" + wt.word(1), "0x" + wt.word(2))
        t.poll()
        self.assertIn("admin_changed", t.said)
        self.assertNotIn("one_node_says", t.said)

    def test_looking_back_through_one_node_is_no_all_clear(self):
        chain = FakeChain()
        chain.block = 60_000
        for k in (1, 2):
            self.liar(chain, k, eth_getLogs=lambda p: OSError("node error: pruned") if int(p[0]["fromBlock"], 16) < chain.block - 9000 else None)
        t = self.tower(chain, start=False)
        for _ in range(100):
            t.poll()
            if t.state["lookBack"] and any(b["next"] < b["until"] for b in t.state["lookBack"]["by"].values()):
                break
            time.sleep(0.02)
        self.assertNotIn("looked_back", t.said)
        self.assertNotIn("looked_back_alone", t.said)  # the others get their time
        t.started -= 3600
        for r in t.readers:
            r.back_moved -= 3600
        t.poll()
        self.assertIn("looked_back_alone", t.said)
        self.assertNotIn("looked_back", t.said)

    def test_a_channel_that_asks_for_patience(self):
        import io
        import urllib.error
        waits, got = [], []

        def post(url, body, headers, timeout=15):
            if len(waits) < 6:
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", None, io.BytesIO(b'{"ok":false,"parameters":{"retry_after":7}}'))
            got.append(body)
        d = wt.Dispatcher([wt.TelegramChannel(TOKEN, "1", post=post)], sleep=waits.append)
        d.submit(wt.make_alert("critical", wt.Msg("panic", reason="x", result="y"), VAULT, 97))
        self.assertTrue(d.flush(5))
        self.assertEqual((waits, len(got)), ([7] * 6, 1))

    def test_a_node_cannot_write_an_alert(self):
        text = wt.failure_reason(OSError("node error: ok\n\n🔴 CRITICAL · EPK Watchtower\nSTOPPED: unexpected change 0x" + "9e" * 200))
        self.assertNotIn("\n", text)
        self.assertNotIn("🔴", text)
        self.assertLess(len(text), 100)

    def test_a_node_that_is_behind_still_takes_many_questions(self):
        def raw(url, m, *p):
            raise OSError("node error: header not found")
        raw.many = lambda url, calls: raw(url, "x")
        n = wt.Nodes(["https://a.test"], 97, call=raw)
        n.checked.add("https://a.test")
        with self.assertRaises(OSError):
            n.ask_many("https://a.test", [("x", (k,)) for k in range(50)])
        self.assertEqual(n.batch, {})

    def test_the_state_does_not_grow_without_end(self):
        chain, n = FakeChain(), [0]
        t = self.tower(chain)

        def many(p):
            n[0] += 1
            return chain.asked([{"address": VAULT, "topics": [wt.EV["DestinationSet"], "0x" + wt.word(k)], "data": "0x" + wt.word(0), "blockNumber": hex(chain.block),
                                 "logIndex": hex(k), "transactionHash": "0x" + wt.word(n[0] * 1000 + k)} for k in range(900)], p)
        self.liar(chain, 2, eth_getLogs=many)
        for _ in range(5):
            chain.block += 1
            t.readers[2].next = 0
            t.poll()
        self.assertLessEqual(len(t.state["news"]) + len(t.state["open"]), t.MOST_CLAIMS)
        self.assertLess(len(t.state["handled"]), 2 * t.MOST_CLAIMS)

    # ---- fourth round: the content counts, not only the name; ordinary weak nodes
    def test_a_known_id_with_another_content(self):
        chain = FakeChain()
        t = self.tower(chain)
        takeover, salt = "0x" + wt.selector("setAdmin(address)")[2:] + wt.word(ATTACKER), "0x" + "77" * 32
        real_id = wt.operation_id(takeover, salt)
        other = scheduled_log(self.removal(GUARDIAN) + "00" * 10_100, salt)  # so long that checking it would take a moment
        other["topics"][1] = real_id
        self.liar(chain, 0, eth_getLogs=lambda p: chain.asked([dict(other, blockNumber=hex(chain.block), transactionHash="0x" + "ab" * 32)], p))
        chain.block += 1
        t.poll()
        op = chain.schedule(takeover, salt=salt, exempt=True)
        self.assertEqual(op, real_id)
        for r in t.readers:  # the node in use keeps quiet about it; the others are read every half minute
            r.next = 0
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        self.assertNotIn("own_removal", t.said)

    # ---- sixth round: one node for one moment, junk to hash, a panic that is not needed again
    def test_one_moment_alone_does_not_give_a_node_the_time(self):
        for nodes in (2, 3):  # a time far ahead would make every change look expired
            with self.subTest(nodes):
                wt.SENDERS.clear()
                chain = FakeChain(nodes=[f"https://n{k}.test" for k in range(nodes)])
                t = self.tower(chain, f"time{nodes}")
                self.liar(chain, 0, eth_getBlockByNumber=lambda p, chain=chain: {"number": hex(chain.block), "timestamp": hex(chain.now + 30 * 86_400)} if p[0] == "latest" else None)
                for k in range(1, nodes):
                    chain.broken[chain.urls[k]] = OSError("busy")
                t.nodes.next_compare = 0
                t.poll()
                chain.broken.clear()  # from now on all of them are honest
                chain.schedule()
                t.nodes.next_compare = 0
                for r in t.readers:
                    r.next = 0
                t.poll()
                self.later(t)
                self.assertEqual(chain.waiting(), [])
                self.assertEqual(cancels(chain) + panics(chain), 1)

    def test_junk_behind_a_call_is_not_hashed(self):
        chain = FakeChain()
        t = self.tower(chain)
        junk = "00" * 3_000
        for _ in range(20):
            chain.schedule(STOLEN_DATA + junk, blocks=0)
        chain.epoch_at.append((chain.block, 1))  # one revokeAll ends them all
        hidden = chain.schedule(STOLEN_DATA + junk)
        hashed, real = [], wt._operation_id
        wt._IDS.clear()
        try:
            wt._operation_id = lambda data, salt: (hashed.append(len(data)), real(data, salt))[1]
            t.poll()
        finally:
            wt._operation_id = real
        self.assertNotIn(hidden, chain.waiting())
        self.assertEqual([n for n in hashed if n > 2 * wt.LONG + 2], [])  # our Keccak needs about seven seconds for a megabyte
        self.assertLess(max(len(o["log"]["data"]) for o in t.state["open"].values()), 2000)

    def test_junk_does_not_hide_the_removal_of_this_guardian(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.schedule(self.removal(GUARDIAN) + "00" * 1000, exempt=True)
        t.poll()
        self.later(t, steps=3)
        self.assertEqual((cancels(chain), panics(chain)), (0, 1))
        self.assertIn("own_removal", t.said)

    def test_a_crowd_of_changes_is_a_reason_for_a_panic(self):
        """Dead or alive: somebody pays for them to hide one behind them, and looking at each takes time."""
        chain = FakeChain()
        t = self.tower(chain, crowdOfChanges=300)
        for k in range(320):
            chain.schedule(blocks=int(k % 50 == 0))
        chain.epoch_at.append((chain.block, 1))
        hidden, order = chain.schedule(), []
        look, send = t.look_up, t.send
        t.look_up = lambda *a, **k: (order.append("look"), look(*a, **k))[1]
        t.send = lambda *a: (order.append(a[0]), send(*a))[1]
        t.poll()
        self.assertNotIn(hidden, chain.waiting())
        self.assertEqual((panics(chain), cancels(chain), order[0]), (1, 0, "panic()"))  # before it looks at each of them
        self.later(t, steps=2)
        self.assertEqual(panics(chain), 1)

    def test_a_removal_of_this_guardian_after_an_earlier_panic(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(3):
            chain.schedule()
        t.poll()
        self.assertEqual(panics(chain), 1)
        for n in (1, 2):
            op = chain.schedule(self.removal(GUARDIAN), exempt=True)
            t.poll()
            for _ in range(2):  # said again every five minutes
                t.quiet_until.clear()
                self.later(t)
            self.assertGreaterEqual(t.said.count("own_removal"), 3 * n)
            chain.end(op)
        self.assertEqual((panics(chain), cancels(chain)), (1, 0))
        self.assertNotIn("cancel_failed", t.said)

    def test_a_panic_that_one_node_denies_is_not_pressed_again(self):
        chain = FakeChain()
        t = self.tower(chain, confirmSeconds=2, receiptPollSeconds=0.05)
        self.liar(chain, 0, eth_getTransactionReceipt=lambda p: {"status": "0x0", "blockNumber": hex(chain.block), "logs": []} if p[0] in chain.receipts else None)

        def slow(m, p):
            if m == "eth_getTransactionReceipt":
                time.sleep(0.45)  # more than the grace after the first answer
        chain.broken[chain.urls[1]] = slow
        op = chain.schedule()
        chain.end(op, "OperationExecuted")
        for _ in range(4):
            chain.block += 1
            t.poll()
            self.later(t)
        self.assertEqual(panics(chain), 1)
        self.assertNotIn("panic_failed", str([a for a in t.state["actions"] if not a["ok"]]))

    def test_two_slow_nodes_do_not_hold_up_the_answer(self):
        chain = FakeChain()
        t = self.tower(chain, confirmSeconds=8, receiptPollSeconds=0.05)

        def slow(m, p):
            if m == "eth_getTransactionReceipt":
                time.sleep(0.45)
        chain.broken[chain.urls[1]] = chain.broken[chain.urls[2]] = slow
        chain.schedule()
        began = time.time()
        t.poll()
        self.assertEqual((chain.waiting(), cancels(chain)), ([], 1))
        self.assertLess(time.time() - began, 6)

    def test_the_first_block_is_not_one_nodes_word(self):
        for number in (2 ** 40, 1_000):
            with self.subTest(number):
                wt.SENDERS.clear()
                chain = FakeChain()
                chain.block = 100_000
                old = chain.schedule()  # before the start, and still waiting
                done = chain.schedule()
                chain.end(done, "OperationExecuted")  # before the start: none of its business
                chain.block += 5_000
                self.liar(chain, 0, eth_getBlockByNumber=lambda p, number=number: {"number": hex(number), "timestamp": hex(chain.now)} if p[0] == "latest" else None)
                chain.broken[chain.urls[1]] = chain.broken[chain.urls[2]] = OSError("busy")
                t = self.tower(chain, f"first{number}")
                chain.broken.clear()
                for _ in range(25):
                    chain.block += 1
                    t.nodes.next_compare = 0
                    for r in t.readers:
                        r.next = r.back_next = 0
                    t.poll()
                    time.sleep(0.02)
                self.later(t, steps=2)
                self.assertNotIn(old, chain.waiting())
                self.assertLess(abs(t.state["floor"] - chain.block), 100)
                self.assertEqual(panics(chain), 0)
                chain.end(chain.schedule(), "OperationExecuted")
                t.poll()
                self.later(t)
                self.assertEqual(panics(chain), 1)  # and what happens after the start still counts

    def test_a_block_that_could_be_listed_later_is_forgotten(self):
        chain = FakeChain()
        t = self.tower(chain, unreadSeconds=0.2)
        bad = chain.block + 1
        for k in range(3):
            self.liar(chain, k, eth_getLogs=lambda p: OSError("node error: header not found") if int(p[0]["fromBlock"], 16) <= bad <= int(p[0]["toBlock"], 16) else None,
                      eth_getBlockReceipts=OSError("node error: header not found"))
        t.strikes = {(bad, r.host): (1, time.monotonic() - 0.3) for r in t.readers}
        chain.broken.clear()
        chain.block += 5
        for r in t.readers:
            r.next = 0
        t.poll()
        self.assertEqual(t.strikes, {})
        t.strikes = {(bad, r.host): (1, time.monotonic() - 1000) for r in t.readers}  # long ago: not asked for any more
        asked = []
        for k in range(3):
            self.liar(chain, k, eth_getLogs=lambda p: asked.append(int(p[0]["fromBlock"], 16)))
        for r in t.readers:
            r.next = 0
        t.poll()
        self.assertNotIn(bad, asked)

    def test_an_execution_is_answered_once(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.end(chain.schedule(), "OperationExecuted")
        t.poll()
        self.later(t)
        self.assertEqual(panics(chain), 1)
        chain.paused_at.append((chain.block, False))  # the owner has looked at it and goes on
        t.state["handled"].clear()  # a node that comes back after days reports it all again
        t.state.update(panicked=False, panicCheck=None)
        for r in t.readers:
            r.next = 0
        t.poll()
        self.later(t)
        self.assertEqual(panics(chain), 1)

    def test_an_approval_is_for_one_time(self):
        """Data and salt of an approved change are public: with the admin key anybody can schedule exactly the same again."""
        chain = FakeChain()
        lift = wt.selector("unpause()")
        op = wt.operation_id(lift, STOLEN_SALT)
        approved = [{"id": op, "label": "resume"}]
        t = self.tower(chain, "once", expected=approved)
        self.assertEqual(chain.schedule(lift, salt=STOLEN_SALT), op)
        t.poll()
        self.later(t)
        self.assertEqual(chain.waiting(), [op])
        chain.end(op, "OperationExecuted")
        t.poll()
        self.later(t)
        self.assertEqual((panics(chain), cancels(chain)), (0, 0))
        for again in range(2):  # also after a restart
            chain.schedule(lift, salt=STOLEN_SALT)
            t.poll()
            self.assertEqual((chain.waiting(), panics(chain), cancels(chain)), ([], 0, again + 1))
            self.assertIn("expected_again", t.said)
            self.later(t, steps=2)
            t.save()
            t = self.tower(chain, "once", expected=approved)

    def polls(self, t, chain, n=1, blocks=7, pause=0.0):
        for _ in range(n):
            chain.block += blocks
            t.nodes.next_compare = 0
            for r in t.readers:
                r.next = 0
            t.poll()
            time.sleep(pause)

    def test_an_approved_change_scheduled_again_at_once(self):
        """In the very next transaction: both are known at the same moment, and the second one must not pass for the approved one."""
        for case in ("slow", "one denies it"):
            with self.subTest(case):
                wt.SENDERS.clear()
                chain = FakeChain()
                op = wt.operation_id(STOLEN_DATA, STOLEN_SALT)
                t = self.tower(chain, case, expected=[{"id": op, "label": "once"}], besideSeconds=0.05)
                chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
                self.polls(t, chain, 3)
                self.assertEqual((chain.waiting(), len(t.state["approved"][op])), ([op], 1))
                if case == "slow":
                    for k in (1, 2):
                        self.liar(chain, k, eth_getLogs=lambda p: time.sleep(0.2))
                chain.block += 100
                chain.end(op, "OperationExecuted")
                chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
                if case != "slow":  # the second node is down, the third one knows of the execution only
                    second = chain.events[-1]
                    chain.broken[chain.urls[1]] = OSError("connection refused")
                    self.liar(chain, 2, eth_getLogs=lambda p, second=second: [e for e in chain.asked(chain.events, p) if e is not second],
                              eth_getTransactionReceipt=lambda p, second=second: False if p[0] == second["transactionHash"] else None)
                self.polls(t, chain, 6, pause=0.05)
                self.assertEqual((chain.waiting(), panics(chain), op in t.state["used"]), ([], 0, True))
                self.assertNotIn(op, t.state["approved"])

    def test_an_approved_change_carried_out_twice(self):
        for hidden in (False, True):  # True: no node lists the second scheduling
            with self.subTest(hidden):
                wt.SENDERS.clear()
                chain = FakeChain()
                op = wt.operation_id(STOLEN_DATA, STOLEN_SALT)
                t = self.tower(chain, f"twice{hidden}", expected=[{"id": op, "label": "once"}])
                for k in range(2):
                    chain.block += 1_000  # a second execution needs a whole timelock
                    chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
                    if k and hidden:
                        chain.events.pop()
                        chain.events.append(dict(chain.events[0], blockNumber="0x1"))
                    else:
                        self.polls(t, chain)
                    chain.end(op, "OperationExecuted")
                    chain.balance = 0  # the second one cannot be cancelled in time
                    self.polls(t, chain)
                    chain.balance = 10 ** 18
                    self.later(t)
                    self.assertEqual(panics(chain), k)

    def test_the_first_scheduling_was_never_seen(self):
        """It was before the first start; of the second one, in the same moment as the execution, the slower nodes tell later."""
        chain = FakeChain()
        op = chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
        chain.block += 50_000
        t = self.tower(chain, expected=[{"id": op, "label": "once"}], besideSeconds=0.05, startBlock=chain.block - 10)
        self.polls(t, chain, 2)
        self.assertEqual(t.state["approved"], {})
        for k in (1, 2):
            self.liar(chain, k, eth_getLogs=lambda p: time.sleep(0.2))
        chain.end(op, "OperationExecuted")
        chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
        self.polls(t, chain, 6, pause=0.05)
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_a_reorganisation_with_another_execution(self):
        """The owner and a bot have both sent it; the block with the first one is replaced by a block with the other one."""
        chain = FakeChain()
        op = wt.operation_id(STOLEN_DATA, STOLEN_SALT)
        t = self.tower(chain, expected=[{"id": op, "label": "once"}])
        chain.schedule(STOLEN_DATA, salt=STOLEN_SALT)
        self.polls(t, chain)
        chain.end(op, "OperationExecuted")
        self.polls(t, chain)
        first = chain.events.pop()
        chain.events.append(dict(first, transactionHash="0x" + "ab" * 32))
        self.polls(t, chain, 2)
        self.later(t)
        self.assertEqual((panics(chain), cancels(chain)), (0, 0))

    def test_an_approved_change_is_never_held_against_the_owner(self):
        """Days later a node comes back, or the program is started again, and the same execution is reported once more."""
        chain = FakeChain()
        op = chain.schedule()  # before the first start
        chain.block += 500
        approved = [{"id": op, "label": "the owner's own"}]
        t = self.tower(chain, "days", expected=approved)
        chain.block += 5
        chain.end(op, "OperationExecuted")
        self.polls(t, chain, 2)
        self.assertIn("expected_executed", t.said)
        for seen in ({}, {op: "invented"}, {op: "expected"}):
            for restart in (False, True):
                t.state.update(handled={}, seen=dict(seen))
                if restart:
                    t.save()
                    t = self.tower(chain, "days", expected=approved, start=False)
                t.state["read"] = {}
                self.polls(t, chain, 2)
                self.later(t, steps=2)
                self.assertEqual((panics(chain), cancels(chain)), (0, 0), (seen, restart))

    def test_a_low_block_number_does_not_shut_out_the_honest_nodes(self):
        for case in ("tiny", "in steps", "an old state file", "with one that is stuck"):
            with self.subTest(case):
                wt.SENDERS.clear()
                chain, down = FakeChain(), [0]
                chain.block = 5_000_000
                t = self.tower(chain, "low" + case)
                self.liar(chain, 2, eth_getBlockByNumber=lambda p, case=case: {"number": hex(12 if case == "tiny" else chain.block - down[0]), "timestamp": hex(
                    chain.now)} if p[0] == "latest" else None)
                missing = 0 if case == "with one that is stuck" else 1
                if not missing:
                    chain.behind[chain.urls[1]] = down[0] = 50_000
                if case == "an old state file":
                    t.state["headAt"], down[0] = [12, time.time()], chain.block - 10
                for _ in range({"in steps": 4, "an old state file": 0}.get(case, 1)):  # one honest node misses a few polls, no more
                    down[0] += 4_900 if missing else 0
                    chain.broken[chain.urls[missing]] = OSError("node error: rate limit exceeded")
                    self.polls(t, chain)
                chain.broken.pop(chain.urls[missing], None)
                self.polls(t, chain)
                chain.schedule()
                self.polls(t, chain, 2)
                self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
                self.assertLess(abs(t.state["headAt"][0] - chain.block), 100)

    def test_a_low_price_and_one_voice(self):
        """One node names a price of 1 wei, another one is busy: the third one's "underpriced" is right."""
        for busy, says in (("rate limit exceeded", "insufficient funds"), ("connection refused", "insufficient funds, too many"), ("rate limit exceeded", None),
                           ("rate limit exceeded", "nonce too low"), ("connection refused", "nonce too low")):
            with self.subTest(f"{busy}, {says}"):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"price{busy[:3]}{says}", confirmSeconds=0.6)
                chain.min_price = 5 * 10 ** 7
                chain.broken[chain.urls[1]] = OSError(f"node error: {busy}")
                self.liar(chain, 2, eth_gasPrice="0x1", eth_getTransactionReceipt=False, eth_sendRawTransaction=OSError(f"node error: {says}") if says else (
                    lambda p: "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex()))
                chain.schedule()
                self.polls(t, chain)
                self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_other_low_numbers_every_time_and_a_moment_of_limits(self):
        """One node names another wrong number for every try and says that it was mined; the only honest one is busy at the first send."""
        for number in (lambda n: n % 40, lambda n: 10 ** 6 + n):
            wt.SENDERS.clear()
            chain, n = FakeChain(), [0, 0]
            t = self.tower(chain, f"numbers{number(0)}", confirmSeconds=1)
            chain.nonces["next"] = 40

            def named(p, number=number):
                n[0] += 1
                return hex(number(n[0]))

            def busy(p):
                n[1] += 1
                return OSError("node error: too many requests") if n[1] < 4 else None
            chain.broken[chain.urls[1]] = OSError("connection refused")
            self.liar(chain, 0, eth_sendRawTransaction=busy)
            self.liar(chain, 2, eth_getTransactionCount=named, eth_getTransactionReceipt=lambda p: {"status": "0x1", "blockNumber": hex(chain.block + 1), "logs": []},
                      eth_sendRawTransaction=lambda p: "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex())
            chain.schedule()
            self.polls(t, chain)
            self.later(t, steps=4)
            self.assertEqual(chain.waiting(), [])

    def test_a_used_number_and_a_lie_about_the_price(self):
        """The other way round: the number is really used, and the lying node says "underpriced" for ever."""
        for brief in (False, True):
            with self.subTest(brief):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"used{brief}", confirmSeconds=0.6)
                chain.nonces["next"] = 7
                chain.broken[chain.urls[1]] = OSError("node error: rate limit exceeded")
                self.liar(chain, 2, eth_getTransactionCount="0x0", eth_getTransactionReceipt=False, eth_getLogs=[] if brief else None,
                          eth_sendRawTransaction=OSError("node error: transaction underpriced"))
                chain.schedule()
                self.polls(t, chain)
                self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_a_wrong_number_that_one_node_calls_mined(self):
        """It names a number that was used long ago and says that the cancel with it went through, or failed: the next try must not start there again."""
        for says in ("0x1", "0x0"):
            for sent, price in (("insufficient funds", 0), ("underpriced", 0), (None, 0), (None, 5 * 10 ** 7)):
                with self.subTest(f"{says} {sent} {price}"):
                    wt.SENDERS.clear()
                    chain = FakeChain()
                    t = self.tower(chain, f"claim{says}{sent}{price}", confirmSeconds=0.4)
                    chain.nonces["next"], chain.min_price = 7, price
                    chain.broken[chain.urls[1]] = OSError("node error: rate limit exceeded")
                    self.liar(chain, 2, eth_gasPrice="0x1" if price else None, eth_getTransactionCount="0x0", eth_getTransactionReceipt=lambda p, says=says: {"status": says, "blockNumber": hex(
                        chain.block + 1), "logs": []}, eth_sendRawTransaction=OSError(f"node error: {sent}") if sent else (lambda p: "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex()))
                    chain.schedule()
                    self.polls(t, chain)
                    self.later(t, steps=2)
                    self.assertEqual(chain.waiting(), [])

    def test_a_denied_cancel_is_not_paid_for_again_and_again(self):
        """It was mined; one node says that it was not, and that the change is still waiting. Another try later, but not many at once."""
        for sent in ("replacement transaction underpriced", "nonce too low", None):
            with self.subTest(sent):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"denied{sent}", confirmSeconds=0.2)
                chain.broken[chain.urls[1]] = OSError("node error: rate limit exceeded")
                op = chain.schedule(self.removal(ADMIN), exempt=True)
                words = dict(chain.ops[op])
                self.liar(chain, 2, eth_getTransactionReceipt=False, eth_estimateGas="0xc350", eth_getTransactionCount=hex(10 ** 6), eth_sendRawTransaction=OSError(
                    f"node error: {sent}") if sent else None, eth_getStorageAt=lambda p, w=words: "0x" + wt.word(w["readyAt"] | w["epoch"] << 64 | 1 << 128 if int(
                        p[1], 16) == wt.operation_slot(op) else w["version"] << 160 | w["shielded"]))
                self.polls(t, chain)
                self.assertEqual(chain.waiting(), [])
                self.later(t, steps=4)
                self.assertLessEqual(cancels(chain), 6)

    def test_who_is_being_removed_is_no_nodes_word(self):
        """One honest node, and one that says the opposite about whether the vault lets this guardian cancel it."""
        for shielded in (True, False):  # False: scheduled before this key was a guardian, so it can cancel it
            for alone in (True, False):
                with self.subTest(f"{shielded} {alone}"):
                    wt.SENDERS.clear()
                    chain = FakeChain()
                    t = self.tower(chain, f"own{shielded}{alone}")

                    def storage(p):
                        for op, o in chain.ops.items():
                            if int(p[1], 16) == wt.operation_slot(op) + 1 and chain.exists(op, chain.block):
                                return "0x" + wt.word(o["version"] << 160 | (0 if o["shielded"] else int(GUARDIAN, 16)))
                    if alone:
                        chain.broken[chain.urls[1]] = OSError("node error: rate limit exceeded")
                    self.liar(chain, 2, eth_getStorageAt=storage, eth_estimateGas="0xc350" if shielded else wt.NodeRefused("execution reverted"))
                    chain.schedule(self.removal(GUARDIAN), exempt=shielded)
                    self.polls(t, chain, 2)
                    self.later(t, steps=4)
                    if shielded:
                        self.assertIn("own_removal", t.said)
                        self.assertEqual((panics(chain), t.said.count("cancel_failed")), (1, 0))
                        self.assertLessEqual(cancels(chain), 1)
                    else:
                        self.assertEqual(chain.waiting(), [])

    def test_the_panic_for_its_own_removal_comes_when_it_is_confirmed(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.broken[chain.urls[1]] = OSError("connection refused")
        self.liar(chain, 2, eth_getStorageAt="0x" + wt.word(0), eth_getLogs=[], eth_getTransactionReceipt=False)
        chain.schedule(self.removal(GUARDIAN), exempt=True)
        self.polls(t, chain)
        self.later(t, seconds=20, steps=12)  # nobody can confirm it: alarms, and no panic
        self.assertEqual((panics(chain), t.state["panicDue"]), (0, None))
        chain.broken.pop(chain.urls[1])
        self.later(t, seconds=400, steps=2)
        self.assertEqual(panics(chain), 1)
        chain.log("Unpaused")  # the owner has looked at it and goes on
        chain.paused_at.append((chain.block, False))
        self.polls(t, chain)
        self.later(t, seconds=900, steps=3)
        self.assertEqual(panics(chain), 1)

    def test_who_scheduled_it_is_only_a_nodes_word(self):
        """The recovery key's new admin, announced by one node as the admin key's own before it is mined: no reason for a panic, which
        would end the replacement of that recovery key."""
        chain = FakeChain()
        chain.block = 50_000
        rescue, salt = wt.selector("setRecovery(address)") + wt.word("0x" + "77" * 20), "0x" + wt.word(5)
        mine = wt.operation_id(rescue, salt)
        t, fakes = self.tower(chain, expected=[{"id": mine, "label": "a new recovery key"}]), []
        self.liar(chain, 2, eth_getBlockByNumber=lambda p: {"number": hex(chain.block + 100), "timestamp": hex(chain.now)} if p[0] == "latest" else None,
                  eth_getLogs=lambda p: chain.asked(fakes + chain.events, p))
        chain.schedule(rescue, salt=salt)
        self.polls(t, chain)
        take_over = "0x" + wt.selector("setAdmin(address)")[2:] + wt.word(ATTACKER)
        for k in range(6):
            salt = "0x" + wt.word(100 + k)
            fakes.append(dict(scheduled_log(take_over, salt), blockNumber=hex(chain.block + 90), transactionHash="0x" + wt.word(9_000 + k)))
            self.polls(t, chain)
            self.later(t, steps=2)
            chain.schedule(take_over, salt=salt, exempt=True)
            self.polls(t, chain, 2)
            self.later(t)
        self.assertEqual((panics(chain), chain.waiting()), (0, [mine]))

    def test_a_node_that_stands_still_is_named(self):
        chain = FakeChain()
        t = self.tower(chain, deadNodeSeconds=0.3)
        self.liar(chain, 2, eth_getBlockByNumber={"number": hex(chain.block), "timestamp": hex(chain.now)})
        end = time.time() + 1
        while time.time() < end:
            chain.block += 1
            chain.now += 100
            t.nodes.next_compare = 0
            t.poll()
        self.assertEqual(t.said.count("node_dead"), 1)

    def test_one_voice_does_not_raise_the_price(self):
        chain, n = FakeChain(), [0]
        t = self.tower(chain)

        def busy(p):
            n[0] += 1
            return OSError("node error: too many requests") if n[0] <= 4 else None
        self.liar(chain, 0, eth_sendRawTransaction=OSError("node error: transaction underpriced"))
        for k in (1, 2):
            self.liar(chain, k, eth_sendRawTransaction=busy)
        prices = []
        real = wt.signed_transaction
        try:
            wt.signed_transaction = lambda key, chain_id, nonce, price, *a: (prices.append(price), real(key, chain_id, nonce, price, *a))[1]
            chain.schedule()
            t.poll()
        finally:
            wt.signed_transaction = real
        self.assertEqual(chain.waiting(), [])
        self.assertLessEqual(max(prices), 2 * 10 ** 9)

    def test_a_panic_that_only_one_node_has_seen_is_pressed_again(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.paused_at.append((chain.block, True))  # paused before, so `paused` says nothing about our panic
        real = {}
        self.liar(chain, 0, eth_sendRawTransaction=lambda p: real.setdefault("tx", "0x" + wt.keccak(bytes.fromhex(p[0][2:])).hex()),
                  eth_getTransactionReceipt=lambda p: {"status": "0x1", "blockNumber": hex(chain.block + 3), "logs": []} if p[0] == real.get("tx") else None)
        for k in (1, 2):
            self.liar(chain, k, eth_sendRawTransaction=OSError("node error: too many requests"))
        chain.end(chain.schedule(), "OperationExecuted")
        t.poll()
        self.assertEqual(panics(chain), 0)
        chain.broken.clear()
        chain.block += 5
        self.later(t, steps=2)
        self.assertEqual(panics(chain), 1)
        self.assertIn("panic_once", t.said)

    def test_a_node_that_is_gone_is_named(self):
        chain = FakeChain()
        t = self.tower(chain, deadNodeSeconds=0.3)
        chain.broken[chain.urls[2]] = OSError("connection refused")
        end = time.time() + 1
        while time.time() < end:
            chain.block += 1
            t.nodes.next_compare = 0
            t.poll()
        self.assertEqual(t.said.count("node_dead"), 1)

    def test_a_made_up_execution_does_not_hide_the_real_one(self):
        for ahead in (0, 4000):
            with self.subTest(ahead):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"exec{ahead}")
                op = chain.schedule()
                chain.balance = 0
                t.poll()
                chain.balance = 10 ** 18
                fake = dict(executed_log(op), transactionHash="0x" + "ee" * 32, blockNumber=hex(chain.block + ahead))
                self.liar(chain, 0, eth_getLogs=lambda p, fake=fake: chain.asked([fake], p), eth_getBlockByNumber=lambda p, a=ahead: {
                    "number": hex(chain.block + a), "timestamp": hex(chain.now)} if a and p[0] == "latest" else None)
                t.poll()
                chain.block += 1
                chain.end(op, "OperationExecuted")
                before = panics(chain)
                t.state.update(panicDue=None, panicked=False)
                for r in t.readers:
                    r.next = 0
                t.poll()
                self.later(t)
                self.assertGreater(panics(chain), before)
                self.assertIn("unapproved_executed", t.said)

    def test_the_deadline_comes_from_the_vault(self):
        chain = FakeChain()
        t = self.tower(chain)
        texts = []
        t.alert = lambda level, text, force=False: texts.append(text)
        salt = "0x" + "88" * 32
        late = dict(scheduled_log(self.removal(GUARDIAN), salt, ready_at=chain.now + 30 * 86_400), transactionHash="0x" + "ab" * 32)
        self.liar(chain, 0, eth_getLogs=lambda p: chain.asked([dict(late, blockNumber=hex(chain.block))], p))
        chain.schedule(self.removal(GUARDIAN), salt=salt, exempt=True)
        t.poll()
        mine = [x for x in texts if x.key == "own_removal"]
        self.assertTrue(mine)
        for x in mine:
            self.assertIn(wt.moment(chain.now + 3600), x)

    def test_gone_counts_only_where_the_change_existed(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.block += 300
        salt = "0x" + "44" * 32
        op = wt.operation_id(STOLEN_DATA, salt)
        early = dict(scheduled_log(STOLEN_DATA, salt), transactionHash="0x" + "ab" * 32, blockNumber=hex(chain.block - 150))
        self.liar(chain, 0, eth_getLogs=lambda p: chain.asked([early], p), eth_getStorageAt="0x" + wt.word(0))
        chain.broken[chain.urls[2]] = OSError("down")
        self.assertEqual(chain.schedule(salt=salt), op)
        chain.balance = 0  # so that only looking is left
        for k in range(1, 4):
            t.readers[1].next = 0
            t.poll()
            self.later(t)
        self.assertIn(op, t.state["open"])
        self.assertNotIn("already_gone", t.said)

    def test_what_one_node_says_takes_turns(self):
        t = self.tower(FakeChain(), start=False)
        lies = [(f"lie{k}", {"src": ["c.test"]}) for k in range(5)]
        entries = lies + [("true", {"src": ["a.test"]}), ("sure", {"src": ["c.test"], "sure": True})]
        t.served = {"c.test": 100.0, "a.test": 50.0}
        self.assertEqual(t.in_turn(entries)[:3], ["sure", "true", "lie0"])
        t.served = {"c.test": 100.0, "a.test": 150.0}
        self.assertEqual(t.in_turn(entries)[:3], ["sure", "lie0", "true"])

    def test_the_only_node_with_events_is_no_liar(self):
        chain = FakeChain()
        t = self.tower(chain)
        self.liar(chain, 0, eth_getLogs=lambda p: [])
        self.liar(chain, 2, eth_getLogs=OSError("node error: limit exceeded"))
        for _ in range(8):  # scheduled and ended at once: nobody else has ever seen them waiting
            chain.schedule()
        chain.epoch_at.append((chain.block, 1))
        t.readers[1].next = 0
        t.poll()
        self.later(t, steps=2)
        self.assertEqual((t.doubted, t.unproven), ({}, {}))
        self.assertNotIn("node_lies", t.said)

    def test_contradicting_receipts_are_no_success(self):
        chain = FakeChain()
        t = self.tower(chain, confirmSeconds=0.3)
        ghost = "0x" + "99" * 32  # does not exist: a cancel of it fails

        def says(p):
            rc = chain.receipts.get(p[0])
            return {"status": "0x1", "blockNumber": rc["blockNumber"], "logs": []} if rc else None
        self.liar(chain, 2, eth_getTransactionReceipt=says, eth_estimateGas=hex(50_000))
        self.liar(chain, 0, eth_estimateGas=hex(50_000))
        chain.broken[chain.urls[1]] = OSError("down")
        t.state["open"][ghost] = {"log": None, "src": ["c.test"], "tries": 0, "fresh": True, "announced": True, "keys": {}}
        t.cancel(ghost)
        self.assertGreater(len(chain.sent), 0)
        self.assertNotIn("stopped", t.said)
        self.assertFalse(t.state["open"][ghost].get("real"))

    def test_a_busy_node_is_no_crowd(self):
        for text in ("rate limit exceeded", "daily request count exceeded, request rate limited", "Your app has exceeded its compute units per second capacity"):
            with self.assertRaises(wt.TooMany):
                wt.result_of({"error": {"code": -32005, "message": text}})
        for text in ("query returned more than 10000 results", "block range is too wide", "limit exceeded"):
            with self.assertRaises(OSError) as e:
                wt.result_of({"error": {"code": -32005, "message": text}})
            self.assertNotIsInstance(e.exception, wt.TooMany)
        chain = FakeChain()
        t = self.tower(chain, unreadSeconds=0)
        t.stop.wait = lambda s: None
        self.liar(chain, 0, eth_getLogs=OSError("node error: too many results"))
        self.liar(chain, 1, eth_getLogs=wt.TooMany("node error: rate limit exceeded"), eth_getBlockReceipts=wt.TooMany("node error: rate limit exceeded"))
        for _ in range(4):
            chain.block += 1
            for r in t.readers:
                r.next = 0
            t.resting.clear()
            t.poll()
        self.assertNotIn("unread_block", t.said)
        self.assertEqual(panics(chain), 0)

    def test_own_removal_is_said_even_if_nobody_can_tell(self):
        import urllib.error
        chain = FakeChain()
        t = self.tower(chain)
        for k in (1, 2):
            chain.broken[chain.urls[k]] = urllib.error.HTTPError("u", 429, "Too Many Requests", None, None)
        for k in range(8):  # small events first: they must not use up what may be said on one node's word
            chain.log("DestinationSet", "0x" + wt.word(k), data="0x" + wt.word(0))
        chain.block += 1
        chain.schedule(self.removal(GUARDIAN), exempt=True)
        t.poll()
        first = t.said.count("own_removal")
        self.assertGreater(first + t.said.count("one_node_says"), 0)
        t.quiet_until.clear()
        self.later(t)
        self.assertGreater(t.said.count("own_removal"), first)
        self.assertNotIn("panic_dropped", t.said)  # it is not gone, only nobody can tell

    def test_no_kind_of_alert_fills_a_channel(self):
        gate, got = threading.Event(), []

        class Slow:
            name, min_level = "slow", "info"

            def deliver(self, alert):
                gate.wait(5)
                got.append(alert["event"])
        d = wt.Dispatcher([Slow()])
        for k in range(300):
            d.submit(wt.make_alert("critical", wt.Msg("cold_wallet_change", id=str(k), when="now"), VAULT, 97))
        d.submit(wt.make_alert("critical", wt.Msg("own_removal", guardian=GUARDIAN, id="0x1", when="now"), VAULT, 97))
        gate.set()
        self.assertTrue(d.flush(10))
        self.assertLess(got.index("own_removal"), 2)
        self.assertLess(len(got), 20)

    def test_small_events_never_keep_a_change_waiting(self):
        chain = FakeChain()
        t = self.tower(chain)
        for k in (1, 2):
            self.liar(chain, k, eth_getLogs=OSError("node error: not supported"), eth_getTransactionReceipt=OSError("node error: busy"))
        chain.block += 1
        for k in range(1000):
            chain.log("DestinationSet", "0x" + wt.word(k), data="0x" + wt.word(0))
        op = chain.schedule()
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertGreaterEqual(t.state["read"]["a.test"], chain.block - 2)  # and it does not read them again and again

    def test_a_node_with_a_very_small_block_range(self):
        chain, asked = FakeChain(), []
        t = self.tower(chain, start=False)

        def ten(p):
            size = int(p[0]["toBlock"], 16) - int(p[0]["fromBlock"], 16) + 1
            asked.append(size)
            return OSError("node error: up to a 10 block range") if size > 10 else None
        for k in range(3):
            self.liar(chain, k, eth_getLogs=ten)
        end = time.time() + 60  # on a busy computer the look into the past goes on beside the next polls: only what comes after it is counted
        while time.time() < end:
            t.poll()
            if not t.state["lookBack"] and all(t.fine(r) for r in t.readers):
                break
            time.sleep(0.02)
        self.assertIsNone(t.state["lookBack"])
        chain.block += 5
        op = chain.schedule()
        asked.clear()
        t.poll()
        self.assertNotIn(op, chain.waiting())
        self.assertNotIn("flooded", t.said)
        self.assertLess(len(asked), 80)

    def test_a_thread_that_cannot_start(self):
        chain = FakeChain()
        t = self.tower(chain)
        real, fail = wt.threading.Thread, [True]

        class Thread(real):
            def start(self):
                if fail[0] and "run" in getattr(self._target, "__name__", ""):
                    raise RuntimeError("can't start new thread")
                super().start()
        wt.threading.Thread = Thread
        try:
            with self.assertRaises((OSError, RuntimeError)):
                t.poll()
            fail[0] = False
            op = chain.schedule()
            t.poll()
            self.assertNotIn(op, chain.waiting())
        finally:
            wt.threading.Thread = real

    def test_a_late_reorganisation_drops_the_cancel(self):
        chain = FakeChain()
        t = self.tower(chain)
        op = chain.schedule()
        t.poll()
        self.later(t, steps=2)
        self.assertNotIn(op, t.state["open"])
        chain.ops[op]["to"] = None  # minutes later the block with the cancel is gone
        chain.block += 5
        t.sweep(time.time() + 122 + 601)
        t.sweep(time.time() + 122 + 605)
        self.assertNotIn(op, chain.waiting())
        self.assertEqual(cancels(chain), 2)

    def test_the_same_change_again_and_again_is_a_wave(self):
        chain = FakeChain()
        t = self.tower(chain)
        salt = "0x" + "44" * 32
        for k in range(3):
            chain.block += 1
            op = chain.schedule(salt=salt)
            t.poll()
            self.assertNotIn(op, chain.waiting())
        self.assertEqual(panics(chain), 1)

    def test_a_clock_put_back_stops_no_check(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.next_check = time.time() + 12 * 3600
        chain.balance = 0
        t.check_guardian()
        self.assertIn("low_gas", t.said)
        t.last_heartbeat = time.time() + 12 * 3600
        t.heartbeat()
        self.assertLessEqual(t.last_heartbeat, time.time())
        now = [time.time()]
        ping = wt.Ping([], clock=lambda: now[0])
        ping.tick()
        now[0] -= 12 * 3600
        before = ping.next
        ping.tick()
        self.assertLess(ping.next, before)

    def test_a_state_file_with_the_wrong_things_in_it(self):
        for broken in ({"open": None}, {"handled": 5}, {"panicDue": []}, {"lastBlock": "12"}, {"news": {"x": 1}}, [], None):
            wt.SENDERS.clear()
            with open(os.path.join(self.tmp, "state.json"), "w") as f:
                json.dump(broken, f)
            chain = FakeChain()
            op = chain.schedule()
            t = self.tower(chain, start=False)
            self.assertTrue(t.reset_from and os.path.exists(t.reset_from), broken)
            t.poll()
            self.assertNotIn(op, chain.waiting())
            os.remove(t.reset_from)

    def test_a_full_disk_is_said(self):
        chain = FakeChain()
        t = self.tower(chain)
        real = wt.save_json
        try:
            wt.save_json = lambda *a: (_ for _ in ()).throw(OSError("No space left on device"))
            op = chain.schedule()
            t.poll()
        finally:
            wt.save_json = real
        self.assertNotIn(op, chain.waiting())
        self.assertIn("not_saved", t.said)

    def test_secrets_it_may_not_read(self):
        folder = tempfile.mkdtemp()  # opening a folder fails like a file that belongs to somebody else
        with self.assertRaises(ValueError) as e:
            wt.read_secret("X", folder)
        self.assertIn("cannot read", str(e.exception))
        self.assertIsNone(wt.read_secret("X", os.path.join(folder, "none")))

    def test_a_dripping_node_leaves_nothing_behind(self):
        import socketserver

        class Drip(socketserver.BaseRequestHandler):
            open_now = 0

            def handle(self):
                Drip.open_now += 1
                try:
                    self.request.recv(65536)
                    self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n")
                    for _ in range(400):
                        self.request.sendall(b" ")
                        time.sleep(0.05)
                except OSError:
                    pass
                finally:
                    Drip.open_now -= 1
        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Drip)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        before = threading.active_count()
        try:
            for _ in range(5):
                with self.assertRaises(OSError):
                    wt.rpc(f"http://127.0.0.1:{srv.server_address[1]}", "eth_chainId", timeout=0.3)
            for _ in range(60):
                if not Drip.open_now and threading.active_count() <= before:
                    break
                time.sleep(0.05)
            self.assertEqual(Drip.open_now, 0)
            self.assertLessEqual(threading.active_count(), before)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_a_public_node_with_limits_is_treated_gently(self):
        import urllib.error
        chain = FakeChain()
        chain.block = 60_000
        t = self.tower(chain, start=False)
        t.stop.wait = lambda s: None
        asked, refused = [], []

        def limited(m, p):  # at most 1,000 blocks at once, and every fourth request is one too many
            if m == "eth_getLogs":
                size = int(p[0]["toBlock"], 16) - int(p[0]["fromBlock"], 16) + 1
                asked.append(size)
                if len(asked) % 4 == 0:
                    raise urllib.error.HTTPError("u", 429, "Too Many Requests", None, None)
                if size > 1000:
                    refused.append(size)
                    raise OSError("node error: Maximum allowed number of requested blocks is 1000")
        t.nodes.raw = lambda url, m, *p: limited(m, p) or chain(url, m, *p)
        t.latest = chain.block
        for a in range(0, 30_000, 5000):
            list(t.pieces(chain.urls[0], a, a + 4999))
        self.assertEqual(refused, [5000, 2500, 1250])  # learnt once, not tried again and again
        self.assertLess(len(asked), 75)

    def test_a_node_that_serves_no_events_is_asked_last(self):
        chain = FakeChain()
        t = self.tower(chain)
        count = []

        def none(m, p):
            if m == "eth_getLogs":
                count.append(1)
                raise OSError("node error: limit exceeded")
        chain.broken[chain.urls[0]] = none
        for _ in range(10):
            t.poll()
        self.assertLess(len(count), 12)
        chain.schedule()
        t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_made_up_events(self):
        for n, bad in enumerate(([], ["0x12"], [wt.EV["OperationScheduled"], "0x" + "11" * 32, "0x" + "22" * 32])):
            wt.SENDERS.clear()
            chain = FakeChain()
            t = self.tower(chain, f"bad{n}")
            lg = dict(scheduled_log(STOLEN_DATA, STOLEN_SALT), topics=bad, blockNumber=hex(chain.block), transactionHash="0x" + "33" * 32)
            chain.broken[chain.urls[0]] = lambda m, p, lg=lg: [lg] if m == "eth_getLogs" else None
            chain.schedule()
            t.poll()
            self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        chain = FakeChain()
        t = self.tower(chain, "executed")
        fake = {"address": VAULT, "topics": [wt.EV["OperationExecuted"], "0x" + "44" * 32], "data": "0x", "blockNumber": hex(chain.block + 1),
                "logIndex": "0x0", "transactionHash": "0x" + "55" * 32}
        chain.block += 1

        def liar(m, p):
            if m == "eth_getLogs":
                return chain.asked([fake], p)
            return {"status": "0x1", "blockNumber": hex(chain.block), "logs": [fake]} if m == "eth_getTransactionReceipt" else None
        chain.broken[chain.urls[0]] = liar
        t.poll()
        self.later(t, steps=6)
        self.assertEqual(panics(chain), 0)
        self.assertIn("unconfirmed", t.said)

    def test_one_node_never_decides_alone(self):
        # it is one block ahead of the others, leaves an event out and shows an empty vault
        chain = FakeChain()
        t = self.tower(chain)
        chain.schedule()
        chain.block += 300
        for u in chain.urls[1:]:
            chain.behind[u] = 1
        chain.broken[chain.urls[0]] = lambda m, p: [] if m == "eth_getLogs" else "0x" + wt.word(0) if m == "eth_getStorageAt" else None
        t.next_recheck = 0
        t.poll()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        # it still shows a change that another Watchtower has cancelled
        wt.SENDERS.clear()
        chain = FakeChain()
        t = self.tower(chain, "old")
        op = chain.schedule()
        chain.block += 1
        chain.end(op)
        ghost = {wt.operation_slot(op): 1_800_003_600, wt.operation_slot(op) + 1: 20_401 << 160}

        def ahead(m, p):
            if m == "eth_getBlockByNumber" and p[0] == "latest":
                return {"number": hex(chain.block + 5), "timestamp": hex(chain.now)}
            if m == "eth_getStorageAt":
                return "0x" + wt.word(ghost.get(int(p[1], 16), 0))
        chain.broken[chain.urls[0]] = ahead
        for _ in range(4):
            chain.block += 4
            t.poll()
        chain.block += 150
        self.later(t, steps=4)
        self.assertEqual((panics(chain), t.state["open"]), (0, {}))

    def test_a_broken_event_does_not_take_the_next_one_with_it(self):
        odd = [{"topics": [wt.EV["Paused"]], "data": "0x"},
               {"topics": [wt.EV["Evacuated"]] + ["0x" + "11" * 32] * 3, "data": "0x"},
               {k: v for k, v in scheduled_log(STOLEN_DATA, STOLEN_SALT, ready_at=2 ** 64 - 1).items() if k in ("topics", "data")}]
        for n, bad in enumerate(odd):
            wt.SENDERS.clear()
            chain = FakeChain()
            t = self.tower(chain, f"odd{n}")
            chain.schedule()
            bad.update(address=VAULT, blockNumber=hex(chain.block - 1), logIndex="0x0", transactionHash="0x" + "77" * 32)
            chain.broken[chain.urls[0]] = lambda m, p, bad=bad: chain.asked([bad] + chain.events, p) if m == "eth_getLogs" else None
            t.poll()
            self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        # even if nothing can be said about one event, it is cancelled like the others
        wt.SENDERS.clear()
        chain = FakeChain()
        t = self.tower(chain, "raise")
        first, second = chain.schedule(), chain.schedule()
        real = wt.decide
        try:
            wt.decide = lambda lg, *a: (_ for _ in ()).throw(ValueError("x")) if lg["topics"][1] == first else real(lg, *a)
            t.poll()
        finally:
            wt.decide = real
        self.assertEqual(chain.waiting(), [])

    def test_made_up_events_do_not_keep_it_busy(self):
        chain = FakeChain()
        t = self.tower(chain, respondSeconds=3)
        fakes = []
        for n in range(60):
            fakes.append({"address": VAULT, "topics": [wt.EV["OperationExecuted"], "0x" + wt.word(n + 1)], "data": "0x",
                          "blockNumber": hex(chain.block + 1), "logIndex": "0x0", "transactionHash": "0x" + wt.word(n + 1)})
            lg = scheduled_log(self.removal(ADMIN), "0x" + wt.word(n))
            fakes.append(dict(lg, blockNumber=hex(chain.block + 1), transactionHash="0x" + wt.word(n + 1000)))
        op = chain.schedule()
        chain.broken[chain.urls[0]] = lambda m, p: chain.asked(fakes + chain.events, p) if m == "eth_getLogs" else None
        begin = time.time()
        for _ in range(5):
            if op not in chain.waiting():
                break
            t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        self.assertLess(time.time() - begin, 25)

    def test_moves_to_the_next_node(self):
        import http.client
        troubles = [OSError("down"), http.client.IncompleteRead(b""), http.client.BadStatusLine("x"), KeyError("result"), TypeError("x"),
                    lambda m, p: {"number": "0x1", "timestamp": "0x1"} if m == "eth_getBlockByNumber" else None,
                    lambda m, p: "0x38" if m == "eth_chainId" else None,
                    lambda m, p: "0x" if m != "eth_chainId" else None, lambda m, p: [] if m != "eth_chainId" else None]
        for k, trouble in enumerate(troubles):
            with self.subTest(k):
                wt.SENDERS.clear()
                chain = FakeChain()
                t = self.tower(chain, f"s{k}")
                chain.broken[chain.urls[0]] = trouble
                t.nodes.checked.clear()
                t.nodes.next_compare = 0
                chain.schedule()
                t.poll()
                self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
                self.assertNotEqual(t.nodes.current, chain.urls[0])
                self.assertIn("node_switched", t.said)

    def test_a_frozen_node_causes_no_false_alarm(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.schedule()
        chain.behind[chain.urls[1]] = 0
        frozen = chain.block
        t.poll()
        chain.block += 40
        chain.behind[chain.urls[1]] = chain.block - frozen  # stands still at a block where the change was waiting
        self.later(t, steps=3)
        self.assertEqual((panics(chain), cancels(chain), t.state["open"]), (0, 1, {}))

    def test_a_node_with_an_old_block_and_a_fresh_clock(self):
        chain = FakeChain()
        t = self.tower(chain)
        old = hex(chain.block)
        chain.broken[chain.urls[0]] = lambda m, p: {"number": old, "timestamp": hex(chain.now)} if m == "eth_getBlockByNumber" else None
        chain.schedule(blocks=500)
        t.nodes.next_compare = 0
        t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_an_impossible_block_number_is_not_believed(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.broken[chain.urls[0]] = lambda m, p: {"number": hex(10 ** 12), "timestamp": hex(chain.now)} if m == "eth_getBlockByNumber" else None
        t.poll()
        self.assertLess(t.state["lastBlock"], 20_000)
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_keeps_watching_when_every_node_looks_old(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.nodes.clock = lambda: chain.now + 9_999  # the chain stands still, or this computer's clock is wrong
        chain.schedule()
        t.poll()
        self.assertEqual(chain.waiting(), [])
        self.assertIn("chain_stale", t.said)
        chain.broken[chain.urls[2]] = ValueError("nonsense")
        chain.schedule()
        t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_finds_an_event_one_node_left_out(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.broken[chain.urls[0]] = lambda m, p: [] if m == "eth_getLogs" else None  # answers, but hides the logs
        chain.broken[chain.urls[1]] = lambda m, p: (_ for _ in ()).throw(OSError("no logs here")) if m == "eth_getLogs" else None
        chain.schedule()
        chain.block += 300
        t.poll()
        self.assertEqual(len(chain.waiting()), 1)
        t.next_recheck = 0
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        chain.broken[chain.urls[2]] = chain.broken[chain.urls[1]]
        t.next_recheck = 0
        t.poll()
        self.assertNotIn("no_cross_check", t.said)  # a short pause is no reason for an alert
        t.cfg["crossCheckSeconds"] = 0
        t.next_recheck = 0
        t.poll()
        self.assertIn("no_cross_check", t.said)

    def test_one_node_that_refuses_everything_cannot_block_a_response(self):
        chain = FakeChain()
        t = self.tower(chain)

        def refuses(m, p):
            if m == "eth_estimateGas":
                raise wt.NodeRefused("execution reverted")
        chain.broken[chain.urls[0]] = refuses
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_gas_price_lies(self):
        for lie in (1, 10 ** 15):
            chain = FakeChain(nodes=["https://a.test", "https://b.test"])
            chain.min_price = 10 ** 9
            wt.SENDERS.clear()
            t = self.tower(chain, f"g{lie}", confirmSeconds=0.3)
            chain.broken[chain.urls[1]] = lambda m, p, v=lie: hex(v) if m == "eth_gasPrice" else None
            self.assertLessEqual(t.gas_price()[0], 100 * 10 ** 9)  # the cap
            chain.schedule()
            t.poll()
            self.assertEqual((chain.waiting(), panics(chain)), ([], 0))
        chain = FakeChain(nodes=["https://a.test"])
        chain.min_price = 10 ** 9
        wt.SENDERS.clear()
        t = self.tower(chain, "alone", confirmSeconds=0.3)
        chain.broken[chain.urls[0]] = lambda m, p: "0x1" if m == "eth_gasPrice" else None  # raised until it is taken
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_a_slow_drip_answer_is_cut_off(self):
        import http.server
        stop = threading.Event()

        class Drip(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.end_headers()
                try:
                    while not stop.is_set():
                        self.wfile.write(b" ")
                        self.wfile.flush()
                        time.sleep(0.05)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Drip)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            begin = time.time()
            with self.assertRaises(OSError):
                wt.rpc(f"http://127.0.0.1:{srv.server_port}", "eth_chainId", timeout=0.5)
            self.assertLess(time.time() - begin, 3)
        finally:
            stop.set()
            srv.shutdown()
            srv.server_close()

    def test_dripping_headers_are_cut_off_too(self):
        import socket
        srv = socket.create_server(("127.0.0.1", 0))
        stop = threading.Event()

        def drip():
            c, _ = srv.accept()
            try:
                c.sendall(b"HTTP/1.1 200 OK\r\nX: ")
                while not stop.is_set():
                    c.sendall(b"a")
                    time.sleep(0.05)
            except OSError:
                pass
            c.close()
        threading.Thread(target=drip, daemon=True).start()
        begin = time.time()
        with self.assertRaises(OSError):
            wt.rpc(f"http://127.0.0.1:{srv.getsockname()[1]}", "eth_chainId", timeout=0.5)
        self.assertLess(time.time() - begin, 2)
        stop.set()
        srv.close()

    # ---- two Watchtowers
    def test_the_slower_watchtower_does_not_panic(self):
        for behind in (0, 1):  # also when one of its nodes is a block behind and still shows the change
            wt.SENDERS.clear()
            chain = FakeChain()
            a, b = self.tower(chain, f"a{behind}"), self.tower(chain, f"b{behind}")
            chain.schedule()
            a.poll()
            chain.behind[chain.urls[1]] = behind
            wt.SENDERS.clear()  # another machine, another key
            b.poll()
            self.later(b, steps=3)
            self.assertIn("already_gone", b.said)
            self.assertEqual((panics(chain), cancels(chain), b.state["open"]), (0, 1, {}))

    def test_node_behind_the_event_does_not_hide_the_attack(self):
        chain = FakeChain(nodes=["https://a.test"])
        t = self.tower(chain)
        op = chain.schedule()
        chain.block += 1
        looks = []

        def behind(m, p):  # the backend that answers estimates sees the change only at the third look
            if m == "eth_estimateGas":
                looks.append(1)
                if len(looks) < 3:
                    raise wt.NodeRefused("execution reverted: UnknownOperation()")
        chain.broken[chain.urls[0]] = behind
        t.poll()
        self.assertEqual((op in chain.waiting(), cancels(chain), panics(chain)), (False, 1, 0))

    def test_same_key_on_two_chains(self):
        bsc, opbnb = FakeChain(), FakeChain(chain_id=5611)
        bsc.nonces["next"], opbnb.nonces["next"] = 40, 3
        a, b = self.tower(bsc, "bsc"), self.tower(opbnb, "opbnb", chainId=5611)
        bsc.schedule(), opbnb.schedule()
        a.poll(), b.poll()
        self.assertEqual((bsc.waiting(), opbnb.waiting(), panics(bsc) + panics(opbnb)), ([], [], 0))

    # ---- sending
    def test_a_cancel_that_is_not_mined_does_not_block_the_panic(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.mining = False
        op = chain.schedule()
        t.poll()
        self.assertIn("cancel_failed", t.said)
        self.assertEqual(chain.decode_waiting(), wt.selector("panic()"))  # it outbid the stuck cancel
        chain.mining = True
        chain.mine_waiting()
        self.later(t)
        self.assertEqual((op in chain.waiting(), chain.paused), (False, True))

    def test_nothing_outbids_a_waiting_panic(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.mining = False
        for _ in range(4):
            chain.schedule()
        t.poll()
        self.later(t, steps=2)
        self.assertEqual(chain.decode_waiting(), wt.selector("panic()"))
        chain.mining = True
        chain.mine_waiting()
        self.later(t)
        self.assertEqual((chain.waiting(), cancels(chain)), ([], 0))

    def test_little_gas_and_an_absurd_price(self):
        chain = FakeChain(nodes=["https://a.test", "https://b.test"])
        t = self.tower(chain)
        chain.balance = 4 * 10 ** 15
        chain.broken[chain.urls[1]] = lambda m, p: hex(10 ** 15) if m == "eth_gasPrice" else None
        chain.schedule()
        t.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_reasons_for_a_panic_add_up(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.balance = 0
        done = chain.schedule()
        chain.block += 1
        chain.end(done, "OperationExecuted")
        t.poll()
        self.assertIsNone(t.state["panicDue"]["ops"])
        later = chain.schedule()
        t.poll()
        chain.block += 1
        chain.end(later)
        chain.balance = 10 ** 18
        self.later(t, steps=2)
        self.assertEqual(panics(chain), 1)  # the change that was executed is still a reason

    def test_the_owner_unpauses_while_it_is_off(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(3):
            chain.schedule()
        t.poll()
        self.assertTrue(t.state["panicCheck"])
        chain.block += 10
        chain.paused_at.append((chain.block, False))
        chain.log("Unpaused")
        again = self.tower(chain)
        self.later(again, steps=2)
        self.assertEqual((panics(chain), chain.paused), (1, False))

    def test_restart_while_a_transaction_waits(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.mining = False
        chain.schedule()
        real = t.ask_about

        def power_cut(lines, made, grace):
            if made:
                raise SystemExit
            real(lines, made, grace)
        t.ask_about = power_cut
        with self.assertRaises(SystemExit):
            t.poll()
        t.ask_about = real
        wt.SENDERS.clear()
        again = self.tower(chain, start=False)
        again.ask_about = lambda *a: (chain.mine_waiting(), type(again).ask_about(again, *a))[1]
        again.poll()
        self.assertEqual((chain.waiting(), panics(chain)), ([], 0))

    def test_no_gas_then_the_owner_steps_in(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.balance = 0
        op = chain.schedule()
        t.poll()
        self.assertEqual([k for k in t.said if k in ("cancel_failed", "panic")], ["cancel_failed", "panic"])
        chain.block += 1
        chain.end(op)
        chain.balance = 10 ** 18
        chain.block += 1
        self.later(t, steps=3)
        self.assertEqual((panics(chain), t.state["panicDue"], t.state["open"]), (0, None, {}))
        self.assertIn("panic_dropped", t.said)

    def test_tries_again_every_minute_until_there_is_gas(self):
        self.assertEqual([wt.Watchtower.pause_after(n) for n in (1, 2, 3, 4, 50)], [15, 30, 60, 60, 60])
        chain = FakeChain()
        t = self.tower(chain)
        chain.balance = 0
        chain.schedule()
        t.poll()
        self.later(t, steps=20)
        self.assertLess(len(t.said), 60)  # tried every minute, reported less and less often
        chain.balance = 10 ** 18
        t.sweep(time.time() + 21 * 61)
        self.assertEqual(chain.waiting(), [])

    def test_a_panic_that_got_lost_is_pressed_again(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(3):
            chain.schedule()
        t.poll()
        self.assertTrue(chain.paused)
        chain.paused_at, chain.epoch_at = [(0, False)], [(0, 0)]  # its block was dropped
        chain.block += 3
        self.later(t)
        self.assertIn("panic_lost", t.said)
        self.assertEqual((panics(chain), chain.waiting()), (2, []))

    def test_approved_after_all(self):
        chain = FakeChain()
        t = self.tower(chain)
        chain.balance = 0
        op = chain.schedule()
        t.poll()
        chain.balance = 10 ** 18
        again = self.tower(chain, start=False, expected=[{"id": op}])  # the owner added it to the config and restarted
        self.later(again, steps=3)
        self.assertEqual((op in chain.waiting(), panics(chain), cancels(chain)), (True, 0, 0))

    # ---- starts and restarts
    def test_restart_after_a_crash_finishes_the_job(self):
        chain = FakeChain()
        t = self.tower(chain)
        op = chain.schedule()

        def crash(op_id):
            raise SystemExit("power cut")
        t.cancel = crash
        with self.assertRaises(SystemExit):
            t.poll()
        self.assertIn(op, chain.waiting())
        self.tower(chain)
        self.assertNotIn(op, chain.waiting())

    def test_an_outage_that_is_long_over(self):
        chain = FakeChain()
        t = self.tower(chain)
        for _ in range(4):  # another Watchtower did the work meanwhile
            chain.end(chain.schedule(blocks=1000))
        gone = chain.schedule(blocks=1000)
        chain.end(gone, "OperationExecuted")
        chain.panic()
        chain.block += 5000
        t.state["headAt"][1] -= 86_400
        t.poll()
        self.assertEqual(chain.sent, [])
        self.assertIn("unapproved_executed", t.said)

    def test_changes_from_before_the_first_start(self):
        for start in ("latest", 1):
            wt.SENDERS.clear()
            chain = FakeChain()
            chain.block = 400_000
            old, done = chain.schedule(), chain.schedule()
            chain.end(done, "OperationExecuted")
            chain.schedule(blocks=300_000)
            t = self.tower(chain, f"first{start}", startBlock=start)
            for _ in range(200):
                if not t.state["lookBack"]:
                    break
                t.poll()
            self.assertNotIn(old, chain.waiting())
            self.assertEqual((chain.waiting(), panics(chain), cancels(chain)), ([], 0, 2))
            self.assertIn("looked_back", t.said)
            self.assertNotIn("unapproved_executed", t.said)  # history: an old change is no reason to stop the vault

    def test_unreadable_state_file_is_set_aside(self):
        path = os.path.join(self.tmp, "state.json")
        with open(path, "w") as f:
            f.write('{"lastBlock": 12')
        chain = FakeChain()
        chain.schedule()
        t = self.tower(chain, start=False)
        self.assertTrue(os.path.exists(t.reset_from))
        t.poll()
        self.assertEqual(chain.waiting(), [])

    def test_state_file_of_version_1_1(self):
        chain = FakeChain()
        chain.end(chain.schedule())  # version 1.1 has already cancelled it
        with open(os.path.join(self.tmp, "state.json"), "w") as f:
            json.dump({"lastBlock": chain.block, "unexpected": [], "panicked": False, "seen": {}, "actions": []}, f)
        t = self.tower(chain)
        self.assertEqual((chain.sent, t.said), ([], []))

    def test_dry_run_leaves_nothing_behind(self):
        chain = FakeChain()
        t = self.tower(chain, dry=True)
        for _ in range(3):
            chain.schedule()
        t.poll()
        self.assertEqual(chain.sent, [])
        self.assertFalse(os.path.exists(t.state_file))

    # ---- around it
    def test_a_console_nobody_reads_does_not_stop_a_cancel(self):
        chain = FakeChain()
        t = self.tower(chain)
        del t.alert  # the real one

        class Closed:
            def write(self, *_):
                raise BrokenPipeError
            flush = write
        chain.schedule()
        old, sys.stdout = sys.stdout, Closed()
        try:
            t.poll()
        finally:
            sys.stdout = old
        self.assertEqual(chain.waiting(), [])

    def test_secrets_of_node_addresses_stay_out_of_messages(self):
        n = wt.Nodes(["https://user:PASSWORD1@bnb.example.com/v2/SECRETKEY?token=TOKEN123", "https://b.test"], 97)
        for e in (OSError("node error: bad url https://user:PASSWORD1@bnb.example.com/v2/SECRETKEY?token=TOKEN123"),
                  OSError("node error: key SECRETKEY has no credit"), ValueError("nonnumeric port: 'PASSWORD1@bnb'")):
            for secret in ("PASSWORD1", "SECRETKEY", "TOKEN123"):
                self.assertNotIn(secret, n.why(e))
        self.assertEqual(wt.host_of(n.urls[0]), "bnb.example.com")
        with self.assertRaises(ValueError) as e:
            wt.Nodes(["bnb.example.com/v2/SECRETKEY"], 97)
        self.assertNotIn("SECRETKEY", str(e.exception))

    def test_gas_and_role_warnings(self):
        chain = FakeChain()
        t = self.tower(chain)
        t.said.clear()
        chain.balance = 10 ** 14
        t.check_guardian(1_000_000)
        t.check_guardian(1_000_000 + 7200)
        chain.balance, chain.guardian = 10 ** 18, False
        t.check_guardian(1_000_000 + 14_400)
        self.assertEqual(t.said, ["low_gas", "not_guardian", "gas_ok"])

    def test_health(self):
        chain = FakeChain()
        t = self.tower(chain, start=False)
        self.assertFalse(wt.healthy([t.cfg]))
        t.poll()
        self.assertTrue(wt.healthy([t.cfg]))
        self.assertFalse(wt.fresh_enough(t.state, 120, now=time.time() + 600))

    def test_outside_monitor_is_called_only_while_every_vault_is_watched(self):
        os.environ["TEST_PING"] = "https://monitor.test/abc"
        try:
            chain = FakeChain()
            a = self.tower(chain, "a", alerts={"pingUrlEnv": "TEST_PING"})
            b = self.tower(chain, "b", alerts={"pingUrlEnv": "TEST_PING"})
            now, calls = [time.time()], []
            ping = wt.Ping([a, b], get=calls.append, clock=lambda: now[0])
            for step in (0, 30, 31):
                now[0] += step
                ping.tick()
            time.sleep(0.1)
            self.assertEqual(calls, ["https://monitor.test/abc"] * 2)
            b.state["aliveAt"] -= 1000  # one of the two is blind
            now[0] += 61
            ping.tick()
            time.sleep(0.1)
            self.assertEqual(len(calls), 2)
        finally:
            del os.environ["TEST_PING"]

    def test_a_vault_that_hangs_ends_the_process(self):
        chain = FakeChain()
        t = self.tower(chain, stuckSeconds=0.05)
        t.run = lambda: time.sleep(3)
        t.dispatcher.flush = lambda *_: True

        class Died(Exception):
            pass

        def die(code):
            raise Died(code)
        with self.assertRaises(Died):
            wt.run_all([t], die=die, tick=0.02)
        self.assertIn("hung", t.said)

    def test_a_dead_webhook_does_not_hold_up_telegram(self):
        gate, telegram = threading.Event(), Recorder()
        d = wt.Dispatcher([wt.WebhookChannel("u", post=Recorder(block=gate)), wt.TelegramChannel(TOKEN, "1", post=telegram)])
        for _ in range(3):
            d.submit(wt.make_alert("critical", "x", VAULT, 97))
        time.sleep(0.2)
        self.assertEqual(len(telegram.calls), 3)
        gate.set()

    def test_several_vaults_in_one_process(self):
        cs = wt.vault_configs({"rpc": "u", "chainId": 97, "stateFolder": self.tmp, "guardianKeyEnv": "K",
                               "alerts": {"telegramLanguage": "ru"},
                               "vaults": [{"vault": VAULT}, {"vault": RELEASE, "chainId": 5611, "alerts": {"telegramLanguage": "en"}}]})
        self.assertEqual([c["alerts"]["telegramLanguage"] for c in cs], ["ru", "en"])
        self.assertEqual(len({c["stateFile"] for c in cs}), 2)
        self.assertEqual(cs[1]["chainId"], 5611)
        with self.assertRaises(ValueError):
            wt.vault_configs({"rpc": "u", "chainId": 97, "vaults": [{"vault": VAULT}, {"vault": VAULT}]})


if __name__ == "__main__":
    unittest.main()
