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
funds, so a stolen Watchtower key can at worst pause the vault — which the owner undoes through the
timelock. Run it on a different machine than the admin key.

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

Needs Python 3.8+ (no packages) to watch, and Foundry's `cast` to sign the guardian's responses.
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


def operation_id(data_hex, salt_hex):
    """Same as EPKVault.hashOperation: keccak256(abi.encode(bytes data, bytes32 salt))."""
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
    "unexpected_scheduled": {"en": "UNEXPECTED change scheduled by {by}: {what}; would take effect {when} — cancelling {id}",
                             "ru": "НЕОЖИДАННОЕ изменение запланировал {by}: {what}; вступило бы в силу {when} — отменяю {id}"},
    "guardian_removal": {"en": "GUARDIAN REMOVAL of {guardian}: that guardian cannot veto its own removal (and a panic does "
                               "not stop it) — ANOTHER guardian or the owner must cancel {id} before {when}",
                         "ru": "УДАЛЕНИЕ ХРАНИТЕЛЯ {guardian}: этот хранитель не может отменить собственное удаление (и паника "
                               "его не останавливает) — ДРУГОЙ хранитель или владелец должен отменить {id} до {when}"},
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
    "epoch_bumped": {"en": "all policies, sessions and pending changes revoked (epoch bumped)",
                     "ru": "все политики, сессии и ожидающие изменения отозваны (новая эпоха)"},
    "admin_changed": {"en": "vault admin changed to {admin}", "ru": "администратор сейфа сменён на {admin}"},
    "setting_changed": {"en": "vault setting changed: {kind}", "ru": "изменена настройка сейфа: {kind}"},
    "already_gone": {"en": "change {id} is already gone: another guardian or the owner was faster",
                     "ru": "изменения {id} уже нет: другой хранитель или владелец успел раньше"},
    "cancel_failed_panicked": {"en": "cancel of {id} failed; vault already panicked",
                               "ru": "отменить {id} не удалось; паника в сейфе уже нажата"},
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
    "unclear": {"en": "the nodes do not agree whether {id} is still waiting — looking again in a moment",
                "ru": "узлы расходятся, ждёт ли ещё {id} — сейчас проверю снова"},
    "more_events": {"en": "and {n} more events at the same moment: somebody is flooding the vault with changes",
                    "ru": "и ещё {n} событий в тот же момент: кто-то заваливает сейф изменениями"},
    "flooded": {"en": "somebody is flooding the vault with small events, too many for {node} to list. Changes on the timelock "
                      "are still watched; other alerts may be missing. An admin or guardian key may be stolen",
                "ru": "кто-то заваливает сейф мелкими событиями, узел {node} не может их перечислить. За изменениями с задержкой "
                      "слежу дальше, других тревог может не хватать. Возможно, украден ключ администратора или хранителя"},
    "queue_full": {"en": "{node} reports more than {n} changes at once: they are dealt with in turn, the others follow. An admin key may "
                         "be stolen, or this node invents them",
                   "ru": "узел {node} сообщает больше {n} изменений сразу: разбираю по очереди, остальные следом. Возможно, украден "
                         "ключ администратора, или узел их выдумывает"},
    "node_lies": {"en": "node {node} keeps reporting events that no other node knows: it is not believed on its own for an hour",
                  "ru": "узел {node} раз за разом сообщает о событиях, которых не знает ни один другой: час не верю ему на слово"},
    "hung": {"en": "no progress for {seconds} s: ending this process so that it is started afresh",
             "ru": "нет движения уже {seconds} с: завершаю процесс, чтобы его запустили заново"},
    "no_cross_check": {"en": "no other node could confirm the recent events: only {node} is being trusted",
                       "ru": "ни один другой узел не смог подтвердить последние события: доверяю только {node}"},
    "looked_back": {"en": "older changes checked back to block {block}: nothing unapproved is waiting that is not in an alert above",
                    "ru": "старые изменения проверены до блока {block}: неодобренных, о которых не было тревоги, не ждёт"},
    "chain_stale": {"en": "the newest block on every node is {age} s old: the chain stands still, or this computer's clock is "
                          "wrong. Still watching",
                    "ru": "самому новому блоку на всех узлах уже {age} с: сеть стоит или на этом компьютере неверные часы. "
                          "Слежу дальше"},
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
def decode_scheduled(log):
    d = log["data"][2:]
    off = int(d[0:64], 16) * 2
    ln = int(d[off:off + 64], 16) * 2
    return {"id": log["topics"][1].lower(), "by": "0x" + log["topics"][2][-40:], "data": "0x" + d[off + 64:off + 64 + ln],
            "salt": "0x" + d[64:128], "readyAt": int(d[128:192], 16)}


def decide(log, expected, state, now, policy, me=None):
    """Return a list of actions for one vault event.

    actions: ("alert", level, text) | ("cancel", op_id) | ("panic", reason, ops); `ops`: the changes the panic is
    about (it is dropped when all of them are gone), None = about something that has already happened
    state:   {"unexpected": [unix times], "panicked": bool, "seen": {op_id: "expected"|"unexpected"}}
    now:     when the change was scheduled (unix time); me: this Watchtower's own guardian address
    """
    kind = EV_NAME.get(log["topics"][0])
    acts = []
    if kind == "OperationScheduled":
        op = decode_scheduled(log)
        when = datetime.fromtimestamp(op["readyAt"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        what = described(op["data"])
        if op["id"] in expected:
            state["seen"][op["id"]] = "expected"
            acts.append(("alert", "info", Msg("expected_scheduled", label=expected[op["id"]], what=what, when=when)))
            return acts
        state["seen"][op["id"]] = "unexpected"
        acts.append(("alert", "critical", Msg("unexpected_scheduled", by=op["by"], what=what, when=when, id=op["id"])))
        removed = removed_guardian(op["data"])
        if removed:
            acts.append(("alert", "critical", Msg("guardian_removal", guardian=removed, id=op["id"], when=when)))
        if op["data"][:10].lower() == selector("setColdWallet(address)"):
            acts.append(("alert", "critical", Msg("cold_wallet_change", id=op["id"], when=when)))
        if op["data"][:10].lower() == selector("setRecovery(address)"):
            acts.append(("alert", "critical", Msg("recovery_replacement", id=op["id"], when=when)))
        if removed and me and int(removed, 16) == int(me, 16):
            # the vault never lets a guardian cancel its own removal: do not waste time and gas on trying. Stop the
            # vault once (whoever does this holds the admin key) and call for the others.
            if not state["panicked"]:
                acts.append(("panic", Msg("reason_own_removal"), [op["id"]]))
            return acts
        state["unexpected"] = state["unexpected"][-50:] + [now]
        burst = sum(abs(now - t) < 3600 for t in state["unexpected"])
        acts.append(("cancel", op["id"]))
        if burst >= policy.get("panicAfterUnexpectedPerHour", 3):
            # one panic ends the whole wave; the count starts again, so the next wave gets its own
            acts.append(("panic", Msg("reason_burst", n=burst), list(state.get("open", {})) + [op["id"]]))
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


def removed_guardian(data):
    """The guardian an operation would remove (setGuardian(g, false) / replaceGuardian(g, _)), else None."""
    sel, args = data[:10].lower(), data[10:]
    if len(args) < 128:
        return None
    if sel == selector("replaceGuardian(address,address)") or (
            sel == selector("setGuardian(address,bool)") and int(args[64:128], 16) == 0):
        return "0x" + args[24:64]
    return None


def survives_panic(log):
    """Changes a panic does not end: removing or replacing a guardian, and the recovery key's new admin."""
    data = decode_scheduled(log)["data"]
    return bool(removed_guardian(data)) or data[:10].lower() == selector("setAdmin(address)")


def after_failed_cancel(op_id, state):
    """A cancel that did not go through is itself an emergency: one panic for each such change."""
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


def opener_that_lets_go(held):
    """An HTTP opener that puts every connection it makes into `held`, so that another thread can end them."""
    def kept(kind):
        class Kept(kind):
            def connect(self):
                super().connect()
                held.append(self.sock)
        return Kept

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(kept(http.client.HTTPConnection), req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(kept(http.client.HTTPSConnection), req, context=self._context)
    return urllib.request.build_opener(Http, Https)


def rpc(url, method, *params, timeout=10):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": VERSION})

    held = []

    def fetch():
        with opener_that_lets_go(held).open(req, timeout=timeout) as r:
            answer = r.read(64 * 1024 * 1024 + 1)
        if len(answer) > 64 * 1024 * 1024:
            raise OSError("node error: the answer is too large")
        return answer
    try:
        out = json.loads(within(timeout, fetch))
    finally:  # a node that answers drop by drop must not keep a thread and a connection
        for sock in held:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError):
                pass  # closed already
    if out.get("error"):
        e = out["error"] if isinstance(out["error"], dict) else {"message": str(out["error"])}
        text = str(e.get("message", e))
        if e.get("code") == 3 or "revert" in text.lower():
            raise NodeRefused(text)
        raise OSError(f"node error: {text}")  # rate limit, missing data, range too large, ...
    return out["result"]


def num(x):
    """A hexadecimal answer as a number; anything else is a broken answer, so another node is asked."""
    if not isinstance(x, str) or not re.fullmatch("0x[0-9a-fA-F]+", x):
        raise ValueError("node error: not a number")
    return int(x, 16)


def host_of(url):
    """Name a node in alerts without its path or query: those may hold an API key."""
    try:
        return urllib.parse.urlsplit(url).hostname or "node"
    except ValueError:
        return "node"


class Nodes:
    """Several RPC nodes behind one door. Reads go to the current node and move to the next one when it fails or
    answers nonsense. Every half minute all of them are compared: one that is behind, has an old newest block, or
    claims an impossible one is not used."""

    def __init__(self, urls, chain_id, max_age=120, max_lag=120, call=rpc, on_switch=None, clock=time.time):
        for k, u in enumerate(urls):
            if not re.match(r"https?://[^/\s@]+", str(u)) or host_of(u) == "node":
                raise ValueError(f"rpcs[{k}] is not an http(s) address")  # without repeating it: it may hold a key
        if not urls:
            raise ValueError("no RPC node in the config")
        self.urls, self.chain_id, self.raw, self.clock = list(urls), chain_id, call, clock
        self.max_age, self.max_lag = max_age, max_lag
        self.on_switch = on_switch or (lambda old, new, err: None)
        self.i, self.checked, self.all_stale, self.next_compare = 0, set(), 0, 0.0
        self.time = 0        # timestamp of the newest block
        self.bad = set()     # nodes that failed, or were behind, when all of them were compared last
        self.split = False   # the nodes disagree about where the chain is, and no two of them agree

    @property
    def current(self):
        return self.urls[self.i]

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

    def ask(self, url, method, *params, parse=None):
        """One node, after making sure once that it is on the right chain."""
        if url not in self.checked:
            cid = num(self.raw(url, "eth_chainId"))
            if cid != self.chain_id:
                raise OSError(f"wrong chain {cid}")
            self.checked.add(url)
        out = self.raw(url, method, *params)
        return parse(out) if parse else out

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

    def each(self, what, grace=1.0):
        """what(url) for every node at once: [(result, error)] in the order of `urls`. After the first good answer the
        others get `grace` seconds, and nodes that were already bad at the last comparison get none: they never hold up a
        response."""
        out, answers = [(None, OSError("node error: no answer in time"))] * len(self.urls), queue.Queue()

        def one(k, url):
            try:
                answers.put((k, what(url), None))
            except Exception as e:  # noqa: BLE001 - one bad node must not hide the others
                answers.put((k, None, e))
        for k, u in enumerate(self.urls):
            threading.Thread(target=one, args=(k, u), daemon=True).start()
        waiting, end, good = set(range(len(self.urls))), time.monotonic() + 15, False
        while waiting and time.monotonic() < end and not (good and waiting <= self.bad):
            try:
                k, result, e = answers.get(timeout=max(0.001, end - time.monotonic()))
            except queue.Empty:
                break
            out[k] = (result, e)
            waiting.discard(k)
            if e is None and not good:
                good, end = True, min(end, time.monotonic() + grace)
        return out

    def everywhere(self, method, *params, parse=None, grace=1.0):
        return self.each(lambda url: self.ask(url, method, *params, parse=parse), grace)

    def newest(self, url):
        """(number, age in seconds) of a node's newest block."""
        b = self.ask(url, "eth_getBlockByNumber", "latest", False)
        when = num(b["timestamp"])
        self.time = max(self.time, min(when, int(self.clock()) + 60))
        return num(b["number"]), int(self.clock() - when)

    def head(self, ceiling=None):
        """Number of the newest block, from a node that keeps up with the others. `ceiling`: higher numbers are
        impossible. If every node looks old (the chain stands still, or this computer's clock is wrong) the newest
        one is used anyway, and `all_stale` says how old it is."""
        fits = lambda n: ceiling is None or n <= ceiling  # noqa: E731
        if time.monotonic() < self.next_compare:
            try:
                n, age = self.newest(self.current)
                if fits(n) and (not self.max_age or age <= self.max_age):
                    return n
            except Exception:  # noqa: BLE001 - compare all of them now
                pass
        self.bad = set()
        seen, wrong, last = {}, {}, OSError("node error: no answer")
        for k, (answer, e) in enumerate(self.each(self.newest, grace=3)):
            if e is not None:
                wrong[k], last = self.why(e), e
            elif not fits(answer[0]):
                wrong[k] = f"an impossible block number {answer[0]}"
            else:
                seen[k] = answer
        if not seen:
            raise last
        fresh = {k: a for k, a in seen.items() if not self.max_age or a[1] <= self.max_age}
        self.all_stale = 0 if fresh else min(age for _, age in seen.values())
        pool = fresh or seen
        # the highest block that a second node (nearly) has too; one node alone may be mistaken or lie
        near = {k: a for k, a in pool.items() if any(j != k and b[0] >= a[0] - self.max_lag for j, b in pool.items())}
        self.split = len(pool) > 1 and not near
        best = max(near or pool, key=lambda k: (pool[k][0], -pool[k][1]))
        if self.i not in pool:
            self._use(best, wrong.get(self.i) or f"stale: newest block is {seen[self.i][1]} s old")
        elif abs(pool[self.i][0] - pool[best][0]) > self.max_lag:
            self._use(best, f"stale: {pool[best][0] - pool[self.i][0]} blocks away from the other nodes")
        self.bad = {k for k in range(len(self.urls)) if k != self.i and (
            k not in pool or abs(pool[k][0] - pool[self.i][0]) > self.max_lag)}
        self.next_compare = time.monotonic() + 30
        return pool[self.i][0]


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
    except OSError:
        pass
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
    """Why a delivery failed, without the URL (a Telegram URL contains the bot token)."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if str(e).startswith(("wrong chain", "stale", "node error")) or isinstance(e, NodeRefused):
        return str(e)[:160]
    return type(e).__name__


class Dispatcher:
    """Delivers alerts in background threads, with retries, so alerts never delay a cancel or a panic. One thread for
    each channel: a dead webhook does not hold up Telegram."""

    def __init__(self, channels, on_error=None, retries=3, backoff=(1, 3, 9), sleep=time.sleep):
        self.channels, self.retries, self.backoff, self.sleep = channels, retries, backoff, sleep
        self.on_error = on_error or (lambda msg: say(f"  ({msg})"))
        self.queues = [queue.Queue() for _ in channels]
        for ch, q in zip(self.channels, self.queues):
            threading.Thread(target=self._run, args=(ch, q), name=f"epk-alerts-{ch.name}", daemon=True).start()

    def submit(self, alert, force=False):
        for ch, q in zip(self.channels, self.queues):
            if force or level_ok(alert["level"], ch.min_level):
                q.put(alert)

    def _run(self, ch, q):
        while True:
            alert = q.get()
            try:
                for attempt in range(self.retries):
                    try:
                        ch.deliver(alert)
                        break
                    except Exception as e:  # noqa: BLE001 — a channel must never stop the Watchtower
                        if attempt == self.retries - 1:
                            self.on_error(f"{ch.name} alert not delivered after {self.retries} tries: {failure_reason(e)}")
                        else:
                            self.sleep(self.backoff[min(attempt, len(self.backoff) - 1)])
            finally:
                q.task_done()

    def flush(self, timeout=60):
        """Wait (at most `timeout` seconds) until queued alerts are delivered or given up."""
        end = time.time() + timeout
        while any(q.unfinished_tasks for q in self.queues) and time.time() < end:
            time.sleep(0.05)
        return not any(q.unfinished_tasks for q in self.queues)


def new_state():
    return {"lastBlock": None, "floor": None, "unexpected": [], "panicked": False, "seen": {}, "actions": [], "handled": {},
            "open": {}, "executed": {}, "panicDue": None, "panicCheck": None, "lookBack": None, "aliveAt": None,
            "redo": None}


def save_json(path, value):
    """Write a file in one step: a crash in the middle leaves the old file, never half of the new one."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, indent=1)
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
    kind = EV_NAME.get(topics[0])
    ok = kind and all(re.fullmatch("0x[0-9a-fA-F]{64}", t) for t in topics) and re.fullmatch("0x([0-9a-fA-F]{2})*", data)
    if ok and kind == "OperationScheduled":
        op = decode_scheduled(log)
        ok = len(topics) == 3 and op["readyAt"] < 2 ** 40 and operation_id(op["data"], op["salt"]) == topics[1].lower()
    elif ok:
        ok = (len(topics), (len(data) - 2) / 64) == SHAPES[kind]
    if not ok or not re.fullmatch("0x[0-9a-fA-F]{64}", str(log.get("transactionHash"))):
        raise ValueError("node error: a made-up or malformed event")
    return True


def event_id(log):
    return log["topics"][1].lower() if len(log["topics"]) > 1 else ""


def fresh_enough(state, max_silence, now=None):
    alive = state.get("aliveAt")
    return alive is not None and (now if now is not None else time.time()) - alive <= max_silence


class Sender:
    """One transaction at a time per guardian key and chain, also when it guards several vaults. Remembers the next
    nonce (a node that lags behind would hand out a used one) and a transaction that is still waiting to be mined."""

    def __init__(self):
        self.lock, self.nonce, self.stuck = threading.Lock(), 0, None  # stuck: (nonce, price)
        self.since = 0.0  # when `nonce` was moved on last


SENDERS = {}


class NotSent(RuntimeError):
    def __init__(self, kind, text):
        super().__init__(text)
        self.kind = kind  # "reverted": the vault says no | "unsent": no node took it | "unmined": taken, but not mined


LOUD = ("guardian_removal", "cold_wallet_change", "recovery_replacement", "admin_changed", "evacuated", "unapproved_executed")
GRACE_PERIOD = 14 * 86_400  # EPKVault.GRACE_PERIOD: how long a ready change stays executable


class Watchtower:
    def __init__(self, cfg, dry_run=False):
        self.cfg, self.dry = cfg, dry_run
        self.vault = cfg["vault"].lower()
        self.expected = expected_ids(cfg.get("expected", []))
        self.policy = cfg.get("policy", {})
        self.log_file = cfg.get("alerts", {}).get("logFile", "watchtower/alerts.log")
        self.state_file = cfg.get("stateFile", "watchtower/state.json")
        self.dispatcher = Dispatcher(build_channels(cfg))
        urls = cfg.get("rpcs") or cfg["rpc"]
        self.nodes = Nodes([urls] if isinstance(urls, str) else urls, cfg.get("chainId"), cfg.get("maxHeadAgeSeconds", 120),
                           cfg.get("maxLagBlocks", 120), on_switch=self.node_switched)
        self.overlap = cfg.get("overlapBlocks", 200)           # read again on every poll (reorganisations, slow nodes)
        self.recheck = cfg.get("recheckBlocks", 3000)          # read again from the other nodes every recheckMinutes
        # learnt on the way, for each node: the block range it accepts, its limit for an hour, and until when it is asked last
        self.range_of, self.limit_of, self.resting = {}, {}, {}
        self.stop = threading.Event()
        self.last_heartbeat = time.time()
        self.next_recheck = time.time() + 60 * cfg.get("recheckMinutes", 3)
        self.next_check = self.next_look_back = 0.0
        self.quiet_until = {}       # alerts that must not repeat on every poll
        self.gas_low, self.role_lost = 0, False
        self.latest, self.mined_at, self.why_not, self.facts = 0, 0, None, {}
        self.unproven, self.doubted = {}, {}  # events only this node reported and nobody confirmed; not believed until
        self.beside = {}            # slow reads running beside the main loop: name -> [result or None]
        self.beat = time.monotonic()
        self.key = guardian_key(cfg)
        self.guardian = address_of(self.key) if self.key else None
        self.reset_from = None
        try:
            with open(self.state_file, encoding="utf-8") as f:
                self.state = dict(new_state(), **json.load(f))
        except FileNotFoundError:
            self.state = new_state()
        except (OSError, ValueError, TypeError):
            self.reset_from = f"{self.state_file}.unreadable-{int(time.time())}"
            os.replace(self.state_file, self.reset_from)
            self.state = new_state()
        for o in self.state["open"].values():
            o["next"] = 0  # whatever was under way when it stopped is looked at first
        if self.state["floor"] is None and self.state["lastBlock"] is not None:
            self.state["floor"] = self.state["lastBlock"] + 1  # a state file of version 1.1: all of that was handled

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
        if time.time() >= self.quiet_until.get(name, 0):
            self.quiet_until[name] = time.time() + seconds
            self.alert(level, text)

    def node_switched(self, old, new, err):
        say(f"  (node {old}: {err}; next: {new})")
        self.alert_seldom("switch", 1800, "warning", Msg("node_switched", old=old, new=new, err=err))

    def heartbeat(self, now=None):
        """A daily "still watching" message, so a silent Watchtower is noticed (heartbeatHours: 0 = off)."""
        now = now if now is not None else time.time()
        hours = self.cfg.get("alerts", {}).get("heartbeatHours", 24)
        if hours and now - self.last_heartbeat >= hours * 3600:
            self.last_heartbeat = now
            cancels = sum(1 for a in self.state["actions"] if a.get("action") == "cancel" and a.get("ok"))
            self.alert("info", Msg("heartbeat", block=self.state["lastBlock"], n=cancels), force=True)

    def save(self):
        self.beat = time.monotonic()
        if self.dry:
            return  # a dry run only decides; the live Watchtower must not inherit what it "did"
        self.state["actions"] = self.state["actions"][-500:]
        try:
            save_json(self.state_file, self.state)
        except OSError as e:
            say(f"  (state not saved: {type(e).__name__})")

    # -- what the vault says ------------------------------------------------------------------
    def steady_block(self):
        """A block every healthy node has already: a few behind the newest."""
        return hex(max(self.latest - 3, 0))

    def vote(self, look, at_least=0):
        """Ask every node look(url, block) at one exact block; the majority counts, of at least two answers unless only
        one node works. A node that does not have that block drops out instead of giving an old answer. First the newest
        block; if not enough nodes have it yet, older ones (the last also helps against a node that claims to be ahead),
        but never one before `at_least`: there was nothing to ask about then. Returns (answer or None, block)."""
        enough = min(2, len(self.nodes.urls) - len(self.nodes.bad))
        newest = max(self.latest, self.mined_at)
        for at in dict.fromkeys(max(b, at_least, 0) for b in (newest, self.latest - 3, self.latest - self.nodes.max_lag)):
            votes = [bool(r) for r, e in self.nodes.each(lambda url: look(url, hex(at)), grace=3) if e is None]
            if len(votes) >= enough and 2 * sum(votes) != len(votes):
                return 2 * sum(votes) > len(votes), at
        return None, 0

    def is_live(self, op_id, since=0):
        """Can this change still be executed? The contract's own rule (_isLive). `since`: "it was waiting" counts only
        from that block on. None: a draw, or not enough nodes could tell."""
        slot = operation_slot(op_id)

        def look(url, at):
            second = num(self.nodes.ask(url, "eth_getStorageAt", self.vault, hex(slot + 1), at))
            version = second >> 160 & (2 ** 64 - 1)
            if not version:  # executed, cancelled or never scheduled
                return False
            first = num(self.nodes.ask(url, "eth_getStorageAt", self.vault, hex(slot), at))
            if self.nodes.time > (first & (2 ** 64 - 1)) + GRACE_PERIOD:
                return False
            if first >> 128 & 0xFF:  # epochExempt: survives a panic and an upgrade
                return True
            if (url, at) not in self.facts:
                ask = lambda sig: num(self.nodes.ask(url, "eth_call", {"to": self.vault, "data": selector(sig)}, at))  # noqa: E731
                self.facts = {k: v for k, v in self.facts.items() if k[1] == at}
                self.facts[url, at] = (ask("epoch()"), ask("vaultVersion()"))
            return (first >> 64 & (2 ** 64 - 1), version) == self.facts[url, at]
        live, at = self.vote(look, self.state["open"].get(op_id, {}).get("block", 0))
        return None if live and at < since else live

    def is_paused(self):
        return self.vote(lambda url, at: num(self.nodes.ask(url, "eth_call", {"to": self.vault, "data": selector("paused()")}, at)))[0]

    def is_confirmed(self, log):
        """Did this event really happen? Its transaction's receipt, from two nodes if more than one works."""
        def look(url):
            rc = self.nodes.ask(url, "eth_getTransactionReceipt", log["transactionHash"])
            return any(lg["topics"] == log["topics"] and lg["data"] == log["data"] for lg in rc["logs"])
        seen = [r for r, e in self.nodes.each(look, grace=2) if e is None]
        return sum(seen) >= min(2, len(self.nodes.urls) - len(self.nodes.bad))

    # -- which node said it ---------------------------------------------------------------------
    MOST_CLAIMS = 1000  # changes, and as many executions, one node alone may put on the list

    def note_source(self, log, source):
        """The same event from another node: two nodes are believed before one."""
        op_id = event_id(log)
        table = {"OperationScheduled": "open", "OperationExecuted": "executed"}.get(EV_NAME[log["topics"][0]])
        entry = self.state[table].get(op_id) if table else None
        if entry is not None and source and source not in entry.setdefault("src", []):
            entry["src"].append(source)

    def full(self, log, source):
        """Has this node alone put too much on the list already? Then this event waits until another node reports it."""
        table = {"OperationScheduled": "open", "OperationExecuted": "executed"}.get(EV_NAME[log["topics"][0]])
        if not table or not source or len(self.nodes.urls) < 2:
            return False
        if table == "executed" and time.monotonic() < self.doubted.get(source, 0):
            return True
        # what survives a panic is counted apart: a crowd of ordinary changes must not keep a guardian's removal waiting
        kind = survives_panic(log) if table == "open" else None
        if sum(x.get("src") == [source] and x.get("survives") == kind for x in self.state[table].values()) < self.MOST_CLAIMS:
            return False
        self.alert_seldom("queue full", 900, "critical", Msg("queue_full", node=source, n=self.MOST_CLAIMS))
        return True

    def nobody_confirms(self, entry):
        """An event of one node that no other one knows. After a few of them it is not believed on its own for an hour."""
        src = entry.get("src") or []
        if len(src) == 1 and len(self.nodes.urls) > 1:
            self.unproven[src[0]] = self.unproven.get(src[0], 0) + 1
            if self.unproven[src[0]] >= 5:
                self.unproven[src[0]], self.doubted[src[0]] = 0, time.monotonic() + 3600
                self.alert_seldom(f"claims {src[0]}", 3600, "warning", Msg("node_lies", node=src[0]))

    @staticmethod
    def in_turn(entries):
        """Order for a list that one node may have filled with inventions: what two nodes reported comes first, then one
        of each node in turn, so that no node can keep the others' reports waiting."""
        place, seen = {}, {}
        for key, x in entries:
            src = x.get("src") or [""]
            if len(src) > 1:
                place[key] = 0
            else:
                seen[src[0]] = place[key] = seen.get(src[0], 0) + 1
        return sorted((key for key, _ in entries), key=lambda k: place[k])

    # -- guardian responses -------------------------------------------------------------------
    def send(self, sig, *args):
        """Sign a guardian transaction and broadcast it through every node. Returns (tx hash, ok); `why_not` says why
        it is not ok."""
        self.why_not = None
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
            self.mined_at = min(block, self.latest + 1000)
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
        """(price, cap, lowest): the upper middle of what the nodes say (one lying node must neither empty the guardian
        nor starve its transactions), +25 %, within the cap; and the lowest one, for a guardian short of gas."""
        prices = sorted(p for p, e in self.nodes.everywhere("eth_gasPrice", parse=num) if e is None)
        cap = int(self.cfg.get("maxGasPriceGwei", 100) * 10 ** 9)
        if not prices:
            return min(10 ** 9, cap), cap, min(10 ** 9, cap)  # nobody could say: start low, "underpriced" raises it
        return max(1, min(prices[len(prices) // 2] * 5 // 4, cap)), cap, max(1, min(prices[0] * 5 // 4, cap))

    def _send(self, data, sender):
        """(tx hash, block) once it is mined and has succeeded; NotSent otherwise."""
        call = {"from": self.guardian, "to": self.vault, "data": data}
        gas = 400_000
        answers = self.nodes.everywhere("eth_estimateGas", call, parse=num)
        estimates = [g for g, e in answers if e is None]
        refusals = [str(e) for _, e in answers if isinstance(e, NodeRefused)]
        if len(refusals) > len(estimates):
            raise NotSent("reverted", refusals[0])
        if estimates:
            gas = min(max(estimates) * 3 // 2, 2_000_000)
        price, cap, lowest = self.gas_price()
        # at an exact block, so that a frozen node drops out; the lower middle: a number too low is put right by "nonce
        # too low" below, one too high would never be mined
        def on_chain():
            counts = sorted(n for n, e in self.nodes.everywhere("eth_getTransactionCount", self.guardian, self.steady_block(), parse=num)
                            if e is None)
            return counts[(len(counts) - 1) // 2] if counts else None
        count = on_chain()
        if count is not None and count < sender.nonce and time.monotonic() - sender.since > self.cfg.get("nonceTrustSeconds", 60):
            sender.nonce = count  # what it remembers never reached the chain: a gap would block every later transaction
        nonce = max(count or 0, sender.nonce)
        if sender.stuck and sender.stuck[0] == nonce:
            price = min(max(price, sender.stuck[1] * 3 // 2), cap)  # an earlier one still waits there: outbid it
        wait = self.cfg.get("confirmSeconds", 20)
        hashes, errors, end = [], [], time.monotonic() + 4 * wait
        for _ in range(20):
            self.beat = time.monotonic()
            raw, tx = signed_transaction(self.key, self.cfg["chainId"], nonce, price, gas, self.vault, data)
            answers = self.nodes.everywhere("eth_sendRawTransaction", raw)
            errors = [str(e).lower() for _, e in answers if e is not None]
            has = lambda *words: any(w in e for e in errors for w in words)  # noqa: E731
            lows = sum(any(w in e for w in ("nonce too low", "nonce is too low", "old nonce")) for e in errors)
            taken = len(errors) < len(answers) or has("already known", "already exists", "known transaction", "already imported")
            low = lows >= 2 or (lows and not taken)  # one node alone may be wrong, or lie, while others have taken it
            if not low and taken:
                if tx not in hashes:
                    hashes.append(tx)
                sender.stuck = (nonce, price)
                mined = self.wait_mined(hashes, wait)
                if mined:
                    tx, ok, block = mined
                    sender.nonce, sender.stuck, sender.since = nonce + 1, None, time.monotonic()
                    if not ok:
                        raise NotSent("reverted", f"{tx} was mined and failed")
                    return tx, block
                if time.monotonic() >= end:
                    break
                count = on_chain()
                if count is not None and count > nonce:  # something else of this key was mined with this number
                    nonce, hashes = count, []
                    continue
                higher = price * 3 // 2 + 1  # not mined in time: half as much again
            elif low:  # also when a node that is behind has taken it
                mined = self.wait_mined(hashes + [tx], min(2, wait))
                if mined and mined[1]:
                    sender.nonce, sender.stuck, sender.since = nonce + 1, None, time.monotonic()
                    return mined[0], mined[2]
                nonce, hashes = nonce + 1, []  # the nodes know a newer transaction of this key
                continue
            elif has("underpriced", "fee too low", "price too low", "below", "less than block base fee"):
                higher = max(price * 3, 10 ** 8)  # far too cheap: climb quickly
            elif has("insufficient funds") and price > lowest:
                price, self.next_check = lowest, 0.0  # perhaps the balance is enough for the cheapest price
                continue
            else:
                self.next_check = 0.0  # look at the balance soon, and say so if it is too low
                raise NotSent("unsent", "; ".join(sorted({e[:80] for e in errors})) or "no node answered")
            if price >= cap:
                break
            price = min(higher, cap)  # the same nonce with a higher fee
        sender.nonce = 0
        raise NotSent("unmined" if hashes else "unsent", f"not mined (last tx {hashes[-1]})" if hashes else "; ".join(errors)[:160])

    def wait_mined(self, hashes, seconds):
        """(tx hash, succeeded, block) of the first of these transactions that is mined, or None. Two nodes must say so if
        more than one works; one is enough at the end of the wait, but only if no other node answers "not mined"."""
        end = time.monotonic() + seconds
        while True:
            last = time.monotonic() >= end
            for h in reversed(hashes):
                yes, no = {}, 0
                for rc, e in self.nodes.everywhere("eth_getTransactionReceipt", h, grace=1.0 if last else 0.3):
                    if e is None and isinstance(rc, dict) and rc.get("status"):
                        try:
                            says = num(rc["status"]) == 1, num(rc.get("blockNumber") or "0x0")
                        except ValueError:
                            continue
                        yes[says] = yes.get(says, 0) + 1
                    elif e is None:
                        no += 1
                for (ok, block), votes in yes.items():
                    if votes >= min(2, len(self.nodes.urls) - len(self.nodes.bad)) or (last and len(yes) == 1 and not no):
                        return h, ok, block
            if last:
                return None
            time.sleep(self.cfg.get("receiptPollSeconds", 0.5))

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

    def owe_panic(self, ops):
        """A panic is due. `ops`: the changes it is about; None = about something that has already happened. Reasons add
        up, and None always stays."""
        due = self.state["panicDue"]
        if due and (due.get("ops") is None or ops is None):
            ops = None
        elif due:
            ops = list(dict.fromkeys(due["ops"] + ops))
        self.state["panicDue"] = {"tries": (due or {}).get("tries", 0), "next": (due or {}).get("next", 0), "ops": ops}

    def panic(self, reason, ops=None):
        """Press panic now; if it does not go through it stays due."""
        tx, ok = self.send("panic()")
        now = time.time()
        self.state["actions"].append({"action": "panic", "reason": reason, "tx": tx, "ok": ok})
        if ok:
            self.state.update(panicked=True, panicDue=None, panicCheck=None if self.dry else now + 30, unexpected=[])
            for o in self.state["open"].values():
                if not o.get("survives") and not o.get("late"):
                    o.update(gone=now, next=now + 20)  # dead with this panic; sweep makes sure
        else:
            self.owe_panic(ops)
            due = self.state["panicDue"]
            due["tries"] += 1
            due["next"] = now + self.pause_after(due["tries"])
            if due["tries"] > 3 and due["tries"] % 10:
                return self.save()  # tried every minute, reported every ten
        self.alert("critical", Msg("panic", reason=reason, result=Msg("panic_ok", tx=tx) if ok else Msg("panic_failed")))
        self.save()

    def cancel(self, op_id):
        o = self.state["open"].setdefault(op_id, {"tries": 0})
        o["tries"] = o.get("tries", 0) + 1
        o["next"] = time.time() + self.pause_after(o["tries"])
        o.pop("gone", None)
        self.save()
        tx, ok = self.send("cancel(bytes32)", op_id)
        live, since = True, self.latest + 1
        for _ in range(3):
            if ok or self.why_not != "reverted":
                break
            # the vault says there is nothing to cancel: somebody was faster, or this node has not seen the change yet
            time.sleep(self.cfg.get("lagSeconds", 2))
            self.look_at_the_chain()
            live = self.is_live(op_id, since)
            if live is False:
                break
            tx, ok = self.send("cancel(bytes32)", op_id)
        self.state["actions"].append({"action": "cancel", "id": op_id, "tx": tx, "ok": ok})
        if not ok and self.key and live is not False:
            self.look_at_the_chain()  # it may have been mined just after we stopped waiting
            live = self.is_live(op_id, since if self.why_not == "reverted" else 0)
        if ok:
            self.alert("critical" if tx else "info", Msg("stopped", id=op_id, tx=f" — tx {tx}" if tx else ""))
        elif self.key and live is False:
            # a second Watchtower or the owner cancelled it first: nothing is wrong, so no panic (sweep looks again)
            self.alert("info", Msg("already_gone", id=op_id))
        elif self.key and live is None:
            if o["tries"] in (1, 5) or o["tries"] % 20 == 0:
                self.alert("warning", Msg("unclear", id=op_id))
        else:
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
        """Do what is due, the most urgent first, for a limited time: then the next blocks are read, whatever is left.
        Every unexpected change stays on the list until the vault itself no longer has it, asked twice."""
        now = now if now is not None else time.time()
        end = time.monotonic() + (budget or self.cfg.get("respondSeconds", 20))
        due, check, opened = self.state["panicDue"], self.state["panicCheck"], self.state["open"]
        if due and now >= due["next"]:
            views = [True] if due["ops"] is None else [self.is_live(op) for op in due["ops"][-5:] if op not in self.expected]
            if any(views) or (None in views and due.get("doubts", 0) >= 3):
                self.panic(due.get("reason") or Msg("reason_retry"), due["ops"])
            elif None in views:
                due.update(doubts=due.get("doubts", 0) + 1, next=now + 5)
            else:
                self.state["panicDue"] = None
                self.alert("info", Msg("panic_dropped"))
        elif check and now >= check:
            paused = self.is_paused()
            self.state["panicCheck"] = now + 30 if paused is None else None
            if paused is False:
                self.alert("critical", Msg("panic_lost"))
                self.panic(Msg("reason_retry"))
        crowd = sum(not o.get("tries") and not o.get("late") for o in opened.values()) > 5
        urgent = sorted(opened, key=lambda k: (opened[k].get("tries", 0), not opened[k].get("survives")))
        turn = [(k, opened[k]) for k in urgent]
        for op_id in self.in_turn([(k, o) for k, o in turn if not o.get("late")]) + self.in_turn([(k, o) for k, o in turn if o.get("late")]):
            o = opened[op_id]
            if op_id in self.expected:  # approved after all
                del opened[op_id]
                continue
            if self.state["panicDue"] and not o.get("survives") and not o.get("late"):
                o["look"] = True  # a panic is due that ends it anyway: nothing may outbid that panic
                continue
            if now < o.get("next", 0):
                continue
            if time.monotonic() > end:
                break
            self.beat = time.monotonic()
            if not o.get("tries") and not o.get("late") and not o.get("look") and not crowd:
                self.cancel(op_id)  # new: act at once, look later (in a crowd first look: one node may have made them up)
                continue
            live = self.is_live(op_id)
            if live is False:
                if o.get("late") or now - o.setdefault("gone", now) >= 15:
                    del opened[op_id]
                else:
                    o["next"] = now + 15
            elif self.dry:
                o["next"] = now + 15
            elif o.get("late"):
                if live:
                    self.found_late(op_id)
                else:
                    o["next"] = now + 5  # nobody could tell: neither forget it nor raise an alarm yet
            elif live is None and not (o.get("tries") and o.get("doubts", 0) >= 3) and o.setdefault("doubts", 0) < 6:
                o["doubts"] += 1
                o.pop("gone", None)
                o["next"] = now + 15
            else:  # still waiting; after several unclear answers a try costs nothing, the vault refuses it if it is gone
                if live and o["tries"] and (o["tries"] <= 3 or o["tries"] % 10 == 0):
                    self.alert("critical", Msg("still_pending", id=op_id))
                self.cancel(op_id)
        # What has been executed cannot be cancelled any more: it comes after the cancels, with time of its own.
        end = max(end, time.monotonic() + self.cfg.get("confirmBudgetSeconds", 5))
        executed = self.state["executed"]
        for op_id in self.in_turn(list(executed.items())):
            x = executed[op_id]
            if now < x["next"]:
                continue
            if time.monotonic() > end:
                break
            self.beat = time.monotonic()
            x["tries"] += 1
            if self.is_confirmed(x["log"]):
                del executed[op_id]
                self.alert("critical", Msg("unapproved_executed", id=op_id))
                if num(x["log"]["blockNumber"]) >= self.latest - self.overlap or not self.is_paused():  # else somebody has reacted
                    self.owe_panic(None)
                    self.panic(Msg("reason_unapproved"), None)
            elif x["tries"] >= 6:
                del executed[op_id]
                self.alert_seldom("unconfirmed", 600, "critical", Msg("unconfirmed", id=op_id))
                self.nobody_confirms(x)
            else:
                x["next"] = now + 3

    def found_late(self, op_id):
        """An older change turned out to be waiting still: from here on it is like a new one."""
        entry = self.state["open"].pop(op_id)
        lg, src = entry["late"], entry.get("src") or []
        try:
            when = self.nodes.call("eth_getBlockByNumber", lg["blockNumber"], False, parse=lambda b: num(b["timestamp"]))
        except Exception:  # noqa: BLE001
            when = time.time()
        self.react([(lg, when)], src[0] if src else None)
        if op_id in self.state["open"]:
            self.state["open"][op_id]["src"] = src
            self.cancel(op_id)

    # -- reading the vault -----------------------------------------------------------------------
    def logs_from(self, url, start, end, kinds=None, patient=False):
        """Events of the vault from one node. A range it refuses is split, and what it accepts is remembered (public
        nodes differ). `patient`: when it asks for fewer requests, wait a little; otherwise let another node answer."""
        out, topics, waits = [], [EV[k] for k in kinds] if kinds else list(EV.values()), [1, 2, 4] if patient else []
        most = self.cfg.get("logRangeBlocks", 5000)
        while start <= end:
            step = self.range_of.get(url, most)
            stop = min(start + step - 1, end)
            if not patient:  # `patient` reads run beside the main loop: they must not make it look alive
                self.beat = time.monotonic()
            try:
                part = self.nodes.ask(url, "eth_getLogs", {"address": self.vault, "fromBlock": hex(start), "toBlock": hex(stop),
                                                           "topics": [topics]})
                out += [(num(lg["blockNumber"]), num(lg["logIndex"]), lg) for lg in part if well_formed(lg)]
                limit, until = self.limit_of.get(url, (most, 0))
                self.range_of[url] = min(2 * step, limit if time.monotonic() < until else most)
            except Exception as e:  # noqa: BLE001 - too much for this node, or it does not serve logs at all
                if getattr(e, "code", None) == 429:  # too many requests: smaller ones would only be more of them
                    if waits:
                        self.stop.wait(waits.pop(0))
                        continue
                    self.resting[url] = time.monotonic() + 60
                    raise
                if stop - start < 50 and kinds is None:
                    try:
                        out += [(num(lg["blockNumber"]), num(lg["logIndex"]), lg) for lg in self.crowded(url, start, stop)]
                        start = stop + 1
                        continue
                    except Exception as again:  # noqa: BLE001 - not a crowd: this node does not serve events now
                        e = again
                if stop - start < 50:
                    self.range_of.pop(url, None)
                    self.limit_of.pop(url, None)
                    self.resting[url] = time.monotonic() + 600  # it is asked last for a while
                    raise e
                self.range_of[url] = (stop - start + 1) // 2
                self.limit_of[url] = self.range_of[url], time.monotonic() + 3600
                continue
            start = stop + 1
        return [lg for _, _, lg in sorted(out, key=lambda x: x[:2])]

    def crowded(self, url, start, stop):
        """A few blocks hold more events than this node lists. One stolen key can do that for a few dollars, to hide a
        change among them. The events that matter are asked for alone, down to single blocks; the cheap ones are left out."""
        def ask(first, last):
            self.beat = time.monotonic()
            try:
                part = self.nodes.ask(url, "eth_getLogs", {"address": self.vault, "fromBlock": hex(first), "toBlock": hex(last),
                                                           "topics": [[EV[k] for k in SCARCE]]})
                return [lg for lg in part if well_formed(lg)]
            except Exception as e:  # noqa: BLE001
                if first == last or getattr(e, "code", None) == 429:
                    raise
            half = (first + last) // 2
            return ask(first, half) + ask(half + 1, last)
        found = ask(start, stop)
        self.alert_seldom("flooded", 900, "critical", Msg("flooded", node=host_of(url)))
        return found

    def log_nodes(self):
        """The nodes in the order in which they are asked for events: the current one first, those that have just refused
        to serve events last."""
        n = len(self.nodes.urls)
        return sorted((self.nodes.urls[(self.nodes.i + k) % n] for k in range(n)),
                      key=lambda u: time.monotonic() < self.resting.get(u, 0))

    def logs(self, start, end, kinds=None):
        """(events in a block range, oldest first; the node they are from): the current node, or another one that has all
        these blocks."""
        last = None
        for url in self.log_nodes():
            try:
                if url != self.nodes.current and self.nodes.newest(url)[0] < end:
                    raise OSError("stale: behind")
                return self.logs_from(url, start, end, kinds), host_of(url)
            except Exception as e:  # noqa: BLE001
                last = e
        raise last

    def handle(self, logs, source=None):
        """Take note of new events, once each, and of the node that reported them. False: some had to be put off because
        the list is full; `redo` says from which block on they are read again. No node is asked here and nothing is sent: what has to be done is written
        to disk, and `sweep` does it. An older change (found after a restart, by another node, or by looking back) is
        first checked: it may have been settled long ago."""
        fresh, all_noted = [], True
        for lg in logs:
            block, key, kind = num(lg["blockNumber"]), event_key(lg), EV_NAME[lg["topics"][0]]
            if key in self.state["handled"]:
                self.note_source(lg, source)
                continue
            if lg.get("removed"):
                continue
            if self.full(lg, source):
                all_noted, self.state["redo"] = False, min(block, self.state["redo"] if self.state["redo"] is not None else block)
                continue
            if kind == "OperationScheduled" and event_id(lg) not in self.expected and (
                    block < self.state["floor"] or block < self.latest - self.overlap):
                self.state["open"].setdefault(event_id(lg), {"late": lg, "next": 0, "block": block, "survives": survives_panic(lg),
                                                                "src": [source] if source else []})
                self.state["handled"][key] = block
            elif block >= self.state["floor"]:
                fresh.append((lg, time.time()))
            else:
                self.state["handled"][key] = block
        self.react(fresh, source)
        return all_noted

    def react(self, events, source=None):
        """Decide about events, say it, and put what has to be done on the list."""
        src = [source] if source else []
        alerts = []
        for lg, when in events:
            try:  # one odd event must not take the next one with it
                kind, op_id = EV_NAME[lg["topics"][0]], event_id(lg)
                acts = decide(lg, self.expected, self.state, when, self.policy, self.guardian)
                if kind == "Unpaused":
                    self.state["panicCheck"] = None  # the owner has decided; the panic before it is history
                if kind == "OperationExecuted" and any(a[0] == "panic" for a in acts):
                    self.state["executed"][op_id] = {"log": lg, "tries": 0, "next": 0, "src": src[:]}  # sweep has it confirmed first
                    acts = []
                for a in acts:
                    if a[0] == "alert":
                        alerts.append(a)
                    elif a[0] == "cancel":
                        self.state["open"][op_id] = {"tries": 0, "next": 0, "block": num(lg["blockNumber"]), "survives": survives_panic(lg),
                                                      "src": src[:]}
                    else:
                        self.owe_panic(a[2])
                        self.state["panicDue"].update(next=0, reason=a[1])
                self.state["handled"][event_key(lg)] = num(lg["blockNumber"])
            except Exception as e:  # noqa: BLE001 - it stays unhandled and is looked at again
                say(f"  (an event could not be read: {failure_reason(e)})")
        self.save()
        loud = [a for a in alerts if getattr(a[2], "key", "") in LOUD]
        rest = [a for a in alerts if a not in loud]
        for a in loud[:20] + rest[:10]:
            self.alert(a[1], a[2])
        hidden = max(0, len(loud) - 20) + max(0, len(rest) - 10)
        if hidden:
            self.alert("critical", Msg("more_events", n=hidden))

    def ceiling(self):
        """No chain grows faster than 20 blocks a second: a higher number is a node's mistake or a lie."""
        if self.state["lastBlock"] is None or not self.state["aliveAt"]:
            return None
        return self.state["lastBlock"] + 5000 + int(20 * max(0, time.time() - self.state["aliveAt"]))

    def poll(self):
        self.latest = latest = self.nodes.head(self.ceiling())
        if self.nodes.all_stale:
            self.alert_seldom("stale", 1800, "critical", Msg("chain_stale", age=self.nodes.all_stale))
        last = self.state["lastBlock"]
        if last is None:  # the first start: changes scheduled before it and still waiting count too
            self.state["floor"] = latest + 1
            start = max(0, latest - self.recheck)
            self.state["lookBack"] = {"next": start - 1, "until": self.look_back_to(latest)}
        else:
            start = max(0, min(last, latest) + 1 - self.overlap)
            if self.state["redo"] is not None:
                start = max(min(start, self.state["redo"]), latest - 200_000, 0)
                self.state["redo"] = None
        trouble = None
        try:
            while start <= latest:  # in steps, so that progress is kept when a long catch-up is interrupted
                end = min(start + 4999, latest)
                self.handle(*self.logs(start, end))
                self.state["lastBlock"] = end
                start = end + 1
        except Exception as e:  # noqa: BLE001 - raised below: what is known already must still be answered
            trouble = e
        self.sweep()
        if trouble:
            raise trouble
        if time.time() >= self.next_recheck or self.nodes.split or "cross-check" in self.beside:
            self.second_opinion(latest)
        self.look_back()
        self.sweep()
        keep = self.state["lastBlock"] - 2 * (self.recheck + self.overlap)
        self.state["handled"] = {k: b for k, b in self.state["handled"].items() if b >= keep}
        self.state["aliveAt"] = time.time()
        self.save()

    def beside_the_loop(self, name, read):
        """Run read() in a thread of its own and return its result, or None while it is still busy (then ask again on the
        next poll). A slow or silent node therefore never delays the answer to an attack. read() only reads."""
        box, started = self.beside.get(name, (None, 0))
        if box is None:
            box = []

            def run():
                try:
                    box.append(read())
                except Exception as e:  # noqa: BLE001 - never leave the loop waiting for an answer that cannot come
                    say(f"  ({name} failed: {failure_reason(e)})")
                    self.beside.pop(name, None)
            self.beside[name] = box, time.monotonic()
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            thread.join(self.cfg.get("besideSeconds", 0.3))  # a healthy node is done within this time
        elif not box and time.monotonic() - started > 600:
            self.beside.pop(name, None)  # given up; the next poll starts it afresh
        if not box:
            return None
        self.beside.pop(name, None)
        return box[0]

    def second_opinion(self, latest):
        """Read the recent blocks again from every other node, each up to its own newest block: an event the first one
        left out is still found, also when the nodes do not agree where the chain is."""
        current, ceiling = self.nodes.current, self.ceiling()
        # the current one too: it may be the only one that serves events, and it was not always the current one
        order = [u for u in self.log_nodes() if u != current] + [current]

        def read():
            found = []
            for url in order:
                if found and time.monotonic() < self.resting.get(url, 0):
                    continue
                try:
                    top = self.nodes.newest(url)[0]
                    if ceiling is None or top <= ceiling:
                        found.append((top, self.logs_from(url, max(0, min(top, latest) - self.recheck), top, patient=True), url))
                except Exception as e:  # noqa: BLE001 - only a cross-check
                    say(f"  (cross-check through {host_of(url)} failed: {self.nodes.why(e)})")
            return latest, found
        done = self.beside_the_loop("cross-check", read)
        if done is None:
            return
        self.next_recheck = time.time() + 60 * self.cfg.get("recheckMinutes", 3)
        asked_at, found = done
        for _, logs, url in found:
            self.handle(logs, host_of(url))
        if len(self.nodes.urls) > 1 and not any(url != current and abs(top - asked_at) <= 2 * self.nodes.max_lag for top, _, url in found):
            self.alert_seldom("cross-check", 6 * 3600, "warning", Msg("no_cross_check", node=host_of(current)))

    def look_back_to(self, latest):
        """The oldest block that can hold a change still waiting: the longest wait is 3 x the delay, and it stays
        executable for 14 days more. With a number in "startBlock" (the vault's creation) that block."""
        first = self.cfg.get("startBlock", "latest")
        if first != "latest":
            return int(first)
        try:
            delay = self.nodes.call("eth_call", {"to": self.vault, "data": selector("delay()")}, "latest", parse=num)
            when = lambda n: self.nodes.call("eth_getBlockByNumber", hex(n), False, parse=lambda b: num(b["timestamp"]))  # noqa: E731
            sample = min(latest, 1000)
            per_block = max((when(latest) - when(latest - sample)) / max(sample, 1), 0.05)
            return max(0, latest - int((3 * max(delay, 86_400) + 14 * 86_400) / per_block))
        except Exception as e:  # noqa: BLE001
            say(f"  (how far to look back is unknown: {self.nodes.why(e)})")
            return max(0, latest - 1_000_000)

    def look_back(self, budget=1.0):
        """After the first start: a little further into the past with every poll, while the present is being watched."""
        todo, end = self.state["lookBack"], time.monotonic() + budget
        if not todo or time.time() < self.next_look_back:
            return
        while todo["next"] >= todo["until"] and time.monotonic() < end:
            last, first = todo["next"], max(todo["until"], todo["next"] - 4999)

            def read():
                # from two nodes: some public ones drop old events without saying so
                found, problem = [], None
                for url in self.log_nodes():
                    if len(found) == 2 or (found and time.monotonic() < self.resting.get(url, 0)):
                        break
                    try:
                        found.append((self.logs_from(url, first, last, ["OperationScheduled"], patient=True), host_of(url)))
                    except Exception as e:  # noqa: BLE001
                        problem = e
                return first, found, problem
            done = self.beside_the_loop("look back", read)
            if done is None:
                return
            first, found, problem = done
            if not found:  # the present matters more; go on in a minute
                self.next_look_back = time.time() + 60
                return say(f"  (looking back stopped at block {last}: {self.nodes.why(problem)}; again in a minute)")
            noted = [self.handle(logs, source) for logs, source in found]
            self.state["redo"] = None  # these blocks are far back: this loop reads them again itself
            if not any(noted):
                self.next_look_back = time.time() + 60
                return
            if len(found) < 2 and len(self.nodes.urls) > 1:
                self.alert_seldom("cross-check", 6 * 3600, "warning", Msg("no_cross_check", node=host_of(self.nodes.current)))
            todo["next"] = first - 1
        if todo["next"] < todo["until"]:
            self.state["lookBack"] = None
            self.alert("info", Msg("looked_back", block=todo["until"]))

    def has_role(self):
        return self.nodes.call("eth_call", {"to": self.vault, "data": selector("isGuardian(address)") + word(self.guardian)}, "latest",
                               parse=num) == 1

    def check_guardian(self, now=None):
        """Every hour: is the key still a guardian, and can it pay for a transaction?"""
        now = now if now is not None else time.time()
        if not self.guardian or now < self.next_check:
            return
        role = self.has_role()
        balance = self.nodes.call("eth_getBalance", self.guardian, "latest", parse=num)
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
        print(f"TELEGRAM_CHAT_ID={cid}    # {name}")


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
        if self.clock() < self.next:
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
