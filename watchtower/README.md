# EPK Watchtower

An automatic guardian for an EPK v2 vault. Status: **working on BSC Testnet and opBNB Testnet** (live demo
below); not audited; licensed under the IBITI Labs EPK License ([`LICENSE`](../LICENSE)) like the rest of EPK.

## Why it exists

An `EPKVault` never applies a loosening change at once — a new payment destination, a higher limit,
a new admin, weaker guardians, a shorter delay, an upgrade. The change waits in a timelock, and
during the wait any guardian can cancel it. That is what protects a customer whose admin key or
server is stolen: the thief's change can be stopped before it takes effect.

But it only helps if somebody is watching. People sleep, travel and miss notifications. The
Watchtower watches instead: a guardian that keeps watching as long as it runs (always-on hosting is the next step).

## What it does

| Event in the vault | Watchtower |
|---|---|
| A change the owner approved in advance (listed in the config) is scheduled | leaves it alone, logs it |
| **Any other change is scheduled** | **cancels it at once** with its guardian key, sends an alert |
| A cancel fails, or 3 unexpected changes arrive within an hour | presses `panic()` (pause + revoke all sessions, policies and pending changes) |
| A change that was not approved gets executed | presses `panic()` |
| Pause, admin change, epoch bump, guardian / delay / destination change | sends an alert |
| A change would remove a guardian | cancels it if it can and raises a **GUARDIAN REMOVAL** alarm: the removed guardian cannot veto its own removal, so another guardian or the owner must |
| The node cannot be read 5 times in a row | sends an alert (the vault is not being watched) |

It only uses a guardian's own buttons, `cancel(id)` and `panic()`. A guardian can never move funds,
so even a stolen Watchtower key can at worst pause or panic the vault (panic also revokes policies,
sessions and pending changes) and veto the owner's changes until it is replaced through the timelock.
One Watchtower cannot stop its own removal: run two, on separate hosts, with separate guardian keys. Run the Watchtower on a different machine from the admin key — that is the point.

A `panic` also invalidates changes the owner approved; the owner simply schedules them again once
the incident is over.

## Run it

```bash
python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json            # live
python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json --dry-run  # decide only, send nothing
python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json --test-alert  # check Telegram / webhook
python -m unittest discover -s watchtower -p "test_*.py" -v                                # 30 tests, no network
```

- Python 3.8+, no packages (its own keccak256). Signing uses Foundry's `cast`.
- Config (`config.bsc-testnet.json`) holds no secrets: the guardian key is read from the environment
  variable or `.env` entry named in `guardianKeyEnv` and is never printed or written.
- `expected` lists the owner's pre-approved changes, either as an upgrade
  (`{"upgradeTo": <release>, "salt": "<text>"}`), as `{"data": "0x…", "salt": …}` or as an operation
  `{"id": "0x…"}`. The Watchtower computes ids exactly like `EPKVault.hashOperation`; a unit test
  compares them with the deployed vault and with Foundry.
- Alerts go to the console and `watchtower/alerts.log`, and to Telegram and a webhook when configured
  (next section).
- Progress is kept in `watchtower/state.json`, so a restart continues where it stopped.

## Alerts: Telegram and webhook

Alerts are delivered by a background thread with three tries per channel. A slow or unreachable
channel never delays a `cancel` or a `panic`: the Watchtower acts first, the message follows (a unit
test holds a channel stuck and checks that the cancel still goes out at once).

| Channel | Gets | Set in `.env` (never in the config or git) |
|---|---|---|
| Telegram | `warning` and `critical` (change `telegramMinLevel` to `info` for everything) | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` |
| Webhook (your own system) | everything from `info` up (`webhookMinLevel`) | `WATCHTOWER_WEBHOOK_URL`, optional `WATCHTOWER_WEBHOOK_SECRET` |

Both channels also get the start message, a "stopped" message and a **daily "still watching"
heartbeat** (`heartbeatHours`, `0` = off), so a Watchtower that went silent is noticed.

**Language, per channel:** `telegramLanguage` and `webhookLanguage` take `"en"`, `"ru"` or both
(`"en+ru"`). Every alert exists in every language (a unit test checks it); a new language is one more
column in `MESSAGES` and `TIMELOCKED_RU`-style descriptions in `epk_watchtower.py`. The console and
the log file stay in English.

**Telegram in four steps**

1. In Telegram open the official **@BotFather** (blue check mark — not a look-alike from search),
   send `/newbot` and pick a name. It answers with a token.
2. Put the token into `.env` as `TELEGRAM_BOT_TOKEN=…` (never paste it into a chat or a commit).
3. Send any message to your new bot (or add it to a group and write there), then run
   `python watchtower/epk_watchtower.py --config <config> --telegram-chat-id` and copy the printed
   `TELEGRAM_CHAT_ID=…` line into `.env`.
4. `python watchtower/epk_watchtower.py --config <config> --test-alert` — the message must arrive.

**Webhook.** Each alert is a `POST` with this JSON body:

```json
{"source": "epk-watchtower/1.1", "time": "2026-11-11T08:00:00Z", "level": "critical",
 "event": "unexpected_scheduled", "vault": "0x1538…", "chainId": 97,
 "text": "UNEXPECTED change scheduled by 0x… — cancelling 0x…",
 "texts": {"en": "UNEXPECTED change scheduled by 0x… — cancelling 0x…",
           "ru": "НЕОЖИДАННОЕ изменение запланировал 0x… — отменяю 0x…"}}
```

`event` names the kind of alert for automation (`unexpected_scheduled`, `cold_wallet_change`,
`panic`, `heartbeat`, …); `text` is in the channel's language, `texts` carries all of them.

With a secret set, the request carries `X-EPK-Timestamp` and
`X-EPK-Signature: sha256=<HMAC-SHA256(secret, timestamp + "." + body)>`. The receiver recomputes it
over the raw body and rejects a mismatch or an old timestamp.

## Live demo on BSC Testnet — "the admin key was stolen"

1. The Watchtower watches the demo vault `0x3554E538…5e2AB8` (EPKVault 2.4.0, 5-minute timelock; run of 2026-12-10) with the
   guardian2 key; `config.bsc-testnet.json` pre-approves nothing, so every scheduled change is treated as
   unexpected.
2. An attacker who holds the **real admin key** schedules `addDestination(0xBAD1)` — the one change
   that would let money leave the vault for their own address
   ([0xfbc80852…](https://testnet.bscscan.com/tx/0xfbc808526f7acba53c9e98d8172129e28268a2d9d5a152bc310e18ef1043d972), block 147750841).
3. The Watchtower cancels it **6 blocks (about 3 seconds) later**
   ([0xcc9cdbf2…](https://testnet.bscscan.com/tx/0xcc9cdbf2484dd6cbbc1d4559ca36aaa22b9db80fcdb4f794fab6def50fcadd57), block 147750847).
4. The attacker tries to execute the change anyway and is rejected with `UnknownOperation()` — the
   change no longer exists (proven by the execution trace of that transaction;
   [0xf7966da9…](https://testnet.bscscan.com/tx/0xf7966da91a95851886944db141671ee6ef8e0d17a47cf51dd510a697f4f66382)).
   `0xBAD1` never became an allowed destination; the vault balance stayed 9,940 eUSD.
5. The attacker then tries the emergency route: `setColdWallet(0xBAD2)`, so that an evacuation would pay
   them ([0x901224e6…](https://testnet.bscscan.com/tx/0x901224e664e32dfda0ae36cd397ab94ce87fb392bd0ce419142b26580aa7b162)). The Watchtower raises the **COLD WALLET CHANGE** alarm and
   cancels it **4 blocks (about 2 seconds) later** ([0xc72b9dd1…](https://testnet.bscscan.com/tx/0xc72b9dd132322b49356525b6db7397063010c8fcdabe2ead1451eeab939ec809)); executing it anyway
   fails with `UnknownOperation()`. The owner's recovery key then evacuates all 9,940 eUSD to the cold wallet
   registered at setup ([0x1efb3bd5…](https://testnet.bscscan.com/tx/0x1efb3bd53639b744d9f9fe1909b93307ed1a2623de5870b92519d52a3f28f905)), and the Watchtower reports the vault paused.

The Watchtower's own log of that run: `deployments/bsc-testnet/watchtower/2026-12-10-alerts.log`.
All of it is re-checked by `scripts/v2/verify_evidence.py` (steps W1–W3 and E1–E5, [`docs/TESTNET_V2.md`](../docs/TESTNET_V2.md)).

The same demo ran on **opBNB Testnet** on 2026-12-10 (`config.opbnb-testnet.json`, polling every 2 seconds): the
stolen key's change was cancelled 33 blocks (about 8 seconds) after it was mined, the cold-wallet redirect 35 blocks
(about 9 seconds) later; opBNB makes a block every 0.25 seconds. Log: `deployments/opbnb-testnet/watchtower/2026-12-10-alerts.log`,
evidence: [`docs/TESTNET_OPBNB.md`](../docs/TESTNET_OPBNB.md).

Rehearsed on a local fork as well: the attack above, an approved upgrade (left alone), and a burst of
three unexpected changes (each cancelled, then `panic`).

## Not yet

- A hosted, always-on deployment (in progress); several vaults per process.
- More alert channels: e-mail, Discord, Slack, then PagerDuty / SMS (they plug in like the two above).
- Approving changes by a signed message from the owner instead of editing the config.
- A TypeScript version in SDK v2.
