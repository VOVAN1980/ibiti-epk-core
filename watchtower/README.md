# EPK Watchtower

An automatic guardian for an EPK v2 vault. Status: **working on BSC Testnet and opBNB Testnet** (live demo
below); not audited; licensed under the IBITI Labs EPK License ([`LICENSE`](../LICENSE)) like the rest of EPK.

## Why it exists

An `EPKVault` never applies a loosening change at once — a new payment destination, a higher limit,
a new admin, weaker guardians, a shorter delay, an upgrade. The change waits in a timelock, and
during the wait any guardian can cancel it. That is what protects a customer whose admin key or
server is stolen: the thief's change can be stopped before it takes effect.

But it only helps if somebody is watching. People sleep, travel and miss notifications. The
Watchtower watches instead: a guardian that keeps watching as long as it runs. You host it yourself, on a server
that is always on ([below](#run-it-around-the-clock)).

## What it does

| Event in the vault | Watchtower |
|---|---|
| A change the owner approved in advance (listed in the config) is scheduled | leaves it alone, logs it |
| **Any other change is scheduled** | **cancels it at once** with its guardian key, sends an alert |
| Another guardian or the owner cancelled it first | says so; no panic |
| A cancel fails while the change is still in the vault | presses `panic()` (pause + revoke all sessions, policies and pending changes), and tries every minute until it goes through or the change is gone |
| 3 unexpected changes within an hour | presses `panic()`: one transaction ends all of them. The next 3 get the next one, so flooding the vault with changes does not wear the Watchtower out |
| A change that was not approved gets executed | presses `panic()` (found only later, on a vault that is already paused: an alert) |
| Pause, evacuation, admin change, epoch bump, upgrade, change of a guardian, the recovery key, the cold wallet, the evacuator, the co-signer, the session manager, the delay or a destination | sends an alert |
| A change would remove another guardian | raises a **GUARDIAN REMOVAL** alarm and cancels it (a panic does not end such a change) |
| A change would remove this very guardian | raises the alarm and presses `panic()` once. The vault does not let a guardian cancel its own removal, so another guardian or the owner must |
| A node fails, lags behind or answers for another chain | moves to the next node in the config, sends an alert |
| No node can be read 5 times in a row | sends an alert (the vault is not being watched) |
| The guardian key is almost out of gas, or is no longer a guardian of the vault | sends an alert (checked every hour) |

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
python watchtower/epk_watchtower.py --config watchtower/config.bsc-testnet.json --health   # exit code 0: a running one is up to date
python -m unittest discover -s watchtower -p "test_*.py" -v                                # unit tests, no network
```

- Python 3.8+, no packages. It hashes and signs by itself, so a server needs nothing else; the signing code is
  checked against Foundry's `cast`, and every signature is verified before it is sent.
- The config holds no secrets: the guardian key is read from the environment variable or `.env` entry named in
  `guardianKeyEnv`. It is never printed, written, or put on a command line.
- Better, keep the key encrypted: create a Foundry keystore (`cast wallet import watchtower --interactive`), put its
  path in `guardianKeystore`, and its password in `WATCHTOWER_KEYSTORE_PASSWORD`. Foundry's `cast` is needed only
  to open it at the start. The key is then in this program's memory, so run the Watchtower on a machine of its own.
- `expected` lists the owner's pre-approved changes, either as an upgrade
  (`{"upgradeTo": <release>, "salt": "<text>"}`), as `{"data": "0x…", "salt": …}` or as an operation
  `{"id": "0x…"}`. The Watchtower computes ids exactly like `EPKVault.hashOperation`; a unit test
  compares them with the deployed vault and with Foundry.
- Alerts go to the console and `watchtower/alerts.log`, and to Telegram and a webhook when configured
  (next section).
- Progress is kept in `watchtower/state.json`, so a restart continues where it stopped, also in the middle of a
  cancel. On the very first start it also looks for older changes that are still waiting: the last 3,000 blocks at
  once, then further back with every poll, as far as a change can still be executed (or to the block in `startBlock`).

**Before you start it again after it was off:** if you executed a change yourself meanwhile, list it in `expected` first.
An executed change that nobody approved makes it press `panic()`, because it cannot know that it was you.

## Run it around the clock

`config.example.json` is a starting point for a server; `Dockerfile` + `docker-compose.yml` (Docker) or
`epk-watchtower.service` (systemd) keep it running and start it again after a crash or a reboot. The setup steps
are in those files. The Docker files have not been tried on a live server yet.

| What can go wrong | What it does |
|---|---|
| A node goes down, lags, limits requests or answers nonsense | List **three** or more in `rpcs`, from different providers, and at least two that serve events (`eth_getLogs`): many free addresses do not, or only a few requests a minute, and then you get the alert "no other node could confirm". A free API key of a provider usually solves it. Reads move to the next one, all of them are compared every half minute, and a signed response goes out through all of them at once |
| A node shows an old state of the vault | Whether a change is still waiting is asked at one exact block; a node that does not have it does not count. The majority counts, and an event that would lead to a panic must be confirmed by a second node. If the nodes disagree, it looks again instead of pressing panic |
| A node leaves out an event, or the chain reorganises | The last 200 blocks are read again on every poll, the last 3,000 every 3 minutes from the other nodes (`overlapBlocks`, `recheckBlocks`, `recheckMinutes`). Nothing is handled twice. If no other node can confirm, you get an alert |
| A response is not mined | Sent again with a higher fee, up to `maxGasPriceGwei`; a panic outbids a cancel that is stuck. Every unexpected change stays on a list, checked in the vault's own storage, until it is really gone. A panic is checked too: is the vault paused? |
| A node reports an absurd gas price | The middle of all nodes' answers is used, never above the cap; too low a price is raised until the nodes take it |
| The program hangs | It ends itself after 5 minutes without progress (`stuckSeconds`), and Docker or systemd starts a fresh one |
| Power cut in the middle | The state file is replaced in one step, and a response that was due is sent after the restart |
| The server itself dies | A dead process cannot alert anyone. Create a check at an outside monitor (for example healthchecks.io) and put its address in `WATCHTOWER_PING_URL`: it is called once a minute, only while **every** vault is really being watched, and the monitor alerts you when the calls stop |

**Two of them.** One Watchtower cannot stop its own removal. Run two on separate hosts, with separate guardian
keys, nodes and alert channels. They do not disturb each other: the slower one sees that the change is gone.

**Several vaults.** `vaults` in the config lists them; each is watched in its own thread and keeps its own state and
log. Do not use one guardian key for vaults of different customers: whoever steals it could pause them all.

**Gas.** Keep some native coin on the guardian key; below `minGasBalance` (0.005) you get an alert. A cancel costs about
35,000 gas, a panic about 39,000.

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
{"source": "epk-watchtower/1.2", "time": "2026-11-11T08:00:00Z", "level": "critical",
 "event": "unexpected_scheduled", "vault": "0x3554…", "chainId": 97,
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

## What it cannot do

- Cancel the removal of itself. Another guardian, the owner or the recovery key must; that is why there are two.
- Keep up without limit on vaults **before release 2.4.1**: there a stolen admin key can schedule any number of guardian
  replacements, each needs its own cancel, and a panic does not end them. From 2.4.1 the vault allows one per guardian.
- Protect a vault whose owner's changes it does not know: list them in `expected`.

## Not yet

- A hosted service run by IBITI Labs. Today every owner runs their own.
- More alert channels: e-mail, Discord, Slack, then PagerDuty / SMS (they plug in like the two above).
- Approving changes by a signed message from the owner instead of editing the config.
- A TypeScript version in SDK v2.
