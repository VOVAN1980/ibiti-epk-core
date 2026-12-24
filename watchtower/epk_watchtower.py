# SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
# Copyright (c) 2026 Volodymyr Podkorytov (IBITI Labs). See LICENSE.
"""EPK Watchtower — an automatic guardian for one EPKVault.

The vault already makes every loosening change (new destination, higher limit, new admin, weaker
guardians, shorter delay, upgrade, ...) wait in a timelock, and any guardian may cancel it while it
waits. That protection only works if someone is watching. The Watchtower watches instead of a person:

  * a change the owner approved in advance (listed in the config)  -> left alone, logged;
  * any other scheduled change                                       -> cancelled at once with the
                                                                        guardian key, alert sent;
  * cancel fails, or too many unexpected changes in an hour, or an
    unapproved change gets executed                                  -> panic(): pause + revoke all;
  * pauses, admin changes, epoch bumps, ...                          -> alert.

It only ever calls the guardian's own buttons: `cancel(id)` and `panic()`. A guardian can never move
funds. A thief with its key could stop the vault, take settings away (payees, limits, sessions) and veto
the owner's changes, until the owner has replaced that guardian through the timelock. Run it on a
different machine than the admin key.

It keeps going when something breaks. Several nodes can be configured: a node that fails, lags behind
or sits on another chain is replaced by the next one, recent blocks are read again from another node
(an event one node left out is still found), and a signed response is broadcast through all of them.
Every unexpected change is re-checked in the vault's own storage until it is really gone, so a dropped
transaction, a chain reorganisation or a restart in the middle cannot leave it pending. State is saved
after every step.

Alerts go to the console and a log file and, when configured, to Telegram and to a webhook (the
customer's own system). They are delivered by a background thread: a slow or broken channel never
delays a cancel or a panic.

Usage:
    python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json [--once] [--dry-run]
    python watchtower/epk_watchtower.py --config ... --test-alert          # send one test alert, exit
    python watchtower/epk_watchtower.py --config ... --telegram-chat-id    # show chats that wrote to the bot
    python watchtower/epk_watchtower.py --config ... --health              # exit 0 if a running one is fresh

Needs Python 3.8+ and nothing else (Foundry's `cast` only to open an encrypted keystore).
The guardian key is best kept in an encrypted Foundry keystore (`guardianKeystore` in the config). The
key or the keystore password, the Telegram bot token and the webhook secret are read from environment
variables or the local, git-ignored .env file; they are never printed, written, or put on a command line.
"""
import functools
import hashlib
import hmac
import http.client
import json
import os
import queue
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

VERSION = "epk-watchtower/1.2"

# ---------------------------------------------------------------------------------------------
# Keccak-256 in pure Python (kept in this file so the Watchtower can be copied alone to a server)
# ---------------------------------------------------------------------------------------------
_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def _rol(v, n):
    return ((v << n) | (v >> (64 - n))) & _M


def _keccak_f(s):
    for rc in _RC:
        c = [s[x] ^ s[x + 5] ^ s[x + 10] ^ s[x + 15] ^ s[x + 20] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        s = [s[i] ^ d[i % 5] for i in range(25)]
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(s[x + 5 * y], _ROT[x][y])
        s = [b[i] ^ (~b[(i + 1) % 5 + 5 * (i // 5)] & b[(i + 2) % 5 + 5 * (i // 5)]) for i in range(25)]
        s[0] ^= rc
    return s


def keccak(data):
    rate, buf = 136, bytearray(data) + b"\x01"
    buf += b"\x00" * (-len(buf) % rate)
    buf[-1] |= 0x80
    s = [0] * 25
    for off in range(0, len(buf), rate):
        for i in range(rate // 8):
            s[i] ^= int.from_bytes(buf[off + 8 * i:off + 8 * i + 8], "little")
        s = _keccak_f(s)
    return b"".join(s[i].to_bytes(8, "little") for i in range(4))


assert keccak(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"


@functools.lru_cache(maxsize=None)
def selector(sig):
    return "0x" + keccak(sig.encode())[:4].hex()


def topic0(sig):
    return "0x" + keccak(sig.encode()).hex()


def word(v):
    return format(int(v, 16) if isinstance(v, str) else int(v), "064x")


# ---------------------------------------------------------------------------------------------
# What the vault can be asked to change through its timelock (for readable alerts)
# ---------------------------------------------------------------------------------------------
TIMELOCKED = {
    "addDestination(address)": "allow payments to a new address",
    "setAsset(address,uint128,uint32,uint128)": "change a spending limit",
    "untrackAsset(address)": "stop limiting a token",
    "setAdmin(address)": "replace the vault admin",
    "setRecovery(address)": "replace the recovery key",
    "setColdWallet(address)": "CHANGE THE COLD WALLET evacuation sends all funds to",
    "setEvacuator(address)": "change who may evacuate the vault to its cold wallet",
    "setSpender(address,bool)": "allow or forbid a contract that may take tokens within a batch (e.g. an exchange)",
    "setGuardian(address,bool)": "add or remove a guardian",
    "replaceGuardian(address,address)": "replace a guardian",
    "setDelay(uint256)": "change the timelock delay",
    "setCoSigner(address)": "change the co-signer",
    "setSessionManager(address)": "change who opens agent sessions",
    "setEnvelope(uint256,bool,uint48,uint128)": "change an agent envelope",
    "setEnvelopeCall(uint256,address,bytes4,bool)": "allow or forbid an agent call",
    "setEnvelopeBudgetCap(uint256,address,uint128)": "change an agent budget",
    "setEnvelopeGuard(uint256,address)": "change the guard of agent sessions (vault 2.1+)",
    "createPolicy(address,uint48,uint128,address)": "create a policy: a new key that can sign payments",
    "updatePolicy(uint256,address,uint48,uint128,address)": "change a policy: its signing key, expiry, value cap or guard",
    "setPolicyActive(uint256,bool)": "switch a policy on or off",
    "setAgent(uint256,address,bool,uint40)": "allow or forbid an agent",
    "setCall(uint256,address,bytes4,bool)": "allow or forbid a policy call",
    "unpause()": "lift a pause",
    "upgradeToAndCall(address,bytes)": "upgrade the vault's code",
}
TIMELOCKED_RU = {
    "addDestination(address)": "разрешить платежи на новый адрес",
    "setAsset(address,uint128,uint32,uint128)": "изменить лимит расходов",
    "untrackAsset(address)": "снять лимит с токена",
    "setAdmin(address)": "заменить администратора сейфа",
    "setRecovery(address)": "заменить ключ восстановления",
    "setColdWallet(address)": "СМЕНИТЬ ХОЛОДНЫЙ КОШЕЛЁК, куда эвакуация отправляет все средства",
    "setEvacuator(address)": "изменить, кто может эвакуировать сейф на холодный кошелёк",
    "setSpender(address,bool)": "разрешить или запретить контракт, который может списывать токены внутри операции (например, биржу)",
    "setGuardian(address,bool)": "добавить или убрать хранителя",
    "replaceGuardian(address,address)": "заменить хранителя",
    "setDelay(uint256)": "изменить задержку таймлока",
    "setCoSigner(address)": "сменить второго подписанта",
    "setSessionManager(address)": "изменить, кто открывает сессии агентов",
    "setEnvelope(uint256,bool,uint48,uint128)": "изменить рамки агента",
    "setEnvelopeCall(uint256,address,bytes4,bool)": "разрешить или запретить вызов агента",
    "setEnvelopeBudgetCap(uint256,address,uint128)": "изменить бюджет агента",
    "setEnvelopeGuard(uint256,address)": "сменить защиту сессий агентов (сейф 2.1+)",
    "createPolicy(address,uint48,uint128,address)": "создать политику: новый ключ, который может подписывать платежи",
    "updatePolicy(uint256,address,uint48,uint128,address)": "изменить политику: её ключ подписи, срок, предел суммы или защиту",
    "setPolicyActive(uint256,bool)": "включить или выключить политику",
    "setAgent(uint256,address,bool,uint40)": "разрешить или запретить агента",
    "setCall(uint256,address,bytes4,bool)": "разрешить или запретить вызов политики",
    "unpause()": "снять паузу",
    "upgradeToAndCall(address,bytes)": "обновить код сейфа",
}
assert set(TIMELOCKED_RU) == set(TIMELOCKED)
BY_SELECTOR = {selector(sig): (sig, what) for sig, what in TIMELOCKED.items()}

EV = {name: topic0(sig) for name, sig in {
    "OperationScheduled": "OperationScheduled(bytes32,bytes,bytes32,uint64,address)",
    "OperationExecuted": "OperationExecuted(bytes32)",
    "OperationCancelled": "OperationCancelled(bytes32,address)",
    "Paused": "Paused(address)",
    "Unpaused": "Unpaused()",
    "EpochBumped": "EpochBumped(uint64,address)",
    "AdminChanged": "AdminChanged(address,address)",
    "GuardianSet": "GuardianSet(address,bool)",
    "DelaySet": "DelaySet(uint256)",
    "DestinationSet": "DestinationSet(address,bool)",
    "Evacuated": "Evacuated(address,uint256,address,address)",
    "ColdWalletSet": "ColdWalletSet(address)",
    "EvacuatorSet": "EvacuatorSet(address)",
    "SpenderSet": "SpenderSet(address,bool)",
    "RecoverySet": "RecoverySet(address)",
    "CoSignerSet": "CoSignerSet(address)",
    "SessionManagerSet": "SessionManagerSet(address)",
    "Upgraded": "Upgraded(address)",
}.items()}
EV_NAME = {v: k for k, v in EV.items()}
# What one stolen key can produce by the thousand for a few dollars, because it takes effect at once. All others need a
# change of their own on the timelock, so no block holds many of them.
CHEAP = ("DestinationSet", "SpenderSet", "Paused", "EpochBumped", "SessionManagerSet", "EvacuatorSet")
SCARCE = tuple(k for k in EV if k not in CHEAP)


def describe_call(data, lang="en"):
    """Human-readable description of the call an operation would make."""
    sel = data[:10].lower()
    if sel not in BY_SELECTOR:
        return f"{'неизвестный вызов' if lang == 'ru' else 'unknown call'} {sel}"
    sig, what = BY_SELECTOR[sel]
    if lang == "ru":
        what = TIMELOCKED_RU[sig]
    types = [t for t in sig[sig.index("(") + 1:-1].split(",") if t]
    args = []
    for i, t in enumerate(types):
        w_ = data[10 + 64 * i:74 + 64 * i]
        if t == "address":
            args.append("0x" + w_[-40:])
        elif t == "bool":
            args.append(str(int(w_ or "0", 16) != 0))
        elif t == "bytes4":
            args.append("0x" + w_[:8])
        elif t == "bytes":
            args.append("…")
        else:
            args.append(str(int(w_ or "0", 16)))
    return f"{what}: {sig.split('(')[0]}({', '.join(args)})"


_IDS = {}


def operation_id(data_hex, salt_hex):
    """Same as EPKVault.hashOperation: keccak256(abi.encode(bytes data, bytes32 salt)). Our Keccak is slow and three nodes
    report the same changes, so what was hashed once is remembered (by a fast hash, not by its content)."""
    short = hashlib.sha256(f"{data_hex}:{salt_hex}".lower().encode()).digest()
    if short not in _IDS:
        if len(_IDS) > 20_000:
            _IDS.clear()
        _IDS[short] = _operation_id(data_hex, salt_hex)
    return _IDS[short]


def _operation_id(data_hex, salt_hex):
    data = bytes.fromhex(data_hex[2:])
    enc = bytes.fromhex(word(64) + word(salt_hex)) + len(data).to_bytes(32, "big") + data + b"\x00" * (-len(data) % 32)
    return "0x" + keccak(enc).hex()


def upgrade_data(new_impl):
    """Same as EPKVault.upgradeOperationData: upgradeToAndCall(newImpl, migrate())."""
    return (selector("upgradeToAndCall(address,bytes)") + word(new_impl) + word(64) + word(4)
            + selector("migrate()")[2:].ljust(64, "0"))


def salt_of(s):
    return s if s.startswith("0x") else "0x" + keccak(s.encode()).hex()


def expected_ids(entries):
    """Operation ids the owner approved in advance: {id: label}."""
    out = {}
    for e in entries:
        if "id" in e:
            op_id = e["id"]
        else:
            op_id = operation_id(upgrade_data(e["upgradeTo"]) if "upgradeTo" in e else e["data"], salt_of(e["salt"]))
        out[op_id.lower()] = e.get("label") or (f"upgrade to {e['upgradeTo']}" if "upgradeTo" in e else op_id)
    return out


# ---------------------------------------------------------------------------------------------
# Alert texts in several languages. Each customer picks the language per channel ("en", "ru" or
# "en+ru"); a new language is one more column here plus its line in LEVEL_NAMES / LABELS.
# ---------------------------------------------------------------------------------------------
LANGS = ("en", "ru")
LEVEL_NAMES = {"en": {"info": "INFO", "warning": "WARNING", "critical": "CRITICAL"},
               "ru": {"info": "ИНФО", "warning": "ВНИМАНИЕ", "critical": "КРИТИЧНО"}}
LABELS = {"en": {"vault": "Vault", "chain": "chain"}, "ru": {"vault": "Сейф", "chain": "сеть"}}
MESSAGES = {
    "expected_scheduled": {"en": "expected change scheduled ({label}): {what}; ready {when}",
                           "ru": "запланировано заранее одобренное изменение ({label}): {what}; вступит в силу {when}"},
    "expected_again": {"en": "change {id} was approved once and has ALREADY been carried out, so it is not approved any more. If it is yours, "
                             "schedule it with a new salt and put that into `expected`",
                       "ru": "изменение {id} было одобрено один раз и УЖЕ выполнено, поэтому больше не одобрено. Если оно ваше, запланируйте "
                             "его с новой солью и впишите её в `expected`"},
    "unexpected_scheduled": {"en": "UNEXPECTED change scheduled by {by}: {what}; would take effect {when} — cancelling {id}",
                             "ru": "НЕОЖИДАННОЕ изменение запланировал {by}: {what}; вступило бы в силу {when} — отменяю {id}"},
    "guardian_removal": {"en": "GUARDIAN REMOVAL of {guardian}: that guardian cannot veto its own removal (and a panic does "
                               "not stop it) — ANOTHER guardian or the owner must cancel {id} before {when}",
                         "ru": "УДАЛЕНИЕ ХРАНИТЕЛЯ {guardian}: этот хранитель не может отменить собственное удаление (и паника "
                               "его не останавливает) — ДРУГОЙ хранитель или владелец должен отменить {id} до {when}"},
    "own_removal": {"en": "THIS GUARDIAN ({guardian}) IS BEING REMOVED, and the vault does not let it cancel that: ANOTHER guardian or the "
                          "owner must cancel {id} before {when}",
                    "ru": "УДАЛЯЮТ ЭТОГО ХРАНИТЕЛЯ ({guardian}), и отменить это сам он не может: ДРУГОЙ хранитель или владелец должен "
                          "отменить {id} до {when}"},
    "one_node_says": {"en": "only {node} says so, no other node confirms it: {what}",
                      "ru": "так говорит только {node}, ни один другой узел не подтверждает: {what}"},
    "reason_unread": {"en": "a block holds more changes than any node can list", "ru": "в блоке больше изменений, чем может перечислить любой узел"},
    "cold_wallet_change": {"en": "COLD WALLET CHANGE: if it went through, an evacuation would send every tracked asset to the "
                                 "new address — a guardian or the owner must make sure {id} is cancelled before {when}",
                           "ru": "СМЕНА ХОЛОДНОГО КОШЕЛЬКА: если она пройдёт, эвакуация отправит все отслеживаемые активы на "
                                 "новый адрес — хранитель или владелец должен убедиться, что {id} отменено до {when}"},
    "recovery_replacement": {"en": "RECOVERY KEY REPLACEMENT: the recovery key cannot veto it — a guardian or "
                                   "the owner must cancel {id} before {when}",
                             "ru": "ЗАМЕНА КЛЮЧА ВОССТАНОВЛЕНИЯ: ключ восстановления не может её "
                                   "отменить — хранитель или владелец должен отменить {id} до {when}"},
    "expected_executed": {"en": "expected change executed ({label})", "ru": "одобренное изменение выполнено ({label})"},
    "unapproved_executed": {"en": "a change that was NOT approved got executed: {id}",
                            "ru": "выполнено НЕОДОБРЕННОЕ изменение: {id}"},
    "cancelled_by": {"en": "change {id} cancelled by {by}", "ru": "изменение {id} отменил {by}"},
    "paused_by": {"en": "vault PAUSED by {by}", "ru": "сейф ПОСТАВЛЕН НА ПАУЗУ, кем: {by}"},
    "unpaused": {"en": "vault unpaused", "ru": "пауза сейфа снята"},
    "epoch_bumped": {"en": "all policies and sessions revoked, and the pending changes a panic ends (epoch bumped)",
                     "ru": "отозваны все политики и сессии и те ожидающие изменения, которые отменяет паника (новая эпоха)"},
    "admin_changed": {"en": "vault admin changed to {admin}", "ru": "администратор сейфа сменён на {admin}"},
    "setting_changed": {"en": "vault setting changed: {kind}", "ru": "изменена настройка сейфа: {kind}"},
    "already_gone": {"en": "change {id} is already gone: another guardian or the owner was faster",
                     "ru": "изменения {id} уже нет: другой хранитель или владелец успел раньше"},
    "cancel_failed_panicked": {"en": "cancel of {id} failed; vault already panicked",
                               "ru": "отменить {id} не удалось; паника в сейфе уже нажата"},
    "cancel_failed_again": {"en": "cancel of {id} FAILED — trying again: another guardian or the owner should cancel it too",
                            "ru": "отменить {id} НЕ УДАЛОСЬ — пробую ещё: пусть его отменит и другой хранитель или владелец"},
    "cancel_failed": {"en": "cancel of {id} FAILED — pressing panic", "ru": "отменить {id} НЕ УДАЛОСЬ — нажимаю панику"},
    "reason_burst": {"en": "{n} unexpected changes within an hour", "ru": "{n} неожиданных изменения(й) за час"},
    "reason_unapproved": {"en": "an unapproved change was executed", "ru": "выполнено неодобренное изменение"},
    "reason_own_removal": {"en": "somebody is removing this guardian", "ru": "кто-то удаляет этого хранителя"},
    "unconfirmed": {"en": "only one node reports that change {id} was executed; no other one confirms it — no panic, please look",
                    "ru": "только один узел сообщает, что изменение {id} выполнено, остальные не подтверждают — паники нет, проверьте"},
    "reason_retry": {"en": "the earlier panic did not go through", "ru": "прошлая паника не прошла"},
    "reason_cancel_failed": {"en": "could not cancel {id}", "ru": "не удалось отменить {id}"},
    "dry_run": {"en": "dry run: would send {call}", "ru": "пробный режим: отправил бы {call}"},
    "no_key": {"en": "no guardian key ({env}) — cannot send {sig}", "ru": "нет ключа хранителя ({env}) — не могу отправить {sig}"},
    "not_sent": {"en": "{sig} not sent: {err}", "ru": "{sig} не отправлено: {err}"},
    "stopped": {"en": "STOPPED: unexpected change {id} cancelled{tx}", "ru": "ОСТАНОВЛЕНО: неожиданное изменение {id} отменено{tx}"},
    "panic": {"en": "PANIC ({reason}): {result}", "ru": "ПАНИКА ({reason}): {result}"},
    "panic_ok": {"en": "tx {tx}", "ru": "tx {tx}"},
    "panic_failed": {"en": "FAILED — call the owner", "ru": "НЕ УДАЛАСЬ — звоните владельцу"},
    "watching": {"en": "watching vault {vault} on chain {chain}; guardian {guardian} ({confirmed}); {n} approved change(s); {mode}",
                 "ru": "слежу за сейфом {vault} в сети {chain}; хранитель {guardian} ({confirmed}); одобренных изменений: {n}; {mode}"},
    "guardian_ok": {"en": "confirmed by the vault", "ru": "подтверждён сейфом"},
    "guardian_bad": {"en": "NOT a guardian of this vault", "ru": "НЕ хранитель этого сейфа"},
    "mode_dry": {"en": "DRY RUN", "ru": "ПРОБНЫЙ РЕЖИМ"},
    "mode_live": {"en": "live", "ru": "боевой режим"},
    "node_switched": {"en": "node {old} failed ({err}); reading through {new}",
                      "ru": "узел {old} не отвечает как надо ({err}); читаю через {new}"},
    "still_pending": {"en": "unexpected change {id} is STILL pending — cancelling it again",
                      "ru": "неожиданное изменение {id} ВСЁ ЕЩЁ ожидает — отменяю ещё раз"},
    "panic_dropped": {"en": "the change behind the failed panic is gone: no panic needed any more",
                      "ru": "изменения, из-за которого не прошла паника, больше нет: паника уже не нужна"},
    "panic_lost": {"en": "the vault is NOT paused although the panic was sent — pressing it again",
                   "ru": "сейф НЕ на паузе, хотя паника была отправлена — нажимаю ещё раз"},
    "panic_once": {"en": "only one node says that the panic was mined: pressing it again. Please look at the vault yourself",
                   "ru": "о том, что паника прошла, говорит только один узел: нажимаю ещё раз. Посмотрите на сейф и сами"},
    "node_dead": {"en": "node {node} has given no usable answer for {minutes} minutes: {left} of {n} nodes are left. With fewer than three, one "
                        "node that lies can no longer be outvoted",
                  "ru": "узел {node} уже {minutes} мин не отвечает как надо: осталось узлов {left} из {n}. Если их меньше трёх, один лживый узел "
                        "уже не переголосовать"},
    "unclear": {"en": "the nodes do not agree whether {id} is still waiting — looking again in a moment",
                "ru": "узлы расходятся, ждёт ли ещё {id} — сейчас проверю снова"},
    "more_events": {"en": "and {n} more events at the same moment: somebody is flooding the vault with changes",
                    "ru": "и ещё {n} событий в тот же момент: кто-то заваливает сейф изменениями"},
    "unread_block": {"en": "block {block} holds more changes of this vault than any node can list: somebody may be hiding one there. If the "
                           "owner did not do this, press panic",
                     "ru": "в блоке {block} столько изменений этого сейфа, что ни один узел не может их перечислить: там могут прятать "
                           "опасное. Если это делал не владелец, нажмите панику"},
    "mined_once": {"en": "the cancel of {id} went through according to one node only; asking the others",
                   "ru": "отмену {id} подтверждает пока только один узел; спрашиваю остальные"},
    "flooded": {"en": "somebody is flooding the vault with small events, too many for {node} to list. Changes on the timelock "
                      "are still watched; other alerts may be missing. An admin or guardian key may be stolen",
                "ru": "кто-то заваливает сейф мелкими событиями, узел {node} не может их перечислить. За изменениями с задержкой "
                      "слежу дальше, других тревог может не хватать. Возможно, украден ключ администратора или хранителя"},
    "queue_full": {"en": "{node} alone reports more than {n} events at once: changes are dealt with in turn, small events are not told "
                         "one by one. An admin key may be stolen, or this node invents them",
                   "ru": "только узел {node} сообщает больше {n} событий сразу: изменения разбираю по очереди, о мелочах по одной не "
                         "пишу. Возможно, украден ключ администратора, или узел их выдумывает"},
    "node_lies": {"en": "node {node} keeps reporting events that no other node knows: it is not believed on its own for an hour",
                  "ru": "узел {node} раз за разом сообщает о событиях, которых не знает ни один другой: час не верю ему на слово"},
    "hung": {"en": "no progress for {seconds} s: ending this process so that it is started afresh",
             "ru": "нет движения уже {seconds} с: завершаю процесс, чтобы его запустили заново"},
    "no_cross_check": {"en": "no other node could confirm the recent events: only {node} is being trusted",
                       "ru": "ни один другой узел не смог подтвердить последние события: доверяю только {node}"},
    "looked_back": {"en": "older changes checked back to block {block}: nothing unapproved is waiting that is not in an alert above",
                    "ru": "старые изменения проверены до блока {block}: неодобренных, о которых не было тревоги, не ждёт"},
    "looked_back_alone": {"en": "older changes checked back to block {block}, but through {node} only: no other node could be read that far",
                          "ru": "старые изменения проверены до блока {block}, но только через {node}: другие узлы так далеко не читаются"},
    "chain_stale": {"en": "the newest block on every node is {age} s old: the chain stands still, or this computer's clock is "
                          "wrong. Still watching",
                    "ru": "самому новому блоку на всех узлах уже {age} с: сеть стоит или на этом компьютере неверные часы. "
                          "Слежу дальше"},
    "clock_behind": {"en": "this computer's clock is {age} s behind the chain: set it right. Still watching",
                     "ru": "часы этого компьютера отстают от сети на {age} с: поправьте их. Слежу дальше"},
    "not_saved": {"en": "cannot write the state file ({err}), is the disk full? Still watching, but after a restart it would not know "
                        "what it has done",
                  "ru": "не могу записать файл состояния ({err}), не кончилось ли место на диске? Слежу дальше, но после перезапуска не "
                        "буду знать, что уже сделано"},
    "panic_unsure": {"en": "too few nodes can say whether the changes behind the panic are still waiting: no panic yet, I go on cancelling",
                     "ru": "слишком мало узлов могут сказать, ждут ли ещё изменения, из-за которых нужна паника: паники пока нет, отменяю дальше"},
    "low_gas": {"en": "the guardian {guardian} has {balance} left for gas, below {minimum}: top it up, or it will not be able "
                      "to cancel a change",
                "ru": "у хранителя {guardian} осталось {balance} на комиссии, меньше {minimum}: пополните, иначе он не сможет "
                      "отменить изменение"},
    "gas_ok": {"en": "the guardian {guardian} has gas again: {balance}", "ru": "у хранителя {guardian} снова есть деньги на комиссии: {balance}"},
    "not_guardian": {"en": "{guardian} is no longer a guardian of this vault: this Watchtower can only alert, not cancel",
                     "ru": "{guardian} больше не хранитель этого сейфа: этот Watchtower может только предупреждать, но не отменять"},
    "state_reset": {"en": "the state file was unreadable and was set aside as {file}; starting afresh, older changes are checked too",
                    "ru": "файл состояния не читается и отложен как {file}; начинаю заново, старые изменения тоже проверю"},
    "evacuated": {"en": "EVACUATED: {amount} of {token} sent to the cold wallet {to} by {by}",
                  "ru": "ЭВАКУАЦИЯ: {amount} токена {token} отправлено на холодный кошелёк {to}, запустил {by}"},
    "chain_back": {"en": "reading the chain again after {n} failed attempts",
                   "ru": "снова читаю блокчейн после {n} неудачных попыток"},
    "chain_down": {"en": "cannot read the chain ({n} failed attempts in a row): {err} — the vault is NOT being watched",
                   "ru": "не могу прочитать блокчейн ({n} неудачных попыток подряд): {err} — сейф НЕ под наблюдением"},
    "heartbeat": {"en": "still watching; last block {block}; {n} unexpected change(s) cancelled so far",
                  "ru": "на посту; последний блок {block}; отменено неожиданных изменений: {n}"},
    "operator_stop": {"en": "Watchtower stopped by the operator — the vault is NOT being watched",
                      "ru": "Watchtower остановлен оператором — сейф НЕ под наблюдением"},
    "test_alert": {"en": "test alert: if you can read this, the Watchtower can reach you",
                   "ru": "пробная тревога: если вы это читаете, Watchtower может до вас достучаться"},
}
assert all(set(v) == set(LANGS) for v in MESSAGES.values())
# what a person must see first, however much else there is to say
URGENT = ("own_removal", "guardian_removal", "cold_wallet_change", "recovery_replacement", "panic", "cancel_failed", "cancel_failed_again",
          "chain_down", "unread_block")  # a deadline is running
LOUD = ("admin_changed", "evacuated", "unapproved_executed", "low_gas", "not_guardian", "unexpected_scheduled", "expected_again")


def render(lang, key, params):
    out = {}
    for k, v in params.items():
        if isinstance(v, Msg):
            v = text_in(v, lang)
        elif isinstance(v, dict) and "en" in v:
            v = v.get(lang, v["en"])
        out[k] = v
    return MESSAGES[key].get(lang, MESSAGES[key]["en"]).format(**out)


class Msg(str):
    """An alert text: behaves as its English string, and can be rendered in any language in LANGS."""

    def __new__(cls, key, **params):
        s = str.__new__(cls, render("en", key, params))
        s.key, s.params = key, params
        return s


def text_in(msg, lang):
    return render(lang, msg.key, msg.params) if isinstance(msg, Msg) else str(msg)


def languages(spec):
    """"en" | "ru" | "en+ru" -> ["en", "ru"]; unknown parts are ignored, English is the fallback."""
    out = [p for p in str(spec or "en").lower().replace(",", "+").split("+") if p in LANGS]
    return out or ["en"]


def described(data):
    return {lang: describe_call(data, lang) for lang in LANGS}


# ---------------------------------------------------------------------------------------------
# The decision: pure function, unit-tested in test_watchtower.py
# ---------------------------------------------------------------------------------------------
LONG = 512  # bytes of call data: no function of the vault takes more than 196. What is behind them the vault ignores


def decode_scheduled(log):
    """`long`: somebody has put junk behind the call, to keep us busy. It is not hashed, so only the vault (or two nodes that say the
    same) can tell whether such a call belongs to its id."""
    d = log["data"][2:]
    size = int(d[192:256], 16)
    return {"id": log["topics"][1].lower(), "by": "0x" + log["topics"][2][-40:], "data": "0x" + d[256:256 + 2 * (196 if size > LONG else size)],
            "salt": "0x" + d[64:128], "readyAt": int(d[128:192], 16), "long": size > LONG}


def shortened(data):
    """The data of an event without what nobody reads."""
    return data[:2 + 256 + 2 * LONG]


def decide(log, expected, state, now, policy, me=None, ready=None, handover=False, own=None):
    """Return a list of actions for one vault event.

    actions: ("alert", level, text) | ("cancel", op_id) | ("panic", reason, ops); `ops`: the changes that are the
    reason (it is dropped when nothing is waiting any more), None = something that has already happened
    state:   {"unexpected": [[unix time, op_id]], "panicked": bool, "seen": {op_id: "expected"|"unexpected"}}
    now:     when the change was scheduled (unix time); me: this Watchtower's own guardian address
    handover: it is the recovery key's new admin (`recoverAdmin`), not a new admin scheduled with the admin key
    own: it removes this very guardian (True / False: the vault says so, or the call where the nodes are divided; None: it has not
    said, go by the call)
    """
    kind = EV_NAME.get(log["topics"][0])
    acts = []
    if kind == "OperationScheduled":
        op = decode_scheduled(log)
        when = moment(ready or op["readyAt"])  # `ready`: what the vault itself says
        what = described(op["data"])
        if op["id"] in expected:
            state["seen"][op["id"]] = "expected"
            acts.append(("alert", "info", Msg("expected_scheduled", label=expected[op["id"]], what=what, when=when)))
            return acts
        state["seen"][op["id"]] = "unexpected"
        acts.append(("alert", "critical", Msg("unexpected_scheduled", by=op["by"], what=what, when=when, id=op["id"])))
        if op["id"] in state.get("used", ()):
            acts.append(("alert", "warning", Msg("expected_again", id=op["id"])))
        removed = removed_guardian(op["data"])
        if own is None:
            own = bool(removed and me and int(removed, 16) == int(me, 16) and not op["long"])
        if own:
            acts.append(("alert", "critical", Msg("own_removal", guardian=me, id=op["id"], when=when)))
        elif removed:
            acts.append(("alert", "critical", Msg("guardian_removal", guardian=removed, id=op["id"], when=when)))
        if op["data"][:10].lower() == selector("setColdWallet(address)"):
            acts.append(("alert", "critical", Msg("cold_wallet_change", id=op["id"], when=when)))
        if op["data"][:10].lower() == selector("setRecovery(address)"):
            acts.append(("alert", "critical", Msg("recovery_replacement", id=op["id"], when=when)))
        if own:
            # the vault never lets a guardian cancel its own removal: do not waste time and gas on trying. Stop the
            # vault once (whoever does this holds the admin key) and call for the others.
            if not state["panicked"]:
                acts.append(("panic", Msg("reason_own_removal"), [op["id"]]))
            return acts
        if handover:
            # a panic would not stop `recoverAdmin`, but it would end the replacement of the recovery key. Three of these in a
            # row must not let a thief use this Watchtower to keep a stolen recovery key in place.
            acts.append(("cancel", op["id"]))
            return acts
        state["unexpected"] = state["unexpected"][-50:] + [[now, op["id"]]]
        burst = [k for t, k in state["unexpected"] if abs(now - t) < 3600]
        acts.append(("cancel", op["id"]))
        if len(burst) >= policy.get("panicAfterUnexpectedPerHour", 3):
            # one panic ends the whole wave; the count starts again, so the next wave gets its own
            acts.append(("panic", Msg("reason_burst", n=len(burst)), burst))
            state["unexpected"] = []
    elif kind == "OperationExecuted":
        op_id = log["topics"][1].lower()
        if op_id in expected or state["seen"].get(op_id) == "expected":
            acts.append(("alert", "info", Msg("expected_executed", label=expected.get(op_id, op_id))))
        else:
            acts.append(("alert", "critical", Msg("unapproved_executed", id=op_id)))
            acts.append(("panic", Msg("reason_unapproved"), None))
    elif kind == "OperationCancelled":
        acts.append(("alert", "info", Msg("cancelled_by", id=log["topics"][1], by="0x" + log["topics"][2][-40:])))
    elif kind == "Paused":
        acts.append(("alert", "warning", Msg("paused_by", by="0x" + log["topics"][1][-40:])))
    elif kind == "Unpaused":
        state["panicked"] = False  # the owner resumed the vault: a new attack may need a new panic
        acts.append(("alert", "warning", Msg("unpaused")))
    elif kind == "EpochBumped":
        acts.append(("alert", "warning", Msg("epoch_bumped")))
    elif kind == "AdminChanged":
        acts.append(("alert", "critical", Msg("admin_changed", admin="0x" + log["topics"][2][-40:])))
    elif kind == "Evacuated":
        acts.append(("alert", "critical", Msg("evacuated", token="0x" + log["topics"][1][-40:], amount=int(log["data"][2:66], 16),
                                              to="0x" + log["topics"][2][-40:], by="0x" + log["topics"][3][-40:])))
    elif kind in ("GuardianSet", "DelaySet", "DestinationSet", "SpenderSet", "ColdWalletSet", "EvacuatorSet", "RecoverySet", "CoSignerSet",
                  "SessionManagerSet", "Upgraded"):
        acts.append(("alert", "warning", Msg("setting_changed", kind=kind)))
    return acts


def moment(when):
    """A time as text. The time in an event is only what a node says: it may be nonsense, and the alert must go out all the same."""
    try:
        return datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, OverflowError, OSError):
        return "?"


def removed_guardian(data):
    """The guardian an operation would remove (setGuardian(g, false) / replaceGuardian(g, _)), else None."""
    sel, args = data[:10].lower(), data[10:]
    if len(args) < 128:
        return None
    if sel == selector("replaceGuardian(address,address)") or (
            sel == selector("setGuardian(address,bool)") and int(args[64:128], 16) == 0):
        return "0x" + args[24:64]
    return None


def new_admin(data):
    return data[:10].lower() == selector("setAdmin(address)")


def survives_panic(log):
    """Changes a panic does not end: removing or replacing a guardian, and the recovery key's new admin."""
    data = decode_scheduled(log)["data"]
    return bool(removed_guardian(data)) or new_admin(data)


def after_failed_cancel(op_id, state):
    """A cancel that did not go through is itself an emergency: one panic for each such change (not for a new admin: see decide)."""
    if state.get("open", {}).get(op_id, {}).get("handover"):
        return [("alert", "critical", Msg("cancel_failed_again", id=op_id))]
    if state.get("open", {}).get(op_id, {}).get("panicked"):
        return [("alert", "critical", Msg("cancel_failed_panicked", id=op_id))]
    return [("alert", "critical", Msg("cancel_failed", id=op_id)), ("panic", Msg("reason_cancel_failed", id=op_id), [op_id])]


# ---------------------------------------------------------------------------------------------
# Plumbing: node, signing, alerts, state
# ---------------------------------------------------------------------------------------------
def say(text):
    """A line on the console. A console nobody reads any more (closed pipe, full disk) must not stop a cancel."""
    try:
        print(text, flush=True)
    except (OSError, ValueError):
        pass


class NodeRefused(RuntimeError):
    """The node answered with the chain's own "no" (a revert)."""


def within(seconds, what):
    """what(), given up after that many seconds in total (a socket's own timeout starts again with every byte)."""
    box = []

    def work():
        try:
            box.append((what(), None))
        except Exception as e:  # noqa: BLE001 - handed to the caller
            box.append((None, e))
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(seconds)
    if not box:
        raise OSError("node error: the answer took too long")
    if box[0][1] is not None:
        raise box[0][1]
    return box[0][0]


MOST_BYTES = 8 * 1024 * 1024  # of one answer; a larger one is refused, and a smaller block range is asked for
BLOCK_BYTES = 32 * 1024 * 1024  # of an answer about a single block: more than a block's gas can fill


class Line:
    """The connection of one request. `cut` ends it from another thread, also while it is still being made: a node that
    answers drop by drop, or connects late, must not keep a thread and a connection."""
    tls = None  # one for all requests: making it takes longer than a request

    def __init__(self):
        self.lock, self.handles, self.over = threading.Lock(), [], False

    def connect(self, *args, **kw):
        sock = socket.create_connection(*args, **kw)
        with self.lock:
            if not self.over:
                self.handles.append(sock.dup())  # a handle of its own: TLS takes the first one over
                return sock
        sock.close()
        raise OSError("node error: the answer took too long")

    def cut(self):
        with self.lock:
            self.over, handles, self.handles = True, self.handles, []
        for h in handles:
            try:
                h.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # closed already
            h.close()

    def opener(self):
        line = self
        Line.tls = Line.tls or ssl.create_default_context()

        def ours(kind):
            class Ours(kind):
                def __init__(self, *a, **kw):
                    super().__init__(*a, **kw)
                    self._create_connection = line.connect
            return Ours

        class Http(urllib.request.HTTPHandler):
            def http_open(self, req):
                return self.do_open(ours(http.client.HTTPConnection), req)

        class Https(urllib.request.HTTPSHandler):
            def https_open(self, req):
                return self.do_open(ours(http.client.HTTPSConnection), req, context=Line.tls)

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_):
                return None  # a node that sends us elsewhere is an error
        return urllib.request.build_opener(Http, Https(context=Line.tls), Stay)


def post(url, question, timeout, most=MOST_BYTES):
    req = urllib.request.Request(url, json.dumps(question).encode(), {"Content-Type": "application/json", "User-Agent": VERSION})
    line = Line()

    def fetch():
        with line.opener().open(req, timeout=timeout) as answer:
            text = answer.read(most + 1)
        if len(text) > most:
            raise OSError("node error: the answer is too large")
        return text
    try:
        return json.loads(within(timeout, fetch))
    finally:
        line.cut()


class ItemError(OSError):
    """One of several questions in a request failed: the others may be fine, so the number of questions is not the reason."""


class TooMany(OSError):
    """The node asks for fewer requests."""
    code = 429


def result_of(out, error=OSError):
    if out.get("error"):
        e = out["error"] if isinstance(out["error"], dict) else {"message": str(out["error"])}
        text = str(e.get("message", e))
        if e.get("code") == 3 or "revert" in text.lower():
            raise NodeRefused(text)
        if re.search(r"rate.?limit|too many requests|per (second|minute|hour|day)|daily|monthly|quota|throttl|capacity|compute units|credits|\bcu\b|upgrade|"
                     r"\b(requests?|rps|usage|plan|tier|account)\b.{0,30}\blimit|\blimit\b.{0,30}\b(requests?|rps|usage|plan|tier|account)\b",
                     text.lower()) and not re.search("results|range|blocks|logs|size", text.lower()):
            raise TooMany(f"node error: {text}")
        raise error(f"node error: {text}")  # missing data, range too large, ...
    return out["result"]


def rpc(url, method, *params, timeout=10):
    one_block = method == "eth_getBlockReceipts" or (method == "eth_getLogs" and params[0]["fromBlock"] == params[0]["toBlock"])
    return result_of(post(url, {"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}, 3 * timeout if one_block else timeout,
                          BLOCK_BYTES if one_block else MOST_BYTES))


def rpc_many(url, calls, timeout=10):
    """Several questions [(method, params), ...] in one request; the answers in the same order."""
    out = post(url, [{"jsonrpc": "2.0", "id": k, "method": m, "params": list(ps)} for k, (m, ps) in enumerate(calls)], timeout)
    if not isinstance(out, list):
        raise OSError("node error: does not answer several questions at once")
    by = {x.get("id"): x for x in out}
    return [result_of(by[k], ItemError) for k in range(len(calls))]


rpc.many = rpc_many


def num(x, most=256):
    """A hexadecimal answer as a number of at most `most` bits; anything else is a broken answer, so another node is asked."""
    if not isinstance(x, str) or not re.fullmatch("0x[0-9a-fA-F]{1,64}", x) or int(x, 16) >> most:
        raise ValueError("node error: not a number")
    return int(x, 16)


def small(x):
    """A block number, a time, a transaction number or a place in a block."""
    return num(x, 48)


def host_of(url):
    """Name a node in alerts without its path or query: those may hold an API key."""
    try:
        return urllib.parse.urlsplit(url).hostname or "node"
    except ValueError:
        return "node"


class Nodes:
    """Several RPC nodes behind one door. One of them may be broken or lie, so nothing counts as a fact before two of them say
    it (`enough`). A node that has not given a good answer for ten minutes no longer counts. Single questions go to the
    current node and move on to the next one when it fails. A node that says "too many requests" is not gone."""

    def __init__(self, urls, chain_id, max_age=120, max_lag=120, call=rpc, on_switch=None, clock=time.time, dead_after=600):
        for k, u in enumerate(urls):
            if not re.match(r"https?://[^/\s@]+", str(u)) or host_of(u) == "node":
                raise ValueError(f"rpcs[{k}] is not an http(s) address")  # without repeating it: it may hold a key
        if not urls:
            raise ValueError("no RPC node in the config")
        self.urls, self.chain_id, self.raw, self.clock = list(urls), chain_id, call, clock
        self.max_age, self.max_lag, self.dead_after = max_age, max_lag, dead_after
        self.on_switch = on_switch or (lambda old, new, err: None)
        self.i, self.checked, self.all_stale, self.next_compare = 0, set(), 0, 0.0
        self.time = 0        # timestamp of the newest block
        self.bad = set()     # nodes that failed, or stood still, when all of them were compared last: nobody waits for them
        self.silent = set()  # those of them that did not answer at all
        self.moved = {}      # url -> (newest block, since when it is that one)
        self.split = False   # the nodes disagree about where the chain is
        self.clock_behind = 0  # so many seconds this computer's clock is behind the chain
        self.heads = {}      # url -> newest block, from the last comparison
        self.heard = {}      # url -> when it gave a good answer last
        self.useful = {}     # url -> when its newest block could be used last
        self.agreed = 0      # so many nodes that are up to date are where the head is, by the last comparison
        self.batch = {}      # url -> (how many questions it takes in one request, until when that is remembered)
        self.born, self.over_since = time.monotonic(), None  # over_since: since when every number has been too high

    @property
    def current(self):
        return self.urls[self.i]

    @property
    def enough(self):
        """So many nodes must say the same before it is a fact. A node counts as long as it answers and its chain moves (or
        nobody's does)."""
        now = time.monotonic()
        moving = {u: now - self.moved.get(u, (0, self.born))[1] < self.dead_after for u in self.urls}
        alive = sum(now - self.heard.get(u, self.born) < self.dead_after and (moving[u] or not any(moving.values())) for u in self.urls)
        return min(2, max(1, alive))

    def why(self, e):
        """What went wrong, without anything of the addresses (they may hold keys or passwords)."""
        text = failure_reason(e)
        for u in self.urls:
            p = urllib.parse.urlsplit(u)
            secrets = [u, u.split("://", 1)[-1], p.password, p.username, p.query] + p.path.split("/") + [
                v for _, v in urllib.parse.parse_qsl(p.query)]
            for part in sorted((x for x in secrets if x and len(x) > 5), key=len, reverse=True):
                text = text.replace(part, "…")
        return text

    def check_chain(self, url):
        if url not in self.checked:
            cid = num(self.raw(url, "eth_chainId"))
            if cid != self.chain_id:
                raise OSError(f"wrong chain {cid}")
            self.checked.add(url)

    def ask(self, url, method, *params, parse=None):
        """One node, after making sure once that it is on the right chain."""
        self.check_chain(url)
        out = self.raw(url, method, *params)
        return parse(out) if parse else out

    def ask_many(self, url, calls):
        """The answers of one node to several questions [(method, params), ...], in as few requests as it accepts."""
        self.check_chain(url)
        many, out = getattr(self.raw, "many", None), []
        while many and len(out) < len(calls):
            size, until = self.batch.get(url, (128, 0))
            if size < 2:
                if time.monotonic() < until:
                    break
                size = 128  # some time has passed: perhaps it takes several at once again
            try:
                out += many(url, calls[len(out):len(out) + size])
            except NodeRefused:
                raise
            except Exception as e:  # noqa: BLE001 - too many at once for this node, or it takes only one at a time
                if getattr(e, "code", None) == 429 or re.search("not found|missing|unknown block|pruned|not available", str(e).lower()) or (
                        isinstance(e, ItemError) and not re.search("batch|limit|too many", str(e).lower())):
                    raise  # too many requests: smaller ones would only be more of them; or it does not know the answer
                size = min(size, len(calls) - len(out)) // 3
                self.batch[url] = size, time.monotonic() + 600
        if len(out) == len(calls):
            return out
        calls = calls[len(out):]
        if len(calls) <= 8:
            return out + [self.raw(url, m, *ps) for m, ps in calls]
        rest, trouble = [None] * len(calls), []

        def work(k):
            try:
                for j in range(k, len(calls), 8):
                    if trouble:
                        return
                    rest[j] = self.raw(url, calls[j][0], *calls[j][1])
            except Exception as e:  # noqa: BLE001 - handed to the caller
                trouble.append(e)
        threads = [threading.Thread(target=work, args=(k,), daemon=True) for k in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        if trouble or any(t.is_alive() for t in threads):
            raise trouble[0] if trouble else OSError("node error: the answer took too long")
        return out + rest

    def _use(self, k, err):
        if k != self.i:
            old, self.i = self.current, k
            self.on_switch(host_of(old), host_of(self.current), err)

    def call(self, method, *params, parse=None):
        last = None
        for _ in self.urls:
            try:
                return self.ask(self.current, method, *params, parse=parse)
            except NodeRefused:
                raise
            except Exception as e:  # noqa: BLE001 - whatever is wrong with this node, the next one may be fine
                last = e
                self._use((self.i + 1) % len(self.urls), self.why(e))
        raise last

    def call_many(self, calls):
        last = OSError("node error: no answer")
        for k in range(len(self.urls)):
            try:
                return self.ask_many(self.urls[(self.i + k) % len(self.urls)], calls)
            except Exception as e:  # noqa: BLE001
                last = e
        raise last

    def each(self, what, grace=1.0, only=None, need=1):
        """what(url) for every node (or those numbers `only`) at once: [(result, error)] in their order. After the first
        good answer the others get `grace` seconds, and nodes that were bad at the last comparison get none: they never hold
        up a response. If so many have failed that `need` good answers cannot come any more, nobody waits for the rest."""
        ks = list(range(len(self.urls))) if only is None else list(only)
        out, answers = {k: (None, OSError("node error: no answer in time")) for k in ks}, queue.Queue()

        def one(k, url):
            try:
                answers.put((k, what(url), None))
            except Exception as e:  # noqa: BLE001 - one bad node must not hide the others
                answers.put((k, None, e))
        for k in ks:
            threading.Thread(target=one, args=(k, self.urls[k]), daemon=True).start()
        waiting, end, good = set(ks), time.monotonic() + 15, 0
        while waiting and time.monotonic() < end and good + len(waiting) >= need and not (good and waiting <= self.bad):
            try:
                k, result, e = answers.get(timeout=max(0.001, end - time.monotonic()))
            except queue.Empty:
                break
            out[k] = (result, e)
            waiting.discard(k)
            if e is None:
                good += 1
                if good == 1:
                    end = min(end, time.monotonic() + grace)
        return [out[k] for k in ks]

    def everywhere(self, method, *params, parse=None, grace=1.0):
        return self.each(lambda url: self.ask(url, method, *params, parse=parse), grace)

    def middle(self, method, *params, parse=num):
        """The middle one of what the nodes answer: one of three that lies does not change it."""
        answers = self.everywhere(method, *params, parse=parse)
        values = sorted(v for v, e in answers if e is None)
        if not values:
            raise answers[0][1]
        return values[(len(values) - 1) // 2]

    def newest(self, url):
        """(number, time) of a node's newest block."""
        b = self.ask(url, "eth_getBlockByNumber", "latest", False)
        return small(b["number"]), small(b["timestamp"])

    def head(self, ceiling=None):
        """The highest block that two nodes have (the only one's, if just one works): one node alone may be mistaken or lie
        about where the chain is, and at a block it has made up no other node can say anything. `ceiling`: higher numbers are
        impossible, unless two nodes agree on them (or nothing else has been heard for ten minutes). A node whose newest block is much older than the others' is not used; if all of them are old (the chain
        stands still, or this computer's clock is wrong), `all_stale` says how old. Nodes that were bad are asked again every
        half minute."""
        full = time.monotonic() >= self.next_compare
        if full:
            self.bad = set()
        asked = [k for k in range(len(self.urls)) if k not in self.bad]
        seen, over, wrong, silent, last, now = {}, {}, {}, set(), OSError("node error: no answer"), time.monotonic()
        for k, (answer, e) in zip(asked, self.each(self.newest, 3 if full else 1, asked)):
            url = self.urls[k]
            if e is not None:
                wrong[k], last = self.why(e), e
                silent.add(k)
                # it is there, and its chain may well move. (The newest block is a small question: a limit can only be one on requests)
                if getattr(e, "code", None) == 429 or re.search("limit|exceed|quota|too many", str(e).lower()):
                    self.heard[url], self.moved[url] = now, (self.moved.get(url, (0, 0))[0], now)
                continue
            self.heard[url] = now
            if self.moved.get(url, (None, 0))[0] != answer[0]:
                self.moved[url] = answer[0], now
            if ceiling is not None and answer[0] > ceiling:
                wrong[k], over[k] = "an impossible block number", answer
            else:
                seen[k] = answer
        self.over_since = None if seen or not over else self.over_since or now
        two = sorted((a[0] for a in over.values()), reverse=True)[:2]
        if (len(two) == 2 and two[0] - two[1] <= self.max_lag) or (self.over_since is not None and now - self.over_since > 600):
            seen = {**seen, **over}  # the limit was wrong, whatever a third one says
        clock = self.clock()
        times = sorted(t for _, t in seen.values())
        # what time is it on the chain? The middle one of three; of two the one that this computer's clock finds more likely
        chain = 0 if not times else min(times, key=lambda t: abs(t - clock)) if len(times) == 2 else times[(len(times) - 1) // 2]
        pool = {}
        for k, a in seen.items():
            if self.max_age and a[1] < chain - self.max_age:
                wrong[k] = f"stale: newest block is {chain - a[1]} s older than the others'"
            elif a[1] > max(chain, clock) + 60:
                wrong[k] = "a block from the future"
            else:
                pool[k] = a
        if not full and (self.i not in pool or len(pool) < min(2, len(asked))):
            self.next_compare = 0.0  # something has changed: ask all of them, and wait a little longer
            return self.head(ceiling)
        if full:
            self.next_compare = time.monotonic() + 30
            self.silent = silent
        if not pool:
            raise last if not seen else OSError("node error: no answer that makes sense")
        # one node's word never moves the time beyond this computer's clock: at a time far ahead every change would look expired
        self.time = chain if len(times) > 1 else min(chain, int(clock) + 60)
        age = int(clock - chain)
        self.all_stale = age if self.max_age and age > self.max_age else 0
        self.clock_behind = -age if self.max_age and -age > self.max_age and len(pool) > 1 else 0
        self.heads = {self.urls[k]: a[0] for k, a in seen.items()}
        self.useful.update({self.urls[k]: now for k in pool})
        heights = sorted((a[0] for a in pool.values()), reverse=True)
        head = heights[min(1, len(heights) - 1)]
        self.agreed = sum(abs(h - head) <= self.max_lag for h in heights)
        self.split = heights[0] - heights[-1] > self.max_lag
        near = min(pool, key=lambda k: (abs(pool[k][0] - head), -pool[k][1]))
        if self.i not in pool:
            self._use(near, wrong.get(self.i, "no answer"))
        elif len(pool) > 2 and abs(pool[self.i][0] - head) > self.max_lag:
            self._use(near, f"stale: {abs(head - pool[self.i][0])} blocks away from the other nodes")
        self.bad = {k for k in range(len(self.urls)) if k not in pool}
        return head


# ---------------------------------------------------------------------------------------------
# Signing: a plain legacy (EIP-155) transaction, secp256k1 with RFC 6979 nonces. In this file so that a
# server needs nothing but Python and the key never appears on a command line. Not constant-time: run the
# Watchtower on its own machine. Checked against Foundry's `cast` and by recovering every signature.
# ---------------------------------------------------------------------------------------------
_P = 2 ** 256 - 2 ** 32 - 977
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
      0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0]:
        if (a[1] + b[1]) % _P == 0:
            return None
        m = 3 * a[0] * a[0] * pow(2 * a[1], -1, _P) % _P
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P) % _P
    x = (m * m - a[0] - b[0]) % _P
    return x, (m * (a[0] - x) - a[1]) % _P


def _mul(k, point=_G):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point = _add(point, point)
        k >>= 1
    return out


@functools.lru_cache(maxsize=None)
def address_of(key):
    x, y = _mul(key)
    return "0x" + keccak(x.to_bytes(32, "big") + y.to_bytes(32, "big"))[12:].hex()


def parse_key(text):
    """The private key as a number; None if there is none. Never put the text into an error message."""
    if not text:
        return None
    try:
        k = int(text.strip(), 16)
    except ValueError:
        raise ValueError("the guardian key is not a hexadecimal private key") from None
    if not 0 < k < _N:
        raise ValueError("the guardian key is out of range")
    return k


def sign_hash(h, key):
    """(r, s, recovery id), low s, deterministic (RFC 6979 with SHA-256)."""
    x, z = key.to_bytes(32, "big"), (int.from_bytes(h, "big") % _N).to_bytes(32, "big")
    v, k = b"\x01" * 32, b"\x00" * 32
    for tag in (b"\x00", b"\x01"):
        k = hmac.new(k, v + tag + x + z, hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        n = int.from_bytes(v, "big")
        if 0 < n < _N:
            rx, ry = _mul(n)
            r_ = rx % _N
            s_ = pow(n, -1, _N) * (int.from_bytes(h, "big") + r_ * key) % _N
            if r_ and s_:
                rec = (ry & 1) | (2 if rx >= _N else 0)
                return (r_, _N - s_, rec ^ 1) if s_ > _N // 2 else (r_, s_, rec)
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def recover(h, r_, s_, rec):
    """The address that signed `h`."""
    x = r_ + (_N if rec & 2 else 0)
    y = pow(pow(x, 3, _P) + 7, (_P + 1) // 4, _P)
    if y & 1 != rec & 1:
        y = _P - y
    inv = pow(r_, -1, _N)
    q = _add(_mul(s_ * inv % _N, (x, y)), _mul(-int.from_bytes(h, "big") * inv % _N))
    return "0x" + keccak(q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big"))[12:].hex()


def rlp(item):
    if isinstance(item, list):
        body, base = b"".join(rlp(i) for i in item), 0xC0
    else:
        body = item if isinstance(item, bytes) else item.to_bytes((item.bit_length() + 7) // 8, "big")
        if len(body) == 1 and body[0] < 0x80:
            return body
        base = 0x80
    if len(body) < 56:
        return bytes([base + len(body)]) + body
    size = len(body).to_bytes((len(body).bit_length() + 7) // 8, "big")
    return bytes([base + 55 + len(size)]) + size + body


def signed_transaction(key, chain_id, nonce, gas_price, gas, to, data):
    fields = [nonce, gas_price, gas, bytes.fromhex(to[2:]), 0, bytes.fromhex(data[2:])]
    h = keccak(rlp(fields + [chain_id, 0, 0]))
    r_, s_, rec = sign_hash(h, key)
    if recover(h, r_, s_, rec) != address_of(key):
        raise RuntimeError("signing self-check failed")
    raw = rlp(fields + [chain_id * 2 + 35 + rec, r_, s_])
    return "0x" + raw.hex(), "0x" + keccak(raw).hex()


@functools.lru_cache(maxsize=20_000)
def operation_slot(op_id):
    """Where the vault keeps an operation: mapping(bytes32 => Operation) at slot 16 (docs/storage-layout)."""
    return int.from_bytes(keccak(bytes.fromhex(word(op_id) + word(16))), "big")


def read_secret(name, env_file):
    if os.environ.get(name):
        return os.environ[name]
    try:
        with open(env_file, encoding="utf-8-sig") as f:
            for line in f:
                m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", line.rstrip("\r\n"))
                if m and m.group(1) == name:
                    return m.group(2).strip().strip('"')
    except FileNotFoundError:
        pass
    except OSError as e:  # it is there, but not for us: going on without a key would only look like watching
        raise ValueError(f"cannot read {os.path.basename(str(env_file))}: {type(e).__name__} (in Docker it must belong to user 10001)") from None
    return None


def guardian_key(cfg):
    """The guardian key as a number, from an encrypted keystore (recommended) or from the environment / .env."""
    env = cfg.get("envFile", ".env")
    path = cfg.get("guardianKeystore")
    if not path:
        return parse_key(read_secret(cfg["guardianKeyEnv"], env))
    password = read_secret(cfg.get("guardianPasswordEnv", "WATCHTOWER_KEYSTORE_PASSWORD"), env)
    if password is None:
        return None
    # the password goes through the environment of this one child process, never its command line
    out = subprocess.run([shutil.which("cast") or "cast", "wallet", "decrypt-keystore", os.path.basename(path), "--keystore-dir",
                          os.path.dirname(os.path.abspath(path))], capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL, env=dict(os.environ, CAST_UNSAFE_PASSWORD=password))
    m = re.search(r"0x[0-9a-fA-F]{64}", out.stdout)
    if not m:
        raise ValueError(f"could not open the keystore {os.path.basename(path)} (wrong password, or not a keystore)")
    return parse_key(m.group(0))


# ---------------------------------------------------------------------------------------------
# Alert channels: Telegram and a webhook today; e-mail, Discord, Slack, ... plug in the same way
# (a class with `name`, `min_level` and `deliver(alert)`)
# ---------------------------------------------------------------------------------------------
LEVELS = {"info": 0, "warning": 1, "critical": 2}
ICONS = {"info": "🔵", "warning": "🟠", "critical": "🔴"}


def level_ok(level, minimum):
    return LEVELS.get(level, 2) >= LEVELS.get(minimum, 1)


def make_alert(level, text, vault, chain_id, now=None):
    """The alert as every channel sees it (and as the webhook receives it, as JSON).

    `text` is English; `texts` holds every language; `event` names the kind of alert for machines."""
    t = datetime.fromtimestamp(now if now is not None else time.time(), timezone.utc)
    return {"source": VERSION, "time": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "level": level,
            "event": getattr(text, "key", "message"), "vault": vault, "chainId": chain_id,
            "text": text_in(text, "en"), "texts": {lang: text_in(text, lang) for lang in LANGS}}


def telegram_text(alert, explorer=None, language="en"):
    langs = languages(language)
    texts = alert.get("texts") or {"en": alert["text"]}
    level = " · ".join(dict.fromkeys(LEVEL_NAMES[lg][alert["level"]] for lg in langs))
    lines = [f"{ICONS.get(alert['level'], '🔴')} {level} · EPK Watchtower"]
    lines += [texts.get(lg, alert["text"]) for lg in langs]
    vault_word = " / ".join(dict.fromkeys(LABELS[lg]["vault"] for lg in langs))
    chain_word = " / ".join(dict.fromkeys(LABELS[lg]["chain"] for lg in langs))
    lines += ["", f"{vault_word}: {alert['vault']} ({chain_word} {alert['chainId']})"]
    if explorer:
        lines.append(f"{explorer.rstrip('/')}/address/{alert['vault']}")
    lines.append(alert["time"].replace("T", " ").replace("Z", " UTC"))
    return "\n".join(lines)


def webhook_signature(secret, timestamp, body):
    """HMAC-SHA256 over "<timestamp>.<body>", so the receiver can check sender and freshness."""
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def http_post(url, body, headers, timeout=15):
    with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=timeout) as r:
        return r.status


class TelegramChannel:
    name = "telegram"

    def __init__(self, token, chat, min_level="warning", explorer=None, post=http_post, language="en"):
        self.token, self.chat, self.min_level, self.explorer, self.post = token, chat, min_level, explorer, post
        self.language = language

    def deliver(self, alert):
        body = json.dumps({"chat_id": self.chat, "text": telegram_text(alert, self.explorer, self.language),
                           "disable_web_page_preview": True}).encode()
        self.post(f"https://api.telegram.org/bot{self.token}/sendMessage", body,
                  {"Content-Type": "application/json", "User-Agent": VERSION})


class WebhookChannel:
    name = "webhook"

    def __init__(self, url, secret=None, min_level="info", post=http_post, language="en"):
        self.url, self.secret, self.min_level, self.post, self.language = url, secret, min_level, post, language

    def deliver(self, alert):
        texts = alert.get("texts") or {}
        payload = dict(alert, text="\n".join(texts.get(lg, alert["text"]) for lg in languages(self.language)))
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
        ts = str(int(time.time()))
        headers = {"Content-Type": "application/json", "User-Agent": VERSION, "X-EPK-Timestamp": ts}
        if self.secret:
            headers["X-EPK-Signature"] = webhook_signature(self.secret, ts, body)
        self.post(self.url, body, headers)


def build_channels(cfg, post=http_post):
    """Channels whose secrets are present (environment or .env); none -> console and log file only."""
    a, env = cfg.get("alerts", {}), cfg.get("envFile", ".env")
    out = []
    token = read_secret(a.get("telegramTokenEnv", "TELEGRAM_BOT_TOKEN"), env)
    chat = read_secret(a.get("telegramChatEnv", "TELEGRAM_CHAT_ID"), env)
    if token and chat:
        out.append(TelegramChannel(token, chat, a.get("telegramMinLevel", "warning"), cfg.get("explorer"), post,
                                   a.get("telegramLanguage", "en")))
    url = read_secret(a.get("webhookUrlEnv", "WATCHTOWER_WEBHOOK_URL"), env)
    if url:
        out.append(WebhookChannel(url, read_secret(a.get("webhookSecretEnv", "WATCHTOWER_WEBHOOK_SECRET"), env),
                                  a.get("webhookMinLevel", "info"), post, a.get("webhookLanguage", "en")))
    return out


def failure_reason(e):
    """Why something failed, without the URL (a Telegram URL contains the bot token). One short line: a node chooses its own
    words, and must not be able to write an alert of its own into ours."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if str(e).startswith(("wrong chain", "stale", "node error")) or isinstance(e, NodeRefused):
        return re.sub(r"[^ -~]+", " ", str(e))[:90]
    return type(e).__name__


def retry_after(e):
    """How long a channel asks us to wait (Telegram: 429 with "retry_after"), in seconds; 0 = it does not say."""
    if not isinstance(e, urllib.error.HTTPError) or e.code != 429:
        return 0
    try:
        wait = int(e.headers.get("Retry-After") or 0) if e.headers else 0
        return min(wait or int(json.loads(e.read(4096))["parameters"]["retry_after"]), 300)
    except Exception:  # noqa: BLE001
        return 30


class Dispatcher:
    """Delivers alerts in background threads, with retries, so alerts never delay a cancel or a panic. One thread for
    each channel: a dead webhook does not hold up Telegram."""

    def __init__(self, channels, on_error=None, retries=3, backoff=(1, 3, 9), sleep=time.sleep):
        self.channels, self.retries, self.backoff, self.sleep = channels, retries, backoff, sleep
        self.on_error = on_error or (lambda msg: say(f"  ({msg})"))
        self.queues, self.waiting, self.count = [queue.PriorityQueue() for _ in channels], [{} for _ in channels], 0
        for ch, q, waiting in zip(self.channels, self.queues, self.waiting):
            threading.Thread(target=self._run, args=(ch, q, waiting), name=f"epk-alerts-{ch.name}", daemon=True).start()

    def submit(self, alert, force=False):
        """The alarms a person must act on overtake everything that is still waiting; within a rank the oldest comes first."""
        rank = -1 if alert["event"] == "own_removal" else 0 if alert["event"] in URGENT or (alert["event"] == "one_node_says" and alert["level"] == "critical") else 1 if alert["event"] in LOUD else 4 - LEVELS.get(alert["level"], 2)
        self.count += 1
        for ch, q, waiting in zip(self.channels, self.queues, self.waiting):
            many = waiting.get(alert["event"], 0) >= 15 and rank >= 0  # twenty of one kind say no more than fifteen
            if (force or level_ok(alert["level"], ch.min_level)) and not many and (rank <= 0 or q.qsize() < 500):
                waiting[alert["event"]] = waiting.get(alert["event"], 0) + 1
                q.put((rank, self.count, alert))

    def _run(self, ch, q, waiting):
        while True:
            rank, _, alert = q.get()
            waiting[alert["event"]] = max(0, waiting.get(alert["event"], 1) - 1)
            tries = self.retries if rank > 1 else 60  # what matters is not given up while the owner can still act on it
            attempt = 0
            try:
                while True:
                    try:
                        ch.deliver(alert)
                        break
                    except Exception as e:  # noqa: BLE001 — a channel must never stop the Watchtower
                        attempt += 1
                        wait = retry_after(e)
                        if attempt >= (tries if not wait else 60):
                            self.on_error(f"{ch.name} alert not delivered after {attempt} tries: {failure_reason(e)}")
                            break
                        self.sleep(wait or (self.backoff[min(attempt - 1, len(self.backoff) - 1)] if attempt < self.retries else 30))
            finally:
                q.task_done()

    def flush(self, timeout=60):
        """Wait (at most `timeout` seconds) until queued alerts are delivered or given up."""
        end = time.time() + timeout
        while any(q.unfinished_tasks for q in self.queues) and time.time() < end:
            time.sleep(0.05)
        return not any(q.unfinished_tasks for q in self.queues)


def new_state():
    """`handled`: event -> [block, the nodes that reported it, 1 once it is certain and dealt with]. `news`: events, changes too, that
    only one node has reported so far. `open`: unexpected changes, until the vault no longer has them. `settled`: those that it no
    longer had, for a later look. `floor`: the block it started at (`floorAt`: when, as long as only one node has said so). `answered`:
    executions that were dealt with. `used`: approved changes that were carried out, and are not approved any more -> in which block. `approved`: the
    events that scheduled an approved change (more than one: somebody has scheduled it again). `read`: node -> the last block up to
    which all of its events have been noted. `gaps`: node -> blocks it was not read for. `lookBack`: the past, on a first start."""
    return {"lastBlock": None, "floor": None, "unexpected": [], "panicked": False, "seen": {}, "actions": [], "handled": {}, "news": {},
            "open": {}, "panicDue": None, "panicCheck": None, "lookBack": None, "gaps": {}, "aliveAt": None,
            "headAt": None, "read": {}, "settled": {}, "panicBlock": 0, "floorAt": None, "answered": [], "used": {}, "approved": {}, "panicOnce": None}


def read_state(path):
    """The state file, or ValueError if what is in it cannot be one: half a file, or a value of another kind."""
    with open(path, encoding="utf-8") as f:
        found = json.load(f)
    state = dict(new_state(), **found)
    if "approved" not in found:  # of an older version: it has pressed panic for these already
        for o in state["open"].values():
            o["pressed"] = True
    kinds = {k: (dict,) for k in ("seen", "handled", "news", "open", "gaps", "read", "settled", "approved", "used")}
    kinds.update({k: (list,) for k in ("unexpected", "actions", "answered")}, headAt=(list, type(None)), panicOnce=(list, type(None)), panicBlock=(int,), panicked=(bool,))
    kinds.update({k: (dict, type(None)) for k in ("panicDue", "lookBack")})
    kinds.update({k: (int, float, type(None)) for k in ("lastBlock", "floor", "floorAt", "panicCheck", "aliveAt")})
    if any(not isinstance(state[k], kind) for k, kind in kinds.items()) or any(
            not isinstance(x, dict) for k in ("news", "open", "gaps", "settled", "approved") for x in state[k].values()):
        raise ValueError("not a state file")
    return state


def save_json(path, value):
    """Write a file in one step: a crash in the middle leaves the old file, never half of the new one."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):
            try:
                return os.replace(tmp, path)
            except PermissionError:  # Windows: another program is reading the file right now
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def event_key(log):
    """One event, wherever a reorganisation puts it: its transaction and its content."""
    return f"{log.get('transactionHash', '')}:{hashlib.sha256(json.dumps([log['topics'], log['data']]).encode()).hexdigest()[:16]}"


# (topics, words of data) of each event, from the vault's ABI; the data of a scheduled change has any length
SHAPES = {"OperationExecuted": (2, 0), "OperationCancelled": (3, 0), "Paused": (2, 0), "Unpaused": (1, 0), "EpochBumped": (2, 1),
          "AdminChanged": (3, 0), "GuardianSet": (2, 1), "DelaySet": (1, 1), "DestinationSet": (2, 1), "Evacuated": (4, 1),
          "SpenderSet": (2, 1), "ColdWalletSet": (2, 0), "EvacuatorSet": (2, 0), "RecoverySet": (2, 0), "CoSignerSet": (2, 0), "SessionManagerSet": (2, 0),
          "Upgraded": (2, 0)}
assert set(SHAPES) | {"OperationScheduled"} == set(EV)


def well_formed(log):
    """An event as the vault emits it; anything else means that this node cannot be trusted with this answer."""
    topics, data = log["topics"], log["data"]
    kind = EV_NAME.get(topics[0]) if topics else None
    ok = kind and all(re.fullmatch("0x[0-9a-fA-F]{64}", t) for t in topics) and re.fullmatch("0x([0-9a-fA-F]{2})*", data)
    if ok and kind == "OperationScheduled":
        size = int(data[194:258] or "0", 16)
        ok = len(topics) == 3 and data[2:66] == word(96) and len(data) == 258 + 64 * ((size + 31) // 32)
        # what a change does and its id belong together, whoever reports it; only `readyAt` and `by` are the node's word
        op = ok and decode_scheduled(log)
        ok = ok and op["readyAt"] < 2 ** 40 and (op["long"] or operation_id(op["data"], op["salt"]) == topics[1].lower())
    elif ok:
        ok = (len(topics), (len(data) - 2) / 64) == SHAPES[kind]
    if not ok or not re.fullmatch("0x[0-9a-fA-F]{64}", str(log.get("transactionHash"))):
        raise BadAnswer("node error: a made-up or malformed event")
    return True


def aside(run, give_up):
    """Run it in a thread of its own. If none can be started (out of memory, a limit of the container), give_up(error)."""
    try:
        threading.Thread(target=run, daemon=True).start()
    except RuntimeError as e:
        give_up(e)


class Reader:
    """Reads the vault's events from one node, in a thread of its own: a slow, silent or lying node holds up nobody but
    itself. What it finds goes to `found` piece by piece; the main loop takes it from there."""

    def __init__(self, url, name):
        self.url, self.name, self.host = url, name, host_of(url)
        self.found, self.present = queue.Queue(), threading.Event()  # `present`: the newest blocks have been read, or that failed
        self.present.set()
        self.busy, self.next, self.ok_at, self.top, self.error = False, 0.0, None, 0, None  # ok_at: when it was read to `top`
        self.back_busy, self.back_next, self.back_pause, self.gently, self.back_moved = False, 0.0, 0, False, 0.0


class BadAnswer(ValueError):
    """The node answered with something the vault cannot have said."""


def is_due(when, now, longest=60):
    """Is it time? `longest`: the longest pause this can have. More than that means that the computer's clock was put back, and
    that must not postpone anything."""
    return not now < when <= now + longest + 5


def event_id(log):
    return log["topics"][1].lower() if len(log["topics"]) > 1 else ""


def fresh_enough(state, max_silence, now=None):
    alive = state.get("aliveAt")
    return alive is not None and -60 <= (now if now is not None else time.time()) - alive <= max_silence


class Sender:
    """One transaction at a time per guardian key and chain, also when it guards several vaults. Remembers the next
    nonce (a node that lags behind would hand out a used one) and transactions that are still waiting to be mined."""

    def __init__(self):
        self.lock, self.nonce, self.waiting = threading.Lock(), 0, {}  # waiting: (node, nonce) -> price
        self.since = 0.0  # when `nonce` was moved on last


class Part:
    """One node's own part in sending a transaction: the number it gets, the price, and what it says about it."""

    def __init__(self, url, price):
        self.url, self.price, self.count, self.mined, self.done = url, price, None, {}, None  # mined: tx -> (succeeded, block)
        self.heard = 0  # when that was asked
        self.nonce, self.said, self.at, self.past, self.numbers, self.raises, self.poor = None, None, None, None, 0, 0, 0
        self.too_low, self.too_high = 0, None  # prices
        self.spent, self.held = False, False  # nothing more can be done through this node; it waits for one with a lower number


SENDERS = {}


class NotSent(RuntimeError):
    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind  # "reverted": the vault says no | "unsent": no node took it | "unmined": taken, but not mined


GRACE_PERIOD = 14 * 86_400  # EPKVault.GRACE_PERIOD: how long a ready change stays executable


class Watchtower:
    def __init__(self, cfg, dry_run=False):
        self.cfg, self.dry = cfg, dry_run
        self.vault = cfg["vault"].lower()
        self.expected = expected_ids(cfg.get("expected", []))
        self.policy = cfg.get("policy", {})
        if self.policy.get("panicAfterUnexpectedPerHour", 3) < 1:
            raise SystemExit("policy.panicAfterUnexpectedPerHour must be at least 1")
        self.log_file = cfg.get("alerts", {}).get("logFile", "watchtower/alerts.log")
        self.state_file = cfg.get("stateFile", "watchtower/state.json")
        self.dispatcher = Dispatcher(build_channels(cfg))
        urls = cfg.get("rpcs") or cfg["rpc"]
        self.nodes = Nodes([urls] if isinstance(urls, str) else urls, cfg.get("chainId"), cfg.get("maxHeadAgeSeconds", 120),
                           cfg.get("maxLagBlocks", 120), on_switch=self.node_switched,
                           dead_after=cfg.get("deadNodeSeconds", 600))
        self.overlap = cfg.get("overlapBlocks", 200)           # read again on every poll (reorganisations, slow nodes)
        self.recheck = cfg.get("recheckBlocks", 3000)          # read again from every node every recheckMinutes
        # learnt on the way, for each node: the block range it accepts, its limit for an hour, and until when it is asked last
        self.range_of, self.limit_of, self.resting = {}, {}, {}
        self.takes = {}             # the largest block range it has accepted, and until when that is remembered
        self.stop = threading.Event()
        self.last_heartbeat = time.time()
        self.next_recheck = time.time() + 60 * cfg.get("recheckMinutes", 3)
        self.next_check = 0.0
        self.quiet_until = {}       # alerts that must not repeat on every poll
        self.gas_low, self.role_lost = 0, False
        self.recovery = None  # (the vault's recovery key, ask again at)
        self.latest, self.mined_at, self.why_not, self.sure = 0, 0, None, True
        self.unproven, self.doubted = {}, {}  # node -> how many of its events two others did not have; not believed until
        self.served = {}            # node -> when something that only it had reported was answered last
        self.strikes = {}           # (block, node) -> [how often it could not list this block, since when]
        self.alone = {}             # node -> when the last alerts were given that only this node is the reason for
        self.no_room = {}           # event -> (nodes that reported it while their part of the list was full, the event)
        self.brief = False          # what is being answered is one node's word only
        self.careful = False        # do not send when the nodes are divided over whether the vault would refuse
        self.dirty = False          # something was noted that is not on disk yet
        self.crowds = {}            # (what, block) -> the nodes that could not list everything in it
        self.said_lately = []       # when the last alerts about ordinary events were given
        self.hurry = False          # something new that one node alone has reported: ask the others now
        names = {}
        self.readers = []
        for u in self.nodes.urls:  # two addresses of one host are two readers, but one witness
            names[host_of(u)] = names.get(host_of(u), 0) + 1
            self.readers.append(Reader(u, host_of(u) + (f"#{names[host_of(u)]}" if names[host_of(u)] > 1 else "")))
        self.beat = self.started = time.monotonic()
        self.key = guardian_key(cfg)
        self.guardian = address_of(self.key) if self.key else None
        self.reset_from = None
        try:
            self.state = read_state(self.state_file)
            self.catch_up_with_older_versions()
        except FileNotFoundError:
            self.state = new_state()
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            self.reset_from = f"{self.state_file}.unreadable-{int(time.time())}"
            os.replace(self.state_file, self.reset_from)
            self.state = new_state()
        for op_id in self.state["used"]:
            self.expected.pop(op_id, None)
        self.state["approved"] = {k: x for k, x in self.state["approved"].items() if k in self.expected}
        self.latest = self.state["lastBlock"] or 0
        if self.state["floor"] is None and self.state["lastBlock"] is not None:
            self.state["floor"] = self.state["lastBlock"] + 1  # a state file of version 1.1: all of that was handled

    def catch_up_with_older_versions(self):
        for o in self.state["open"].values():
            o["next"] = 0  # whatever was under way when it stopped is looked at first
            if "announced" not in o:  # an entry of version 1.2
                late = o.pop("late", None)
                o.update({"log": late, "fresh": False} if late else {"fresh": True, "announced": True}, src=o.get("src") or [])
        self.state["handled"] = {k: b if isinstance(b, list) else [b, [], 1] for k, b in self.state["handled"].items()}
        for x in (self.state.pop("executed", None) or {}).values():
            self.state["news"][event_key(x["log"])] = {"log": x["log"], "src": x.get("src") or [], "since": time.time(), "tries": 0, "next": 0}
            self.state["handled"][event_key(x["log"])] = [small(x["log"]["blockNumber"]), x.get("src") or []]
        if self.state["lookBack"] and "by" not in self.state["lookBack"]:
            self.state["lookBack"] = {"from": self.state["lookBack"]["next"], "by": {}, "since": time.time()}
        self.state.pop("redo", None)
        self.state["unexpected"] = [x if isinstance(x, list) else [x, ""] for x in self.state["unexpected"]]
        if self.state["panicDue"]:
            self.state["panicDue"] = dict({"need": 1, "wave": False, "certain": True}, **self.state["panicDue"])
        names = {r.name for r in self.readers}  # nodes that are not in the config any more
        for table in ("read", "gaps"):
            self.state[table] = {k: v for k, v in self.state[table].items() if k in names}

    # -- alerts ----------------------------------------------------------------------------
    def alert(self, level, text, force=False):
        """Console + log file at once; Telegram / webhook in the background (`force`: every channel)."""
        line = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')} [{level.upper()}] {text}"
        say(line)
        try:
            os.makedirs(os.path.dirname(self.log_file) or ".", exist_ok=True)
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError as e:  # a full disk must not stop a cancel
            say(f"  (log file not written: {type(e).__name__})")
        self.dispatcher.submit(make_alert(level, text, self.vault, self.cfg.get("chainId")), force=force)

    def alert_seldom(self, name, seconds, level, text):
        if time.monotonic() >= self.quiet_until.get(name, 0):
            self.quiet_until[name] = time.monotonic() + seconds
            self.alert(level, text)

    def node_switched(self, old, new, err):
        say(f"  (node {old}: {err}; next: {new})")
        self.alert_seldom("switch", 1800, "warning", Msg("node_switched", old=old, new=new, err=err))

    def heartbeat(self, now=None):
        """A daily "still watching" message, so a silent Watchtower is noticed (heartbeatHours: 0 = off)."""
        now = now if now is not None else time.time()
        hours = self.cfg.get("alerts", {}).get("heartbeatHours", 24)
        self.last_heartbeat = min(self.last_heartbeat, now)  # the clock may have been put back
        if hours and now - self.last_heartbeat >= hours * 3600:
            self.last_heartbeat = now
            cancels = sum(1 for a in self.state["actions"] if a.get("action") == "cancel" and a.get("ok"))
            self.alert("info", Msg("heartbeat", block=self.state["lastBlock"], n=cancels), force=True)

    def save(self):
        self.beat, self.dirty = time.monotonic(), False
        if self.dry:
            return  # a dry run only decides; the live Watchtower must not inherit what it "did"
        self.state["actions"] = self.state["actions"][-500:]
        try:
            save_json(self.state_file, self.state)
        except OSError as e:
            say(f"  (state not saved: {type(e).__name__})")
            self.alert_seldom("not saved", 6 * 3600, "critical", Msg("not_saved", err=type(e).__name__))

    # -- what the vault says ------------------------------------------------------------------
    def vote(self, look, at_least=0):
        """Ask every node look(url, block) at one exact block; the majority counts, of at least `enough` answers. A node that
        does not have that block drops out instead of giving an old answer. First the newest block; if not enough nodes have
        it yet, older ones, but never one before `at_least`: there was nothing to ask about then. Returns (answer or None,
        block)."""
        newest = max(self.latest, self.mined_at)
        for at in dict.fromkeys(max(b, at_least, 0) for b in (newest, self.latest - 3, self.latest - self.nodes.max_lag)):
            votes = [bool(r) for r, e in self.nodes.each(lambda url: look(url, hex(at)), grace=3, need=self.nodes.enough) if e is None]
            if len(votes) >= self.nodes.enough and 2 * sum(votes) != len(votes):
                return 2 * sum(votes) > len(votes), at
        return None, 0

    def operations_at(self, url, ops, at):
        """What one node says about these changes at one block: [(0 = cannot be executed (any more), 1 = still can, 2 = and a panic
        does not end it; from when on; does it remove this very guardian?)]. The contract's own rule (_isLive). One request, however
        many changes there are."""
        calls = [("eth_getStorageAt", (self.vault, hex(operation_slot(op) + k), at)) for op in ops for k in (0, 1)]
        calls += [("eth_call", ({"to": self.vault, "data": selector(sig)}, at)) for sig in ("epoch()", "vaultVersion()")]
        words = [num(x) for x in self.nodes.ask_many(url, calls)]
        epoch, release, out, me = words[-2], words[-1], [], int(self.guardian or "0", 16)
        for first, second in zip(words[0:-2:2], words[1:-2:2]):
            version, ready = second >> 160 & (2 ** 64 - 1), first & (2 ** 64 - 1)
            if not version or self.nodes.time > ready + GRACE_PERIOD:
                out.append((0, ready, False))  # executed, cancelled, never scheduled, or expired
                continue
            own = bool(me) and second & (2 ** 160 - 1) == me  # `shielded`: the one who cannot cancel it
            if first >> 128 & 0xFF:  # epochExempt: survives a panic and an upgrade
                out.append((2, ready, own))
            else:
                out.append((int((first >> 64 & (2 ** 64 - 1), version) == (epoch, release)), ready, own))
        return out

    def last_block_of(self, o):
        """The newest block in which this change is known to have been scheduled: before it the vault cannot have it, and "it is
        gone" means nothing there. What only one node says counts as long as no other one has that event."""
        named = list((o.get("keys") or {}).values())
        sure = [b for b, certain in named if certain]
        near = [b for b, _ in named if b <= self.latest + self.nodes.max_lag]
        return max(sure or near or [b for b, _ in named] or [o.get("block", 0)])

    def look_up(self, ops, end=None):
        """Which of these changes can still be executed? Yields {op: (True / False / None, block, survives a panic, from when on,
        removes this guardian (None: a draw))} for up to 50 at a time. None: a draw, not enough nodes could tell, or it is said to be
        in a block that two nodes do not have yet.
        First the newest block; what is still unclear there, a few blocks further back. Stops at `end` (time.monotonic), but
        never before the first 50."""
        newest = max(self.latest, self.mined_at)
        blocks = {op: self.last_block_of(self.state["open"].get(op, {})) for op in ops}
        block_of = blocks.get
        ops = list(dict.fromkeys(ops))
        ready, early = [op for op in ops if block_of(op) <= newest], [op for op in ops if block_of(op) > newest]
        for k in range(0, len(ready), 50):
            if k and end is not None and time.monotonic() > end:
                return
            left, found = ready[k:k + 50], {}
            for at in dict.fromkeys(max(n, 0) for n in (newest, self.latest - 3, self.latest - self.nodes.max_lag)):
                part = [op for op in left if block_of(op) <= at]  # before it was scheduled there was nothing to ask about
                if not part:
                    continue
                self.beat = time.monotonic()
                enough = self.nodes.enough
                votes = [v for v, e in self.nodes.each(lambda url: self.operations_at(url, part, hex(at)), grace=3, need=enough) if e is None]
                for i, op in enumerate(part):
                    yes = [v[i] for v in votes if v[i][0]]
                    if len(votes) >= enough and 2 * len(yes) != len(votes):
                        live, times = 2 * len(yes) > len(votes), [t for _, t, _ in yes]
                        found[op] = (live, at, live and 2 * sum(c == 2 for c, _, _ in yes) >= len(yes),
                                     max(sorted(set(times)), key=times.count) if live else 0, self.most([own for _, _, own in yes]))
                left = [op for op in left if op not in found]
                if not left:
                    break
            found.update({op: (None, 0, False, 0, False) for op in left})
            yield found
        if early:
            yield {op: (None, 0, False, 0, False) for op in early}

    @staticmethod
    def most(votes):
        """What more than half of them say; None: a draw."""
        return None if votes and 2 * sum(votes) == len(votes) else 2 * sum(votes) > len(votes)

    def removes_me(self, lg):
        """Does this call remove this very guardian? The call is part of the change's id, so no node can lie about it."""
        op = decode_scheduled(lg)
        removed = removed_guardian(op["data"])
        return bool(removed and self.guardian and not op["long"] and int(removed, 16) == int(self.guardian, 16))

    def is_live(self, op_id, since=0):
        """Can this change still be executed? `since`: "it was waiting" counts only from that block on."""
        for found in self.look_up([op_id]):
            live, at = found[op_id][:2]
            return None if live and at < since else live

    def is_paused(self):
        return self.vote(lambda url, at: num(self.nodes.ask(url, "eth_call", {"to": self.vault, "data": selector("paused()")}, at)))[0]

    def receipts(self, logs):
        """For each of up to 50 events: (how many nodes have it in the receipt of its transaction, how many have its block but not
        the event). One request to each node."""
        hashes = list(dict.fromkeys(lg["transactionHash"] for lg in logs))

        def look(url):
            got = dict(zip(hashes, self.nodes.ask_many(url, [("eth_getTransactionReceipt", (h,)) for h in hashes])))
            head, out = self.nodes.newest(url)[0], []
            for lg in logs:
                rc, want = got[lg["transactionHash"]], (lg["topics"], lg["data"])
                has = isinstance(rc, dict) and any(([str(t).lower() for t in x["topics"]], shortened(str(x["data"]).lower())) == want for x in rc.get("logs") or [])
                out.append(True if has else False if head >= small(lg["blockNumber"]) else None)  # None: it cannot know it yet
            return out
        votes = [v for v, e in self.nodes.each(look, grace=1) if e is None]
        return [(sum(v[k] is True for v in votes), sum(v[k] is False for v in votes)) for k in range(len(logs))]

    # -- which node said it ---------------------------------------------------------------------
    # One node may lie. What it says alone is looked into, but it never marks anything as done, never replaces what others have
    # said, and never takes more than its own share of the list.
    MOST_CLAIMS = 200  # changes, and as many other events, that one node alone may have on the list; the rest waits its turn

    def is_real(self, o):
        """Not just something one node has made up."""
        return bool(o.get("sure") or o.get("live") or o.get("real") or not o.get("src")) or self.nodes.enough == 1 or len(o["src"]) > 1

    def claims(self, source):
        """How much this node alone has on the list: [changes, other events]. They are counted apart, so that a crowd of small events
        never keeps a change waiting."""
        mine = [EV_NAME[n["log"]["topics"][0]] == "OperationScheduled" for n in self.state["news"].values() if n["src"] == [source]]
        return [sum(mine), len(mine) - sum(mine)]

    def is_doubted(self, source):
        return time.monotonic() < self.doubted.get(source, 0)

    def room(self, source):
        return 10 if self.is_doubted(source) else self.MOST_CLAIMS

    def nobody_confirms(self, source):
        """Two nodes do not have something that this one alone has reported. After a few of these it gets little room for an hour."""
        self.unproven[source] = self.unproven.get(source, 0) + 1
        if self.unproven[source] >= 5:
            self.unproven[source], self.doubted[source] = 0, time.monotonic() + 3600
            self.alert_seldom(f"claims {source}", 3600, "warning", Msg("node_lies", node=source))

    def in_turn(self, entries):
        """Order for a list that one node may have filled with inventions: what is certain comes first, then one of each node in
        turn, starting with the node whose turn is longest ago, so that no node can keep the others' reports waiting."""
        place, seen = {}, {}
        for key, x in entries:
            src = x.get("src") or [""]
            if self.is_real(x):
                place[key] = 0, 0
            else:
                seen[src[0]] = seen.get(src[0], 0) + 1
                place[key] = seen[src[0]], self.served.get(src[0], 0)
        return sorted((key for key, _ in entries), key=lambda k: place[k])

    # -- guardian responses -------------------------------------------------------------------
    def send(self, sig, *args):
        """Sign a guardian transaction and broadcast it through every node. Returns (tx hash, ok); `why_not` says why
        it is not ok."""
        self.why_not, self.sure, self.paid_for_nothing = None, True, False
        if self.dry:
            self.alert("info", Msg("dry_run", call=f"{sig} {' '.join(args)}"))
            return None, True
        if not self.key:
            self.why_not = "no key"
            self.alert_seldom("no key", 3600, "critical", Msg("no_key", env=self.cfg.get("guardianKeyEnv", "guardianKeystore"), sig=sig))
            return None, False
        data = selector(sig) + "".join(word(a) for a in args)
        sender = SENDERS.setdefault((self.cfg["chainId"], self.guardian), Sender())
        while not sender.lock.acquire(timeout=5):  # another vault with the same key is sending
            self.beat = time.monotonic()
        try:
            tx, block = self._send(data, sender)
            if self.sure:
                self.mined_at = block
            return tx, True
        except NotSent as e:
            self.why_not = e.kind
            self.alert_seldom(f"not sent {sig} {e.kind}", 300, "warning", Msg("not_sent", sig=sig, err=self.nodes.why(OSError(f"node error: {e}"))[12:]))
        except Exception as e:  # noqa: BLE001 - reported, and the caller escalates
            self.why_not = "unsent"
            self.alert_seldom(f"not sent {sig}", 300, "warning", Msg("not_sent", sig=sig, err=self.nodes.why(e)))
        finally:
            sender.lock.release()
        return None, False

    def gas_price(self):
        """(price, cap, lowest): the lower middle of what the nodes say, +25 %, within the cap (one lying node must neither
        empty the guardian nor starve its transactions: a price that is too low is raised below); and the lowest one, for a
        guardian short of gas."""
        prices = sorted(p for p, e in self.nodes.everywhere("eth_gasPrice", parse=num) if e is None)
        cap = int(self.cfg.get("maxGasPriceGwei", 100) * 10 ** 9)
        if not prices:
            return min(10 ** 9, cap), cap, min(10 ** 9, cap)  # nobody could say: start low, "underpriced" raises it
        return max(1, min(prices[(len(prices) - 1) // 2] * 5 // 4, cap)), cap, max(1, min(prices[0] * 5 // 4, cap))

    def gas_limit(self, data):
        """Enough gas for `cancel` and `panic` whatever a node says; NotSent if the nodes say that the vault would refuse."""
        call = {"from": self.guardian, "to": self.vault, "data": data}
        for last in (False, True):
            answers = self.nodes.everywhere("eth_estimateGas", call, parse=num)
            estimates = sorted(g for g, e in answers if e is None)
            refusals = [str(e) for _, e in answers if isinstance(e, NodeRefused)]
            if last or not refusals or len(refusals) != len(estimates):
                break
            time.sleep(self.cfg.get("lagSeconds", 2))  # a draw: perhaps one of them has not seen the change yet
        if len(refusals) > len(estimates) or (self.careful and refusals and len(refusals) == len(estimates)):
            raise NotSent("reverted", refusals[0])
        return min(max(estimates[len(estimates) // 2] * 3 // 2, 100_000), 300_000) if estimates else 200_000

    def _send(self, data, sender):
        """(tx hash, block) once it is mined and has succeeded; NotSent otherwise.

        One node may lie about the transaction number, the price and the result, and another one may be away. So every node is
        believed about itself only: it gets the transaction with the number it names, at a higher price when it asks for one, until it
        says itself that this one was mined. Whoever lies keeps nobody but itself from working. A fact is what enough nodes say."""
        gas = self.gas_limit(data)
        price, cap, lowest = self.gas_price()
        wait, pause = self.cfg.get("confirmSeconds", 20), min(1, self.cfg.get("lagSeconds", 2))
        patience, wait = (wait, wait / 2) if self.brief else (4 * wait, wait)  # brief: the others may wait for an answer to something real
        moment, begin, rounds = wait / 4, time.monotonic(), 0
        lines, made, signed, errors = [Part(u, price) for u in self.nodes.urls], {}, {}, []  # made: tx -> number
        while True:
            self.beat = time.monotonic()
            self.ask_about(lines, made, 0.3 if rounds else 1.0)
            votes = [(ok, block, h) for line in lines for h, (ok, block) in line.mined.items()]
            sure = [x for x in votes if votes.count(x) >= self.nodes.enough]
            if sure:
                used = max(made[h] for _, _, h in sure)
                sender.nonce, sender.since = used + 1, time.monotonic()
                sender.waiting = {k: p for k, p in sender.waiting.items() if k[1] > used}
                return self.outcome(*max(sure))
            now = time.monotonic()
            done, working = [x for x in lines if x.done], [x for x in lines if not x.done and not x.spent and (x.held or x.said not in (None, "busy"))]
            if now - begin >= patience or (done and (now - begin >= wait or (not working and now - begin >= moment))) or (
                    not done and not working and rounds > 2):
                break
            trusted = sender.nonce if now - sender.since <= self.cfg.get("nonceTrustSeconds", 60) and now - begin < moment else 0
            named, due = sorted(x.count for x in lines if x.count is not None), {}
            for line in lines:
                if not line.done and not line.spent and named:
                    self.next_step(line, lines, max(named[(len(named) - 1) // 2] if line.count is None else line.count, trusted), (now, moment, rounds), (
                        lowest, cap), sender)
                    line.held = any(x is not line and x.at and not x.done and x.nonce < line.nonce and now - x.at < moment for x in lines)
                    if not line.spent and line.said != "taken" and not line.held:  # (a lower number may be the right one: that one first)
                        if (line.nonce, line.price) not in signed:
                            signed[line.nonce, line.price] = signed_transaction(self.key, self.cfg["chainId"], line.nonce, line.price, gas, self.vault, data)
                        due[line.url] = signed[line.nonce, line.price]
            if due:
                only = [k for k, line in enumerate(lines) if line.url in due]
                made.update({due[lines[k].url][1]: lines[k].nonce for k in only})

                def put(url):  # a refusal is an answer, too: nobody waits long for the others then
                    try:
                        return self.nodes.ask(url, "eth_sendRawTransaction", due[url][0]), None
                    except Exception as e:  # noqa: BLE001
                        return None, e
                for line, (answer, late) in zip([lines[k] for k in only], self.nodes.each(put, 1.0, only)):
                    answer, e = answer or (None, late)
                    line.said = self.word_for(answer, e, due[line.url][1])
                    if line.said == "taken":
                        line.at = time.monotonic()
                        sender.waiting[line.url, line.nonce] = line.price
                    elif e is not None:
                        errors.append(self.nodes.why(e)[:80])
            rounds += 1
            time.sleep(self.cfg.get("receiptPollSeconds", 0.5) if any(x.said == "taken" for x in lines) else pause)
        while len(sender.waiting) > 200:
            del sender.waiting[next(iter(sender.waiting))]
        if done:  # on one node's word: where they contradict each other, that is all that can be said
            self.sure = False
            if len({x.done[0] for x in done}) > 1:
                self.paid_for_nothing = True
                raise NotSent("unmined", f"the nodes contradict each other about {done[0].done[2]}")
            return self.outcome(*done[0].done)
        sender.nonce = 0
        if any(x.at for x in lines):
            raise NotSent("unmined", f"not mined (last tx {list(made)[-1]})")
        self.next_check = 0.0  # look at the balance soon, and say so if it is too low
        raise NotSent("unsent", "insufficient funds" if any(x.poor for x in lines) else "; ".join(sorted(set(errors)))[:240] or "no node took it")

    def outcome(self, ok, block, tx):
        if ok:
            return tx, block
        self.paid_for_nothing = True
        raise NotSent("reverted", f"{tx} was mined and failed")

    def ask_about(self, lines, made, grace):
        """Every node: its next transaction number for this key, and which of these transactions it has in a block. An answer that comes
        after the grace counts in the next round; without one a node is taken at its last word."""
        hashes, asked, of = list(made), time.monotonic(), {line.url: line for line in lines}

        def look(url):
            count = found = trouble = None
            try:
                count = small(self.nodes.ask(url, "eth_getTransactionCount", self.guardian, "latest"))
            except Exception as e:  # noqa: BLE001 - it may still answer the other question
                trouble = e
            try:
                found = {h: (small(rc["status"]) == 1, small(rc.get("blockNumber") or "0x0")) for h, rc in zip(hashes, self.nodes.ask_many(
                    url, [("eth_getTransactionReceipt", (h,)) for h in hashes])) if isinstance(rc, dict) and rc.get("status")} if hashes else {}
            except Exception as e:  # noqa: BLE001
                trouble = e
            if count is None and not found:
                raise trouble
            line = of[url]
            if asked >= line.heard:  # a later question may have been answered first
                line.heard, line.count = asked, line.count if count is None else count
                line.mined = line.mined if found is None else found
        self.nodes.each(look, grace)
        for line in lines:
            line.done = max(((ok, block, h) for h, (ok, block) in line.mined.items()), default=None)

    @staticmethod
    def word_for(answer, e, tx):
        """What a node says to a transaction, in one word."""
        text = str(e).lower() if e is not None else ""
        said = lambda *words: any(w in text for w in words)  # noqa: E731
        if (e is None and str(answer).lower() == tx) or said("already known", "already exists", "known transaction", "already imported"):
            return "taken"
        if said("nonce too low", "nonce is too low", "old nonce"):
            return "used"
        if said("underpriced", "fee too low", "price too low", "below", "less than block base fee"):
            return "cheap"
        return "poor" if said("insufficient funds") else "busy"

    def next_step(self, line, lines, number, times, prices, sender):
        """What this node gets next, going by what it has said itself: another number, another price, or the same once more."""
        (now, moment, rounds), (lowest, cap) = times, prices
        if line.said == "used":
            number = max(number, line.nonce + 1)
        gap = line.said == "taken" and line.nonce > number and now - line.at > moment  # taken for later: it waits for a number that nobody uses
        if line.nonce is None or number > line.nonce or gap:
            if line.at and not gap:  # used: probably by ours, and the receipt comes in a moment
                line.past = line.past or now
                if now - line.past < min(2, moment):
                    return
            line.numbers += 1
            line.spent = line.numbers > 3  # whoever names one number after the other only wants transactions
            line.nonce, line.said, line.at, line.past = number, None, None, None
            line.price = min(max(line.price, sender.waiting.get((line.url, number), 0) * 3 // 2), cap)  # an earlier one still waits there: outbid it
            return
        line.past = None
        if line.said == "cheap":
            others = [x for x in lines if x is not line]
            if any(x.at and not x.done and now - x.at < moment for x in others) or (rounds < 3 and any(x.said in (None, "busy") for x in others)):
                return  # another one has it, or had no time to say anything: this one voice does not raise the price yet
            line.too_low, line.price = line.price, max(line.price * 3, 10 ** 8)
        elif line.said == "poor":
            line.poor += 1
            line.too_high, line.price = line.price, min(lowest, line.price // 3)  # perhaps the balance is enough for a cheaper one
        elif line.said == "taken" and now - line.at > moment and line.raises < 4:
            line.raises, line.price, line.said = line.raises + 1, line.price * 2, None
        else:
            return
        if line.too_high and not line.too_low < line.price < line.too_high:
            line.price = (line.too_low + line.too_high) // 2
        line.spent = line.poor > 3 or line.price * 10 <= line.too_low * 11 or (line.too_low >= cap)
        line.price = max(1, min(line.price, cap))

    def is_mined(self, tx):
        """Do enough nodes say that it is in a block and has succeeded?"""
        votes = self.nodes.everywhere("eth_getTransactionReceipt", tx, parse=lambda rc: isinstance(rc, dict) and small(rc.get("status") or "0x0") == 1)
        return sum(bool(v) for v, e in votes if e is None) >= self.nodes.enough

    def act(self, actions):
        for a in actions:
            if a[0] == "alert":
                self.alert(a[1], a[2])
            elif a[0] == "cancel":
                self.cancel(a[1])
            elif a[0] == "panic":
                self.panic(a[1], a[2] if len(a) > 2 else None)

    @staticmethod
    def pause_after(tries):
        """Seconds until the next attempt: 15, 30, then every minute. Never longer, a timelock may be running out."""
        return min(15 * 2 ** (tries - 1), 60)

    def owe_panic(self, ops, certain=False):
        """A panic is due. `ops`: the changes that are the reason; None = something that has already happened. Reasons add up,
        and None always stays. A wave (more than one change) is a reason only if so many of them are real: `need`."""
        due = self.state["panicDue"] or {"tries": 0, "next": 0, "ops": [], "need": len(set(ops or [0])), "wave": False, "certain": False}
        if ops is None or due["ops"] is None:
            due.update(ops=None, certain=True)
        elif len(due["ops"]) < 300:
            due.update(ops=list(dict.fromkeys(due["ops"] + ops)), need=min(due["need"], len(set(ops))),
                       wave=due["wave"] or len(set(ops)) > 1)
        due["certain"] = due["certain"] or certain
        self.state["panicDue"] = due

    def panic(self, reason, ops=None):
        """Press panic now; if it does not go through it stays due."""
        tx, ok = self.send("panic()")
        now = time.time()
        self.state["actions"].append({"action": "panic", "reason": reason, "tx": tx, "ok": ok})
        if ok:
            self.state.update(panicked=True, panicDue=None, panicCheck=None if self.dry else now + 30, unexpected=[],
                              panicBlock=max(self.latest, self.mined_at),
                              panicOnce=None if self.sure else [tx, (self.state["panicOnce"] or ["", 0])[1] + 1])
            for o in self.state["open"].values():
                o["pressed"] = True
                if not o.get("survives") and o.get("announced"):
                    o.update(gone=now, next=now + 20, live=False, told=True)  # dead with this panic; sweep makes sure
        else:
            self.owe_panic(ops, certain=True)
            due = self.state["panicDue"]
            due["tries"] += 1
            due["next"] = now + self.pause_after(due["tries"])
            if due["tries"] > 3 and due["tries"] % 10:
                return self.save()  # tried every minute, reported every ten
        self.alert("critical", Msg("panic", reason=reason, result=Msg("panic_ok", tx=tx) if ok else Msg("panic_failed")))
        self.save()

    def cancel(self, op_id):
        o = self.state["open"].setdefault(op_id, {"tries": 0, "src": [], "announced": True, "fresh": True})
        o["tries"] = o.get("tries", 0) + 1
        o["pause"] = self.pause_after(o["tries"])
        o["next"] = time.time() + o["pause"]
        o["again"] = time.time() + 600
        o.pop("gone", None)
        self.save()
        live, since, real = True, max(self.latest, self.mined_at) + 1, self.is_real(o)
        # a node that has made up several changes already gets no more gas for a draw between it and another one
        self.careful, self.brief = not real and self.is_doubted(o["src"][0]), not real
        tx, ok = self.send("cancel(bytes32)", op_id)
        self.careful = self.brief = False
        if not real:
            self.served[o["src"][0]] = time.monotonic()
        for _ in range(3 if real and not o.get("guess") else 0):  # for what one node alone says, one try is enough for now
            if ok or self.why_not != "reverted":
                break
            # the vault says there is nothing to cancel: somebody was faster, or this node has not seen the change yet
            time.sleep(self.cfg.get("lagSeconds", 2))
            self.look_at_the_chain()
            live = self.is_live(op_id, since)
            if live is False or (live is None and self.paid_for_nothing):  # a draw, and every try costs gas: not at once
                break
            tx, ok = self.send("cancel(bytes32)", op_id)
        self.state["actions"].append({"action": "cancel", "id": op_id, "tx": tx, "ok": ok})
        if not ok and self.key and live is not False:
            self.look_at_the_chain()  # it may have been mined just after we stopped waiting
            live = self.is_live(op_id, since if self.why_not == "reverted" else 0)
        if not ok and self.paid_for_nothing and not real and live is not True:
            self.nobody_confirms(o["src"][0])
        if ok and self.sure:
            o["real"] = True  # the vault had it: it refuses to cancel what does not exist
        if ok and not self.sure:  # one node says so: does the vault still have the change?
            self.look_at_the_chain()
            live = self.is_live(op_id)
        if ok and (self.sure or (live is False and real)):
            o["told"] = True
            self.alert("critical" if tx else "info", Msg("stopped", id=op_id, tx=f" — tx {tx}" if tx else ""))
        elif ok:
            self.alert_seldom(f"mined once {op_id}", 600, "warning", Msg("mined_once", id=op_id))
        elif self.key and live is False:
            # a second Watchtower or the owner cancelled it first: nothing is wrong, so no panic (sweep looks again)
            if not o.get("told"):
                self.alert("info", Msg("already_gone", id=op_id))
            o["told"] = True
        elif self.key and live is None:
            if real:
                self.alert_seldom(f"unclear {op_id}", 600, "warning", Msg("unclear", id=op_id))
            if o["tries"] > 15:
                o["pause"] = 600  # two nodes that contradict each other for good: do not burn gas on it
                o["next"] = time.time() + 600
        elif not o.get("guess"):  # that alarm has been given, and the panic with it
            acts = after_failed_cancel(op_id, self.state)
            o["panicked"] = True
            if o["tries"] <= 3 or o["tries"] % 10 == 0 or len(acts) > 1:
                self.act(acts)
        self.save()

    def look_at_the_chain(self):
        try:
            self.latest = max(self.latest, self.nodes.head(self.ceiling()))
        except Exception:  # noqa: BLE001 - keep the last block we know
            pass

    def sweep(self, now=None, budget=None):
        """Do what is due, for a limited time; then the next blocks are read, whatever is left. First the vault is asked about
        everything on the list at once, so that a crowd of dead changes cannot hide a living one. Every unexpected change stays
        on the list until the vault itself no longer has it, asked twice."""
        now = now if now is not None else time.time()
        self.check_news(now)
        end = time.monotonic() + (budget or self.cfg.get("respondSeconds", 20))
        crowd = sum(bool(o.get("sure")) and not o.get("announced") and self.last_block_of(o) > max(self.state["panicBlock"], self.latest - 10_000, (
            self.state["floor"] or 0) - 1) for o in self.state["open"].values())
        if crowd > self.cfg.get("crowdOfChanges", 1000):  # dead or alive: somebody pays for these to hide one behind them
            self.owe_panic(None)
            self.state["panicDue"].update(next=0, reason=Msg("reason_burst", n=crowd))
        due, check, opened = self.state["panicDue"], self.state["panicCheck"], self.state["open"]
        for op_id in [k for k in opened if k in self.expected]:
            del opened[op_id]  # approved after all
        if due and due["ops"] is None and is_due(due["next"], now):  # something has happened already: nothing to look up
            self.panic(due.get("reason") or Msg("reason_retry"))
        elif not due and check and is_due(check, now):
            paused, once = self.is_paused(), self.state["panicOnce"]
            self.state["panicCheck"] = now + 30 if paused is None else None
            if once:  # the vault may have been paused before: only the transaction itself can tell
                if self.is_mined(once[0]):
                    self.state["panicOnce"] = once = None
            if paused is False:
                self.alert("critical", Msg("panic_lost"))
                self.panic(Msg("reason_retry"))
            elif once:
                self.alert("critical", Msg("panic_once"))
                self.state["panicOnce"] = None if once[1] >= 3 else once
                if once[1] < 3:
                    self.panic(Msg("reason_retry"))
        looked = self.look_at_the_list(now, end)
        self.panic_about_the_list(now)
        self.answer(looked, now, end)
        self.second_thoughts(now)

    @staticmethod
    def ready(o, now):
        return is_due(o.get("next", 0), now, o.get("pause", 60))

    @staticmethod
    def later(o, now, seconds):
        o["next"], o["pause"] = now + seconds, seconds

    def in_order(self):
        """The list, the most urgent first: what is certainly waiting (first what no panic ends), then what has been tried least."""
        opened = self.state["open"]
        keys = sorted(opened, key=lambda k: (not opened[k].get("live"), opened[k].get("tries", 0), not (
            opened[k].get("survives") and self.is_real(opened[k]))))
        return self.in_turn([(k, opened[k]) for k in keys if opened[k].get("fresh")]) + self.in_turn(
            [(k, opened[k]) for k in keys if not opened[k].get("fresh")])

    def about(self, due):
        """Those on the list that a panic is about: a wave concerns all of them."""
        opened = self.state["open"]
        return [k for k in opened if opened[k].get("announced")] if due["wave"] else [k for k in due["ops"] or [] if k in opened]

    def look_at_the_list(self, now, end):
        """Ask the vault about every change that is due, and say what is new and true. Returns those it was asked about."""
        opened, due, looked, gone = self.state["open"], self.state["panicDue"], set(), 0
        behind = set(self.about(due)) if due and is_due(due["next"], now) else set()
        for found in self.look_up([k for k in self.in_order() if k in behind or self.ready(opened[k], now)], end):
            tell = []
            for op_id, (live, _, survives, ready, own) in found.items():
                o = opened.get(op_id)
                if o is None:
                    continue
                looked.add(op_id)
                o["live"] = live
                if live is not False:
                    o.pop("gone", None)
                if live:
                    o["guess"] = own is None and bool(o.get("log"))
                    o["survives"], o["ready"], o["asked"] = survives, ready, True
                    o["own"] = self.removes_me(o["log"]) if o["guess"] else bool(own)
                    o["handover"] = bool(o.get("log")) and new_admin(decode_scheduled(o["log"])["data"]) and survives
                if not o.get("announced") and (live or (live is False and o["fresh"] and self.is_real(o))):
                    tell.append(op_id)  # also what is over already: somebody has done it
                if live is False:
                    if o["fresh"] and now - o.setdefault("gone", now) < 15:
                        self.later(o, now, 15)
                        continue
                    if op_id in tell:
                        continue
                    del opened[op_id]
                    if not self.is_real(o):
                        self.state["seen"][op_id] = "invented"  # or over before anybody else saw it: `check_news` finds out
                        continue
                    self.state["settled"][op_id] = {"log": o.get("log"), "src": o.get("src") or [], "at": now, "looks": 0}
                    if o.get("announced") and not o.get("told") and gone < 5 and not self.ended_by_our_panic(o):
                        gone += 1
                        self.alert("info", Msg("already_gone", id=op_id))
            self.announce(tell)
            if self.state["panicDue"] and self.panic_about_the_list(now, only_if_live=True):
                break  # it ends most of them
        return looked

    def ended_by_our_panic(self, o):
        return not o.get("survives") and self.last_block_of(o) <= self.state["panicBlock"]

    def second_thoughts(self, now):
        """A reorganisation can bring back a change that was cancelled, or drop the cancel, also some time later. So the vault is
        asked about everything that is settled once more after ten minutes and after an hour."""
        settled = self.state["settled"]
        for k in list(settled)[:-1000]:
            del settled[k]
        ask = [k for k, x in settled.items() if not 0 <= now - x["at"] < (600 if not x["looks"] else 3600)][:50]
        if not ask:
            return
        for found in self.look_up(ask):
            for k, (live, _, survives, ready, own) in found.items():
                x = settled[k]
                if live:
                    self.alert("critical", Msg("still_pending", id=k))
                    self.state["open"].setdefault(k, {"log": x["log"], "src": x["src"], "block": 0, "fresh": True, "announced": True, "tries": 0,
                                                      "next": 0, "survives": survives, "real": True, "ready": ready, "own": own})
                x["looks"] += live is not None
                if live or x["looks"] > 1:
                    del settled[k]

    def announce(self, ops):
        """Say what has been scheduled, count it, and note whether it is a reason for a panic."""
        opened = self.state["open"]
        blocks, when = sorted({opened[k]["log"]["blockNumber"] for k in ops if not opened[k]["fresh"]})[:20], {}
        if blocks:
            ask = lambda url: [small(b["timestamp"]) for b in self.nodes.ask_many(url, [("eth_getBlockByNumber", (b, False)) for b in blocks])]  # noqa: E731
            answers = [v for v, e in self.nodes.each(ask, grace=2) if e is None]
            for k, b in enumerate(blocks if answers else []):  # the middle one; without an answer they count as scheduled now
                when[b] = min(sorted(v[k] for v in answers)[len(answers) // 2], max(time.time(), self.nodes.time))
        for k in ops:
            opened[k]["announced"] = True
        self.react([(opened[k]["log"], when.get(opened[k]["log"]["blockNumber"], time.time()), opened[k]) for k in ops])

    def panic_about_the_list(self, now, only_if_live=False):
        """Press a panic that is due because of changes on the list, if one of them is really waiting. True: pressed."""
        due, opened = self.state["panicDue"], self.state["open"]
        if not due or due["ops"] is None or not is_due(due["next"], now):
            return False
        about = [opened[k] for k in self.about(due)]
        real = sum(self.is_real(opened[k]) if k in opened else self.state["seen"].get(k) != "invented" for k in due["ops"])
        unclear = any(o.get("live") is None and self.is_real(o) for o in about)
        if real >= due["need"] and (any(o.get("live") for o in about) or (unclear and due.get("doubts", 0) >= 3)):
            self.panic(due.get("reason") or Msg("reason_retry"), due["ops"])
            return True
        if only_if_live:
            return False
        open_question = any(o.get("live") is not False for o in about)
        if open_question and due.get("doubts", 0) < 3:
            due.update(doubts=due.get("doubts", 0) + 1, next=now + 5)
        else:
            self.state["panicDue"] = None
            if open_question:
                self.alert_seldom("panic unsure", 900, "warning", Msg("panic_unsure"))
            else:
                self.alert("info", Msg("panic_dropped"))
        return False

    def answer(self, looked, now, end):
        """Cancel what is waiting, of the changes the vault was just asked about. A cancel costs little and can do no harm, so what
        two nodes have reported is cancelled even when they cannot tell whether it is still waiting."""
        opened, tried = self.state["open"], 0
        crowd = sum(not o.get("tries") and not o.get("own") and not self.is_real(o) for o in opened.values()) > 5
        for op_id in [k for k in self.in_order() if k in looked]:
            o = opened.get(op_id)
            if o is None or o.get("live") is False:
                continue
            tries, live, doubts = o.get("tries", 0), o.get("live"), o.get("doubts", 0)
            if not live and not self.is_real(o) and o.get("denied") and 0 <= now - o.get("since", 0) < 10:
                self.later(o, now, 3)  # another node says that it is not true: give the rest a few seconds
                continue
            if not live and not o["fresh"] and not tries and doubts < 6:
                o["doubts"] = doubts + 1  # an old one, and nobody could tell: neither forget it nor raise an alarm yet
                self.later(o, now, 5)
                continue
            if not live and not self.is_real(o) and (crowd or tries) and not o.get("own") and doubts < (3 if tries else 6):
                o["doubts"] = doubts + 1
                self.later(o, now, 15)
                continue
            if not o.get("announced"):
                self.announce([op_id])
                if self.panic_about_the_list(now, only_if_live=True):
                    break
            if o.get("own"):  # the vault does not let this guardian cancel its own removal: a person must act, so say it again
                self.alert_seldom(f"own {op_id}", 300, "critical", self.own_removal(o))  # until the vault says it is over
                if self.state["panicked"]:
                    o["pressed"] = True
                elif live and not o.get("pressed") and not self.state["panicDue"]:  # confirmed only now
                    self.owe_panic([op_id])
                    self.state["panicDue"].update(next=0, reason=Msg("reason_own_removal"))
                if not o.get("guess") or not is_due(o.get("again", 0), now, 600):
                    self.later(o, now, 60)
                    continue  # else one try: if it was scheduled before this key was a guardian, the vault does let it cancel
            if self.state["panicDue"] and self.state["panicDue"]["certain"] and not o.get("survives"):
                continue  # a panic is due that ends it anyway: nothing may outbid that panic
            if tried and time.monotonic() > end:
                break
            self.beat = time.monotonic()
            if tries and self.dry:
                self.later(o, now, 15)
                continue
            if live and tries and (tries <= 3 or tries % 10 == 0):
                self.alert("critical", Msg("still_pending", id=op_id))
            tried += 1
            self.cancel(op_id)

    def own_removal(self, o):
        acts = decide(o["log"], {}, {"seen": {}, "unexpected": [], "panicked": True}, 0, {}, self.guardian, o.get("ready"), own=True)
        return next(a[2] for a in acts if a[2].key == "own_removal")

    def check_news(self, now):
        """What only one node has reported so far: do the others have it in the receipt of that transaction? Yes: it is certain.
        No, from two of them: it was made up. If they cannot tell, they are asked again: a change is answered all the same, an
        execution stays for an hour, anything else is said with that remark after a minute."""
        news, end = self.state["news"], time.monotonic() + self.cfg.get("newsBudgetSeconds", 2)
        kind_of = lambda n: EV_NAME[n["log"]["topics"][0]]  # noqa: E731
        first = {"OperationScheduled": 0, "OperationExecuted": 1}
        due = [k for k in self.in_turn(list(news.items())) if is_due(news[k].get("next", 0), now)]
        due.sort(key=lambda k: first.get(kind_of(news[k]), 2))
        for i in range(0, len(due), 50):
            if i and time.monotonic() > end:
                break
            self.beat, part = time.monotonic(), due[i:i + 50]
            for key, (yes, no) in zip(part, self.receipts([news[k]["log"] for k in part])):
                n, kind = news[key], kind_of(news[key])
                n["tries"], age = n.get("tries", 0) + 1, now - n["since"]
                n["next"] = now + min(3 * n["tries"], 30)
                if kind == "OperationScheduled" and event_id(n["log"]) in self.state["open"]:
                    self.state["open"][event_id(n["log"])]["denied"] = no > 0
                if yes >= self.nodes.enough:
                    self.certain(key)
                elif no >= self.nodes.enough and n["tries"] > 1:
                    self.made_up(key)
                elif kind in first and 0 <= age <= 3600:
                    continue
                elif kind not in first and 0 <= age < self.cfg.get("newsSeconds", 60):
                    continue
                else:
                    del news[key]
                    if kind == "OperationExecuted":
                        self.alert_seldom("unconfirmed", 600, "critical", Msg("unconfirmed", id=event_id(n["log"])))
                    elif kind != "OperationScheduled":
                        acts = decide(n["log"], self.expected, {"seen": dict(self.state["seen"]), "unexpected": [], "panicked": False}, now, self.policy, self.guardian)
                        self.say_alone(n["src"][0], [a for a in acts if a[0] == "alert" and a[1] != "info"])

    def made_up(self, key):
        """Two nodes have the block, and not this event."""
        n = self.state["news"].pop(key)
        kind, op_id, o = EV_NAME[n["log"]["topics"][0]], event_id(n["log"]), self.state["open"].get(event_id(n["log"]))
        self.nobody_confirms(n["src"][0])
        if kind == "OperationExecuted":
            self.alert_seldom("unconfirmed", 600, "critical", Msg("unconfirmed", id=op_id))
        elif kind == "OperationScheduled" and o:
            o.get("keys", {}).pop(key, None)
            if not o.get("keys") and not o.get("live") and not o.get("real") and not o.get("sure"):
                del self.state["open"][op_id]
                self.state["seen"][op_id] = "invented"

    def certain(self, key):
        """An event is a fact: two nodes have reported it, or have it in the receipt."""
        n, known = self.state["news"].pop(key), self.state["handled"].setdefault(key, [0, []])
        known[2:], lg, kind, op_id = [1], n["log"], EV_NAME[n["log"]["topics"][0]], event_id(n["log"])
        self.dirty = True
        if kind == "OperationScheduled" and op_id not in self.expected:
            self.note_change(lg, n["src"], key, True)
        elif kind == "OperationExecuted" and op_id not in self.expected and (
                self.state["seen"].get(op_id) != "expected" or op_id in self.state["used"]):
            self.executed(lg)
        else:
            if kind == "OperationScheduled":
                known = self.state["approved"].setdefault(op_id, {})
                known[key] = lg
                for k in list(known)[:-5]:
                    del known[k]
            self.react([(lg, n["since"], {"sure": True})])

    def executed(self, lg):
        """A change that nobody approved has been executed. It cannot be cancelled any more; the panic stops what comes next. Once for
        each: a node that comes back after days reports it again."""
        key = event_key(lg)
        op_id, block = event_id(lg), small(lg["blockNumber"])
        if key in self.state["answered"] or (abs(block - self.state["used"].get(op_id, -10 ** 9)) <= self.overlap and op_id not in self.state["open"]
                                             and self.state["seen"].get(op_id) != "unexpected"):
            return  # the last: a reorganisation has put another transaction with the same execution in its place
        self.state["answered"] = self.state["answered"][-999:] + [key]
        self.alert("critical", Msg("unapproved_executed", id=event_id(lg)))
        if small(lg["blockNumber"]) >= self.latest - self.overlap or not self.is_paused():  # else somebody has reacted
            self.owe_panic(None)
            self.state["panicDue"].update(next=0, reason=Msg("reason_unapproved"))

    def say_alone(self, source, alerts):
        """Alerts that only one node is the reason for: with that remark, and not more than a few an hour. What has a deadline has
        a share of its own, so that small events cannot use it up."""
        clock = time.monotonic()
        for a in alerts:
            urgent = getattr(a[2], "key", "") in URGENT
            lately = self.alone[source, urgent] = [t for t in self.alone.get((source, urgent), []) if clock - t < 3600]
            if len(lately) < (20 if urgent else 5):
                lately.append(clock)
                self.alert("critical" if urgent else "warning", Msg("one_node_says", node=source, what=a[2]))

    # -- reading the vault -----------------------------------------------------------------------
    def events(self, url, first, last, kinds):
        """Events of the vault from one node, one request, oldest first."""
        part = self.nodes.ask(url, "eth_getLogs", {"address": self.vault, "fromBlock": hex(first), "toBlock": hex(last),
                                                   "topics": [[EV[k] for k in kinds]]}) or []
        if len(part) > 5000:
            raise OSError("node error: too long a list of events")
        return sorted((self.plain(lg, first, last) for lg in part), key=lambda lg: (small(lg["blockNumber"]), small(lg.get("logIndex") or "0x0")))

    def plain(self, lg, first, last):
        """An event checked and reduced to what counts, written the same way whichever node it comes from."""
        out = {k: lg.get(k) for k in ("blockNumber", "logIndex")}
        out.update(topics=[str(t).lower() for t in lg["topics"]], data=str(lg["data"]).lower(), transactionHash=str(lg.get("transactionHash")).lower())
        if well_formed(out) and not (first <= small(lg["blockNumber"]) <= last and str(lg.get("address")).lower() == self.vault):
            raise BadAnswer("node error: an event nobody asked for")
        out["data"] = shortened(out["data"])
        if lg.get("removed"):
            out["removed"] = True
        return out

    def rest(self, url, at_least=5):
        """Leave a node alone for a few seconds, each time twice as long (at most ten minutes): it may have had only a hiccup."""
        seconds = min(max(at_least, 2 * self.resting.get(url, (0, 0))[1]), 600)
        self.resting[url] = time.monotonic() + seconds, seconds

    def pieces(self, url, start, end, what="now", kinds=None):
        """Read a block range from one node: yields (what, first block, last block, events), oldest first. A range it refuses is
        split, down to single blocks, and what it accepts is remembered (public nodes differ: 5,000 blocks, or 10). Only a range
        that it has accepted before, or a single block, can be a crowd of events. Runs beside the main loop. Only failures to
        read the present (`what` = "now") make the node rest: the past can wait, and must not use up what it allows for the
        present."""
        waits, most, clock = [1, 2, 4], self.cfg.get("logRangeBlocks", 5000), time.monotonic
        while start <= end:
            unread = []
            stop = min(start + self.range_of.get(url, most) - 1, end)
            size = stop - start + 1
            try:
                logs = self.events(url, start, stop, kinds or EV)
                if size > self.takes.get(url, (0, 0))[0] or clock() > self.takes[url][1]:
                    self.takes[url] = size, clock() + 3600
                limit, until = self.limit_of.get(url, (most, 0))
                self.range_of[url] = min(2 * self.range_of.get(url, most), limit if clock() < until else most)
            except Exception as e:  # noqa: BLE001 - too much for this node, or it does not serve events at all
                if getattr(e, "code", None) == 429:  # too many requests: smaller ones would only be more of them
                    if what == "now" and waits:
                        self.stop.wait(waits.pop(0))
                        continue
                    if what == "now":
                        self.rest(url, 20)
                    raise
                try:
                    if isinstance(e, BadAnswer):
                        raise
                    taken, until = self.takes.get(url, (0, 0))
                    if clock() > until:  # nothing known about it: does it serve events at all?
                        self.events(url, max(start - 1000, 0), max(start - 1000, 0), ["OperationScheduled"])
                        taken = 1
                        self.takes[url] = 1, clock() + 3600
                    if size > max(taken, 1):
                        self.range_of[url] = size // 2
                        self.limit_of[url] = size // 2, clock() + 3600
                        continue
                    logs, unread, crowd = self.crowded(url, start, stop, kinds)
                except Exception:  # noqa: BLE001 - this node does not serve events now
                    for known in (self.range_of, self.limit_of, self.takes):
                        known.pop(url, None)
                    if what == "now":
                        self.rest(url, 60 if isinstance(e, BadAnswer) else 5)
                    raise
                if crowd:
                    yield "crowd", start, stop, []
                for block in unread:
                    yield "unread", block, block, []
            yield what, start, stop, logs
            start = stop + 1

    def crowded(self, url, start, stop, kinds):
        """A few blocks hold more events than this node lists. One stolen key can do that for a few dollars, to hide a change
        among them. What matters is asked for alone, down to single blocks, and in the end from the block's receipts. Returns
        (events, blocks that could not be read, was it a crowd?)."""
        self.events(url, max(start - 1000, 0), max(start - 1000, 0), ["OperationScheduled"])  # does it serve events at all?
        try:
            return self.events(url, start, stop, kinds or EV), [], False  # it was only a hiccup
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", None) == 429:
                raise
        unread = []

        def ask(first, last):
            try:
                return self.events(url, first, last, kinds or SCARCE)
            except Exception as e:  # noqa: BLE001
                if isinstance(e, BadAnswer) or getattr(e, "code", None) == 429:
                    raise
            if first < last:
                half = (first + last) // 2
                return ask(first, half) + ask(half + 1, last)
            try:
                return self.events(url, first, first, ["OperationScheduled"])
            except Exception as e:  # noqa: BLE001
                if getattr(e, "code", None) == 429:
                    raise
            try:
                return [self.plain(lg, first, first) for rc in self.nodes.ask(url, "eth_getBlockReceipts", hex(first)) for lg in rc["logs"]
                        if str(lg["address"]).lower() == self.vault and lg["topics"] and str(lg["topics"][0]).lower() in EV_NAME]
            except Exception as e:  # noqa: BLE001
                if getattr(e, "code", None) == 429:
                    raise
                unread.append(first)
                return []
        return ask(start, stop), unread, True

    def start_reading(self, r, deep):
        """Let a reader read on from where it was (a little further back: reorganisations, slow nodes; `deep`: much further). After
        a long time off, the present comes first and the blocks in between are read beside it."""
        known, done, back = self.state["read"].get(r.name), self.state["lastBlock"], self.state["lookBack"]
        span = self.range_of.get(r.url, 5000)  # a node that takes only a few blocks at once is not read so far back each time
        overlap, recheck = min(self.overlap, max(20, 4 * span)), min(self.recheck, 40 * span)
        if known is not None:
            start = known + 1 - overlap
        else:  # the first time from this node
            start = min(self.latest if done is None else done + 1 - self.overlap, back["from"] + 1 if back else self.latest)
        if start < self.latest - 20_000:
            gap = self.state["gaps"].setdefault(r.name, {"next": 0, "until": start})
            gap.update(next=self.latest - self.recheck - 1, until=max(min(gap["until"], start), 0))
            start = self.latest - self.recheck
            self.state["read"][r.name] = start - 1
        if deep or known is None:
            start = min(start, self.latest - (recheck if known is not None else self.recheck))
        start, ceiling, top = max(start, 0), self.ceiling(), self.nodes.heads.get(r.url)
        clock = time.monotonic()
        again = [b for (b, host), (n, since) in list(self.strikes.items()) if host == r.host and n == 1 and self.cfg.get("unreadSeconds", 60) < clock - since < 900][:3]
        r.busy, r.next = True, clock + (120 if self.is_doubted(r.host) else self.cfg.get("otherNodesSeconds", 30))
        r.present.clear()

        def run():
            try:
                newest = top if top is not None else self.nodes.newest(r.url)[0]
                if ceiling is not None and newest > ceiling:
                    raise OSError("stale: an impossible block number")
                for piece in self.pieces(r.url, start, newest):
                    r.found.put(piece)
                for block in again:  # it could not be listed a minute ago
                    try:
                        logs, unread, _ = self.crowded(r.url, block, block, None)
                    except Exception as e:  # noqa: BLE001 - an old block must not spoil the reading of the present
                        say(f"  (block {block} through {r.host}: {self.nodes.why(e)})")
                        break
                    r.found.put(("unread" if unread else "again", block, block, logs))
                r.top, r.error, r.ok_at = newest, None, time.monotonic()
                self.resting.pop(r.url, None)
            except Exception as e:  # noqa: BLE001 - the other nodes go on
                r.error = e
                say(f"  (events through {r.host}: {self.nodes.why(e)})")
            finally:
                r.busy = False
                r.present.set()

        def give_up(e):
            r.error, r.busy = e, False
            r.present.set()
        aside(run, give_up)

    def start_looking_back(self, r):
        """Read a little of what is missing, beside the present: the blocks this node was not read for after a long time off, then,
        after a first start, the past."""
        gap, back, latest = self.state["gaps"].get(r.name), self.state["lookBack"], self.latest
        by = back["by"].get(r.name) if back else None
        if r.back_busy or time.monotonic() < r.back_next or not self.fine(r) or not (gap or (back and not (by and by["next"] < by["until"]))):
            return
        r.back_busy = True

        def run():
            try:
                what, part = ("gap", gap) if gap else ("past", by)
                if part:
                    last, until = part["next"], part["until"]
                else:
                    last, until = back["from"], self.look_back_to(r.url, latest)
                    r.found.put(("until", last, until, []))
                end = time.monotonic() + 1
                while last >= until and time.monotonic() < end:
                    first, logs = max(until, last - 4999), []
                    for kind, a, b, some in self.pieces(r.url, first, last, what, SCARCE if gap else ["OperationScheduled"]):
                        logs += some
                        if kind != what:
                            r.found.put((kind, a, b, []))
                    r.found.put((what, first, last, logs))
                    last = first - 1
                    if r.gently:
                        r.back_next = time.monotonic() + 10
                        break
                r.back_pause = 0
            except Exception as e:  # noqa: BLE001 - the present matters more; go on later
                r.gently = r.gently or getattr(e, "code", None) == 429  # a node with a small limit: one request at a time
                r.back_pause = min(max(10, 2 * r.back_pause), 600)
                r.back_next = time.monotonic() + r.back_pause
                say(f"  (looking back through {r.host} stopped: {self.nodes.why(e)}; again in {r.back_pause} s)")
            finally:
                r.back_busy = False
        aside(run, lambda e: setattr(r, "back_busy", False))

    def look_back_to(self, url, latest):
        """The oldest block that can hold a change still waiting: the longest wait is 3 x the delay, and it stays executable for
        14 days more. With a number in "startBlock" (the vault's creation) that block. Each node is asked for itself, so a wrong
        answer only changes how far that one node is read."""
        first = self.cfg.get("startBlock", "latest")
        if first != "latest":
            return int(first)
        delay = self.nodes.ask(url, "eth_call", {"to": self.vault, "data": selector("delay()")}, "latest", parse=num)
        when = lambda n: self.nodes.ask(url, "eth_getBlockByNumber", hex(n), False, parse=lambda b: small(b["timestamp"]))  # noqa: E731
        latest = min(latest, self.nodes.newest(url)[0])
        sample = min(latest, 1000)
        per_block = max((when(latest) - when(latest - sample)) / max(sample, 1), 0.05)
        return max(0, latest - int((3 * max(delay, 86_400) + 14 * 86_400) / per_block))

    def looked_back(self):
        """The past is done when every node that works has been read, or the others have got nowhere for half an hour."""
        back, clock = self.state["lookBack"], time.monotonic()
        if not back:
            return
        done = [n for n, b in back["by"].items() if b["next"] < b["until"]]
        working = [r for r in self.readers if clock - self.nodes.heard.get(r.url, -1e9) < self.nodes.dead_after and r.name not in done]
        if done and not any(clock - max(r.back_moved, self.started) < 1800 for r in working):
            self.state["lookBack"] = None
            block = max(back["by"][n]["until"] for n in done)
            if len(done) >= self.nodes.enough:
                self.alert("info", Msg("looked_back", block=block))
            else:
                self.alert("warning", Msg("looked_back_alone", block=block, node=done[0]))

    def fine(self, r):
        """Has this node been read up to the present, a moment ago?"""
        return r.error is None and r.ok_at is not None and time.monotonic() - r.ok_at < 90 and r.top >= self.latest - self.nodes.max_lag

    def read(self, deep):
        """Read the newest blocks: from the current node every time, from every other one each half minute, and from all at once
        when one node alone has reported something new, when the current one is slow or fails, or when they do not agree where the
        chain is. Returns what is wrong if no node could be read."""
        for k, r in enumerate(self.readers):  # a node that makes things up is not the current one if there is a better one
            if self.is_doubted(self.readers[self.nodes.i].host) and self.fine(r) and not self.is_doubted(r.host):
                self.nodes._use(k, "node error: it reports events that no other node knows")
        current, others = self.readers[self.nodes.i], [r for k, r in enumerate(self.readers) if k != self.nodes.i]
        clock = time.monotonic()
        asleep = lambda r: time.monotonic() < self.resting.get(r.url, (0, 0))[0] or self.nodes.urls.index(r.url) in self.nodes.silent  # noqa: E731

        def start(readers):
            for r in readers:
                if not r.busy:
                    self.collect(r)
                    self.start_reading(r, deep)

        def wait(readers, seconds, enough):
            end = time.monotonic() + seconds
            for r in readers:
                while r.busy and time.monotonic() < end and not enough():
                    r.present.wait(min(0.05, max(0.001, end - time.monotonic())))
                self.collect(r)
        start([r for r in [current] + others if not asleep(r) and (
            r is current or deep or clock >= r.next or (self.nodes.split and clock >= r.next - 20))])
        wait([current], 2, lambda: False)
        if self.hurry or not self.fine(current) or current.busy:
            self.hurry = False
            start([r for r in others if not asleep(r)])
        wait(others, self.cfg.get("besideSeconds", 0.3), lambda: False)
        if not any(self.fine(r) for r in self.readers):
            start([r for r in self.readers if r.error is None or asleep(r)])  # also those that have just refused
            wait(self.readers, 10, lambda: any(self.fine(r) for r in self.readers))
        if self.state["lookBack"] or self.state["gaps"]:
            for r in self.readers:
                if not asleep(r):
                    self.start_looking_back(r)
        good = [r for r in self.readers if self.fine(r)]
        if not good:
            return next((r.error for r in [current] + others if r.error), OSError("node error: no answer in time"))
        reached = max(self.state["read"].get(r.name, 0) for r in good)
        self.state["lastBlock"] = max(self.state["lastBlock"] or 0, min(reached, self.latest))
        since = time.monotonic() - self.cfg.get("crossCheckSeconds", 300)  # a short pause of a node is no reason for an alert
        if deep and len(self.nodes.urls) > 1 and not any(r is not good[0] and max(r.ok_at or 0, self.started) > since for r in self.readers):
            self.alert_seldom("cross-check", 6 * 3600, "warning", Msg("no_cross_check", node=good[0].host))
        return None

    def collect(self, r):
        """Take what a reader has found so far. True if there was anything."""
        got, back = False, self.state["lookBack"]
        while True:
            try:
                what, first, last, logs = r.found.get_nowait()
            except queue.Empty:
                return got
            if what == "until":
                if back:
                    back["by"][r.name] = {"next": first, "until": last}
                    r.back_moved = time.monotonic()
                continue
            if what in ("crowd", "unread"):
                self.too_much(what, first, r.host)
                continue
            if what == "again":  # this time it could be listed
                self.strikes.pop((first, r.host), None)
            got = got or bool(logs)
            again = self.handle(logs, r.host)
            if what in ("past", "gap"):
                part = self.state["gaps"].get(r.name) if what == "gap" else back and back["by"].get(r.name)
                if part and again is None and last == part["next"]:  # else this part is read once more
                    part["next"], r.back_moved = first - 1, time.monotonic()
                    if what == "gap" and part["next"] < part["until"]:
                        del self.state["gaps"][r.name]
                continue
            known = self.state["read"].get(r.name)
            if again is not None:
                self.state["read"][r.name] = again - 1 if known is None else min(known, again - 1)
            elif known is None or first <= known + 1:
                self.state["read"][r.name] = max(-1 if known is None else known, last)

    def too_much(self, what, block, host):
        """A node could not list everything in some blocks. It counts when enough nodes say so: one alone may just be failing. A
        block that nobody can list, now and a minute later, may hide a change, and somebody has paid for that: one panic ends
        whatever is in it."""
        clock = time.monotonic()
        if what == "crowd":
            hosts = self.crowds.setdefault(what, {})
            hosts[host] = clock
            if sum(clock - t < 900 for t in hosts.values()) >= self.nodes.enough:
                self.alert_seldom("flooded", 900, "critical", Msg("flooded", node=host))
            return
        n, since = self.strikes.get((block, host), (0, clock))
        if n and clock - since <= self.cfg.get("unreadSeconds", 60):
            return
        self.strikes[block, host] = n + 1, since
        if sum(b == block and k > 1 for (b, _), (k, _) in self.strikes.items()) >= self.nodes.enough and f"unread {block}" not in self.quiet_until:
            self.alert_seldom(f"unread {block}", 30 * 86_400, "critical", Msg("unread_block", block=block))
            if block >= (self.state["floor"] or 0):
                self.owe_panic(None)
                self.state["panicDue"].update(next=0, reason=Msg("reason_unread"))
        while len(self.strikes) > 1000:
            self.strikes.pop(next(iter(self.strikes)))

    def handle(self, logs, source=None):
        """Take note of new events and of the node that reported them. Returns the first block that must be read again from this
        node because its part of the list is full (None: everything was noted). No node is asked here and nothing is sent: what
        has to be done is written to disk, and `sweep` does it.

        One event is one transaction and one content: only nodes that say exactly the same confirm each other. What two of them say
        is a fact. What one says alone goes to `news`, where the others are asked for the receipt; a change is put on the list all
        the same, so that nothing waits for that. Nothing one node says marks an event as done."""
        again, enough, alone = None, self.nodes.enough, None
        for lg in logs:
            self.beat = time.monotonic()
            block, key, kind, op_id = small(lg["blockNumber"]), event_key(lg), EV_NAME[lg["topics"][0]], event_id(lg)
            change = kind == "OperationScheduled" and op_id not in self.expected
            if lg.get("removed") or (block < self.state["floor"] and not change):
                continue
            known = self.state["handled"].get(key)
            if known is not None and (len(known) > 2 or not source or source in known[1]):
                continue
            src = list(dict.fromkeys((known[1] if known else self.no_room.get(key, ([], None))[0]) + ([source] if source else [])))
            sure = not source or len(src) >= enough
            if not sure:
                if not self.is_doubted(source):
                    self.hurry = True  # what do the other nodes say?
                alone = self.claims(source) if alone is None else alone
                if alone[not change] >= self.room(source):
                    if alone[not change] >= self.MOST_CLAIMS:
                        self.alert_seldom("queue full", 900, "critical", Msg("queue_full", node=source, n=self.MOST_CLAIMS))
                    if kind not in CHEAP:  # small events beyond that are not told one by one; nothing else is left out
                        self.no_room[key] = src, lg
                        again = block if again is None else min(again, block)
                    continue
                alone[not change] += 1
            self.no_room.pop(key, None)
            self.dirty = True
            self.state["handled"][key] = [block, src]
            self.state["news"][key] = {"log": lg, "src": src, "since": time.time(), "tries": 0, "next": 0}
            if sure:
                self.certain(key)
            elif change:
                self.note_change(lg, src, key, False)
        while len(self.no_room) > 10_000:
            self.no_room.pop(next(iter(self.no_room)))
        return again

    def let_in(self):
        """There may be room again for what had to wait: the newest first, it has the most time left to do harm."""
        for source in {src[0] for src, _ in self.no_room.values()}:
            room = self.room(source) - self.claims(source)[0]
            mine = [lg for src, lg in self.no_room.values() if src == [source]]
            if room > 0:
                self.handle(sorted(mine, key=lambda lg: small(lg["blockNumber"]))[-room:], source)

    def note_change(self, lg, src, key, sure):
        """Put a change on the list, or add what is new to it: who has reported it, in which blocks, and whether that is certain.
        What one node says never replaces what is certain."""
        op_id, block, opened = event_id(lg), small(lg["blockNumber"]), self.state["open"]
        op = decode_scheduled(lg)
        o = opened.get(op_id)
        if o is None:
            o = opened[op_id] = {"log": lg, "fresh": False, "src": [], "keys": {}, "next": 0, "tries": 0, "since": time.time(),
                                 "survives": survives_panic(lg)}
        keys = o.setdefault("keys", {})
        before = sum(certain for _, certain in keys.values())
        repeated = sure and not (keys.get(key) or [0, 0])[1] and before  # scheduled once more, after a cancel
        keys[key] = [block, int(sure)]
        for k in [k for k, x in keys.items() if not x[1]][:-20] + [k for k, x in keys.items() if x[1]][:-50]:
            del keys[k]
        o["src"] = list(dict.fromkeys((o.get("src") or []) + src))
        o["fresh"] = o.get("fresh") or (block >= self.state["floor"] and block >= self.latest - self.overlap)
        if not o.get("live"):  # the earliest time anybody has named, until the vault itself says it
            o["ready"] = min(o.get("ready") or op["readyAt"], op["readyAt"])
        if sure:
            o["log"], o["sure"] = lg, True
            self.state["settled"].pop(op_id, None)
        o.pop("gone", None)
        if repeated:
            o["rounds"] = o.get("rounds", 1) + 1
            o.update(tries=0, next=0, live=None)  # the last cancel worked; this is a new one
        if new_admin(op["data"]) and not o.get("live"):  # until the vault itself says it
            o["survives"] = o["handover"] = not o.get("sure") or self.from_recovery(o["log"])  # `by` is only a node's word
        if repeated:
            if not o.get("handover") and not o.get("own") and o["rounds"] % self.policy.get("panicAfterUnexpectedPerHour", 3) == 0:
                self.owe_panic([op_id])  # the same change again and again counts like several
                self.state["panicDue"].update(next=0, reason=Msg("reason_burst", n=o["rounds"]))
        if not o.get("tries") or o.get("live") is False:
            o["next"] = 0

    def from_recovery(self, lg):
        """Is this new admin the recovery key's (`recoverAdmin`)? The vault itself marks it (a panic does not end it); while or when
        the vault does not have it, its event says who scheduled it. One scheduled with the admin key is a change like any other.
        If no two nodes can name the recovery key, it is taken for the recovery key's."""
        now = time.monotonic()
        if self.recovery is None or now > self.recovery[1]:
            answers = [v for v, e in self.nodes.everywhere("eth_call", {"to": self.vault, "data": selector("recovery()")}, "latest", parse=num) if e is None]
            best = max(answers, key=answers.count, default=None)
            if best is not None and answers.count(best) >= self.nodes.enough:
                self.recovery = (best, now + 600)
            elif self.recovery is None:
                return True
        return int(decode_scheduled(lg)["by"], 16) == self.recovery[0]

    def react(self, events):
        """Decide about events [(event, when, who reported it and what the vault says)], say it, and note what has to be done."""
        if not events:
            return
        alerts, self.dirty = [], True
        for lg, when, x in events:
            try:  # one odd event must not take the next one with it
                kind, op_id = EV_NAME[lg["topics"][0]], event_id(lg)
                state = self.state
                if kind == "OperationScheduled" and x.get("live") is False and self.ended_by_our_panic(x):
                    state = {"seen": self.state["seen"], "unexpected": [], "panicked": True}  # no reason for another panic
                acts = decide(lg, self.expected, state, when, self.policy, self.guardian, x.get("ready"), bool(x.get("handover")),
                              x.get("own") if x.get("asked") else None)
                if kind == "RecoverySet":
                    self.recovery = None
                if kind == "OperationExecuted" and self.expected.pop(op_id, None):
                    self.approval_used(op_id, event_key(lg), small(lg["blockNumber"]))
                if op_id in self.state["open"] and any(getattr(a[2], "key", "") == "own_removal" for a in acts if a[0] == "alert"):
                    # its own removal: watched, not cancelled. `guess`: nobody but the call itself says so yet
                    self.state["open"][op_id].update(own=True, told=True, guess=bool(x.get("guess") or not x.get("asked")))
                if kind == "Unpaused":
                    self.state["panicCheck"] = None  # the owner has decided; the panic before it is history
                if kind == "OperationExecuted" and any(a[0] == "panic" for a in acts):
                    acts = []  # `executed` says it
                for a in acts:
                    if a[0] == "alert" and not self.is_real(x):
                        self.say_alone(x["src"][0], [a])
                    elif a[0] == "alert":
                        alerts.append(a)
                    elif a[0] == "panic":
                        self.owe_panic(a[2])
                        self.state["panicDue"].update(next=0, reason=a[1])
            except Exception as e:  # noqa: BLE001
                say(f"  (an event could not be read: {failure_reason(e)})")
        rank = lambda a: (getattr(a[2], "key", "") != "own_removal", getattr(a[2], "key", "") not in URGENT, getattr(a[2], "key", "") not in LOUD)  # noqa: E731
        loud = sorted((a for a in alerts if getattr(a[2], "key", "") in URGENT + LOUD), key=rank)
        rest = [a for a in alerts if a not in loud]
        clock = time.monotonic()
        self.said_lately = [t for t in self.said_lately if clock - t < 600]
        room = min(10, max(0, 60 - len(self.said_lately)))  # a flood must not bury what matters
        self.said_lately += [clock] * len(rest[:room])
        for a in loud[:20] + rest[:room]:
            self.alert(a[1], a[2])
        hidden = max(0, len(loud) - 20) + max(0, len(rest) - room)
        if hidden:
            self.alert_seldom("more events", 60, "critical", Msg("more_events", n=hidden))

    def approval_used(self, op_id, key, block):
        """An approval is for one time. Data and salt are public: whoever holds the admin key can schedule exactly the same again in
        the very next transaction, and that may be known here before the execution is. So everything that has been taken for
        the approved one and is more than one scheduling, or not older than the execution, is looked at now: the vault says whether it
        is waiting."""
        self.state["used"][op_id] = block
        for k in list(self.state["used"])[:-1000]:
            del self.state["used"][k]
        self.state["answered"] = self.state["answered"][-999:] + [key]  # a node that comes back after days reports it again
        known = self.state["approved"].pop(op_id, {})
        if len(known) > 1 or any(small(x["blockNumber"]) >= block for x in known.values()):
            again, lg = max(known.items(), key=lambda x: small(x[1]["blockNumber"]))
            self.note_change(lg, [], again, True)
            self.state["open"][op_id]["fresh"] = False  # it may also be one that the owner had cancelled: no alarm before the vault has it
        for k, n in list(self.state["news"].items()):
            if EV_NAME[n["log"]["topics"][0]] == "OperationScheduled" and event_id(n["log"]) == op_id:
                self.note_change(n["log"], n["src"], k, False)

    def ceiling(self):
        """No chain grows faster than 20 blocks a second: a higher number is a node's mistake or a lie."""
        head, at = self.state["headAt"] or (0, 0)
        if not head or at > time.time() + 60:
            return None  # nothing to go by yet, or this computer's clock was wrong when it was written
        return head + 5000 + int(20 * (time.time() - at))

    def settle_floor(self, latest):
        """The block it started at; changes scheduled before it and still waiting are looked for further back. At the first poll perhaps
        only one node answers, and it may name any number: that is put right as soon as enough nodes say where the chain is."""
        s, now = self.state, time.time()
        sure = self.nodes.agreed >= self.nodes.enough
        floor, at = s["floor"], s["floorAt"]
        wrong = floor is not None and sure and ((floor > latest + 5000 and (at is not None or not self.nodes.all_stale)) or (at is not None and latest - floor > 5000 + 20 * max(0, now - at)))
        if floor is None or wrong:
            if wrong:
                s.update(lastBlock=None, read={}, gaps={})
            s["floor"], s["lookBack"] = latest + 1, {"from": max(0, latest - self.recheck) - 1, "by": {}, "since": now}
            s["floorAt"] = None if sure else now
        elif sure:
            s["floorAt"] = None

    def name_the_dead(self):
        """An owner who has configured three nodes should know when only two are left."""
        now, urls = time.monotonic(), self.nodes.urls
        dead = [u for u in urls if now - self.nodes.useful.get(u, self.nodes.born) > self.nodes.dead_after]
        for u in dead:
            self.alert_seldom(f"dead {u}", 86_400, "warning", Msg("node_dead", node=host_of(u), minutes=round(self.nodes.dead_after / 60), left=len(
                urls) - len(dead), n=len(urls)))

    def poll(self):
        trouble = None
        try:
            self.latest = latest = self.nodes.head(self.ceiling())
        except Exception as e:  # noqa: BLE001 - raised below: what is known already must still be answered
            trouble = e
        if trouble is None:
            if self.nodes.agreed >= min(2, len(self.nodes.urls)) and not self.nodes.all_stale:  # one node that names a low number would shut out the honest ones for good
                self.state["headAt"] = [latest, time.time()]
            if self.nodes.all_stale:
                self.alert_seldom("stale", 1800, "critical", Msg("chain_stale", age=self.nodes.all_stale))
            if self.nodes.clock_behind:
                self.alert_seldom("clock", 6 * 3600, "warning", Msg("clock_behind", age=self.nodes.clock_behind))
            self.name_the_dead()
            self.settle_floor(latest)
            deep = is_due(self.next_recheck, time.time(), 900)
            if deep:
                self.next_recheck = time.time() + 60 * self.cfg.get("recheckMinutes", 3)
            trouble = self.read(deep)
        if self.dirty:
            self.save()  # what has to be done is on disk before it is done
        self.sweep()
        self.let_in()
        if [r for r in self.readers if self.collect(r)] or self.dirty:  # what the slower nodes have found meanwhile
            self.save()
            self.sweep()
        if trouble:
            raise trouble
        self.looked_back()
        reach = [self.state["lastBlock"], *self.state["read"].values()]
        keep = max(min(reach) - 2 * (self.recheck + self.overlap), latest - 210_000)
        parts = [*(self.state["lookBack"] or {"by": {}})["by"].values(), *self.state["gaps"].values()]
        keep = min([keep] + [part["next"] - 5000 for part in parts])  # what is read again must be known again
        self.state["handled"] = {k: b for k, b in self.state["handled"].items() if b[0] >= keep}
        for k in list(self.state["seen"])[:-5000]:
            del self.state["seen"][k]
        self.state["aliveAt"] = time.time()
        self.save()

    def has_role(self):
        answers = self.nodes.everywhere("eth_call", {"to": self.vault, "data": selector("isGuardian(address)") + word(self.guardian)},
                                        "latest", parse=num)
        votes = [v == 1 for v, e in answers if e is None]
        if not votes:
            raise answers[0][1]
        return 2 * sum(votes) >= len(votes)  # a draw is no reason for an alarm

    def check_guardian(self, now=None):
        """Every hour: is the key still a guardian, and can it pay for a transaction?"""
        now = now if now is not None else time.time()
        if not self.guardian or not is_due(self.next_check, now, 3600):
            return
        role = self.has_role()
        balance = self.nodes.middle("eth_getBalance", self.guardian, "latest")
        self.next_check = now + 3600
        if not role and not self.role_lost:
            self.alert("critical", Msg("not_guardian", guardian=self.guardian))
        self.role_lost = not role
        minimum = int(self.cfg.get("minGasBalance", 0.005) * 10 ** 18)
        show = lambda wei: f"{wei / 10 ** 18:.6f}"  # noqa: E731
        if balance < minimum:
            self.next_check = now + 600
            if not self.gas_low or now - self.gas_low >= 86_400:  # once, then daily
                self.gas_low = now
                self.alert("critical" if balance == 0 else "warning",
                           Msg("low_gas", guardian=self.guardian, balance=show(balance), minimum=show(minimum)))
        elif self.gas_low:
            self.gas_low = 0
            self.alert("info", Msg("gas_ok", guardian=self.guardian, balance=show(balance)))

    # -- main loop -------------------------------------------------------------------------------
    def hello(self):
        role = bool(self.guardian) and self.has_role()
        self.role_lost = bool(self.guardian) and not role
        self.alert("info" if role else "warning",
                   Msg("watching", vault=self.vault, chain=self.cfg["chainId"], guardian=self.guardian or "none",
                       confirmed=Msg("guardian_ok") if role else Msg("guardian_bad"), n=len(self.expected),
                       mode=Msg("mode_dry") if self.dry else Msg("mode_live")), force=True)

    def run(self, once=False):
        failures, greeted = 0, False
        if self.reset_from:
            self.alert("critical", Msg("state_reset", file=os.path.basename(self.reset_from)), force=True)
        try:
            while not self.stop.is_set():
                self.beat = time.monotonic()
                try:
                    if not greeted:
                        try:
                            self.hello()
                            greeted = True
                        except Exception as e:  # noqa: BLE001 - watching comes first
                            say(f"  (greeting put off: {self.nodes.why(e)})")
                    self.poll()
                    if failures >= 5:
                        self.alert("warning", Msg("chain_back", n=failures))
                    failures = 0
                    self.check_guardian()
                except Exception as e:  # noqa: BLE001 — a watchtower must never stop on a bad node reply
                    failures += 1
                    say(f"  (node error, retrying: {self.nodes.why(e)})")
                    if failures == 5 or failures % 100 == 0:
                        self.alert("critical", Msg("chain_down", n=failures, err=self.nodes.why(e)))
                if once:
                    return
                self.heartbeat()
                self.stop.wait(self.cfg.get("pollSeconds", 3))
        except KeyboardInterrupt:
            self.stop.set()
        finally:
            if self.stop.is_set():
                self.alert("warning", Msg("operator_stop"), force=True)
            self.save()
            self.dispatcher.flush(30)

    def test_alert(self):
        """Send one alert through every configured channel and report what was used."""
        names = [c.name for c in self.dispatcher.channels]
        if not names:
            print("no alert channel configured: set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID and/or "
                  "WATCHTOWER_WEBHOOK_URL (environment or .env)")
            return False
        self.alert("warning", Msg("test_alert"), force=True)
        ok = self.dispatcher.flush(60)
        print(f"test alert handed to: {', '.join(names)}" + ("" if ok else " (still sending after 60 s)"))
        return ok


def telegram_chat_ids(cfg):
    """Chats that have written to the bot recently (Telegram getUpdates), to fill TELEGRAM_CHAT_ID."""
    token = read_secret(cfg.get("alerts", {}).get("telegramTokenEnv", "TELEGRAM_BOT_TOKEN"), cfg.get("envFile", ".env"))
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set (environment or .env)")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15) as r:
            updates = json.load(r).get("result", [])
    except (OSError, ValueError) as e:
        sys.exit(f"Telegram did not answer: {failure_reason(e)}")
    chats = {}
    for u in updates:
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = msg.get("chat") or {}
        if "id" in c:
            chats[c["id"]] = c.get("title") or c.get("username") or c.get("first_name") or c.get("type", "")
    if not chats:
        print("no chats yet: send any message to your bot (or add it to a group and write there), then run this again")
    for cid, name in chats.items():
        print(f"# {name}\nTELEGRAM_CHAT_ID={cid}")


def vault_configs(cfg):
    """One config per vault. With "vaults": [{...}, ...] each entry overrides the common settings, and gets its own
    state and log file unless it names them."""
    if "vaults" not in cfg:
        return [cfg]
    common = {k: v for k, v in cfg.items() if k != "vaults"}
    out = []
    for own in cfg["vaults"]:
        c = dict(common, **own)
        c["alerts"] = dict(common.get("alerts", {}), **own.get("alerts", {}))
        tag = f"{c['chainId']}-{c['vault'].lower()[:10]}"
        folder = common.get("stateFolder", "watchtower")
        if "stateFile" not in own:
            c["stateFile"] = f"{folder}/state.{tag}.json"
        if "logFile" not in own.get("alerts", {}):
            c["alerts"]["logFile"] = f"{folder}/alerts.{tag}.log"
        out.append(c)
    files = [c["stateFile"] for c in out]
    if len(set(files)) != len(files):
        raise ValueError("two vaults share one state file: list every vault once")
    return out


class Ping:
    """Dead man's switch: calls an address of an outside monitor (e.g. healthchecks.io) once a minute, but only while
    EVERY vault that uses it is really being watched. If the server dies, or one vault goes blind, the calls stop and
    the monitor alerts the owner."""

    def __init__(self, towers, get=None, clock=time.time):
        self.get = get or (lambda url: urllib.request.urlopen(url, timeout=10).close())
        self.clock, self.next, self.urls = clock, 0.0, {}
        for t in towers:
            url = read_secret(t.cfg.get("alerts", {}).get("pingUrlEnv", "WATCHTOWER_PING_URL"), t.cfg.get("envFile", ".env"))
            if url:
                self.urls.setdefault(url, []).append(t)

    def tick(self):
        if not is_due(self.next, self.clock()):
            return
        self.next = self.clock() + 60
        for url, towers in self.urls.items():
            if all(fresh_enough(t.state, t.cfg.get("maxSilenceSeconds", 120), self.clock()) for t in towers):
                threading.Thread(target=self._send, args=(url,), daemon=True).start()

    def _send(self, url):
        try:
            self.get(url)
        except Exception as e:  # noqa: BLE001
            say(f"  (monitor ping failed: {failure_reason(e)})")


def run_all(towers, die=os._exit, tick=1.0):
    """Each vault in its own thread, so one slow vault or node never holds up another. This thread watches them: one
    that has ended is started again; one that hangs ends the process, so that Docker or systemd starts a fresh one."""
    threads = [threading.Thread(target=t.run, name=t.vault, daemon=True) for t in towers]
    for t in threads:
        t.start()
    ping, warned = Ping(towers), set()
    try:
        while not all(t.stop.is_set() for t in towers):
            time.sleep(tick)
            ping.tick()
            for k, t in enumerate(towers):
                if not threads[k].is_alive() and not t.stop.is_set():
                    threads[k] = threading.Thread(target=t.run, name=t.vault, daemon=True)
                    threads[k].start()
                stuck = time.monotonic() - t.beat > t.cfg.get("stuckSeconds", 300)
                if stuck and t.vault in warned:  # twice in a row: not just a computer that was asleep
                    t.alert("critical", Msg("hung", seconds=int(time.monotonic() - t.beat)), force=True)
                    t.dispatcher.flush(10)
                    die(70)
                (warned.add if stuck else warned.discard)(t.vault)
            if warned:
                time.sleep(20 * tick)
    except KeyboardInterrupt:
        for t in towers:
            t.stop.set()
    for t in threads:
        t.join(40)


def healthy(configs):
    """For --health: every vault was read within its last `maxSilenceSeconds` (default 120)."""
    ok = True
    for c in configs:
        try:
            with open(c.get("stateFile", "watchtower/state.json"), encoding="utf-8") as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        fresh = fresh_enough(state, c.get("maxSilenceSeconds", 120))
        ok &= fresh
        print(f"{'OK ' if fresh else 'BAD'} {c['vault']}: last block {state.get('lastBlock')}, still open: {len(state.get('open', {}))}")
    return ok


def stop_signal(*_):
    raise KeyboardInterrupt  # `docker stop` and systemd send SIGTERM: say goodbye like on Ctrl+C


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if "--config" not in sys.argv:
        sys.exit(__doc__)
    with open(sys.argv[sys.argv.index("--config") + 1], encoding="utf-8") as f:
        cfg = json.load(f)
    for flag in ("--rpc-url", "--state-file", "--log-file"):
        if flag in sys.argv:
            val = sys.argv[sys.argv.index(flag) + 1]
            if flag == "--rpc-url":
                cfg["rpc"] = val
                cfg.pop("rpcs", None)
            elif flag == "--state-file":
                cfg["stateFile"] = val
            else:
                cfg.setdefault("alerts", {})["logFile"] = val
    if "--telegram-chat-id" in sys.argv:
        return telegram_chat_ids(cfg)
    configs = vault_configs(cfg)
    if "--health" in sys.argv:
        sys.exit(0 if healthy(configs) else 1)
    try:
        towers = [Watchtower(c, dry_run="--dry-run" in sys.argv) for c in configs]
    except ValueError as e:
        sys.exit(f"config: {e}")
    if "--test-alert" in sys.argv:
        sys.exit(0 if all([t.test_alert() for t in towers]) else 1)
    signal.signal(signal.SIGTERM, stop_signal)
    if "--once" in sys.argv:
        for t in towers:
            t.run(once=True)
    else:
        run_all(towers)


if __name__ == "__main__":
    main()
