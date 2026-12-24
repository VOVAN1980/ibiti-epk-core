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
| A cancel fails while the change is still in the vault | presses `panic()` (pause, and end every policy, every session and every pending change except the removal or replacement of a guardian and the recovery key's new admin), and tries every minute until it goes through or the change is gone |
| 3 unexpected changes within an hour | presses `panic()` if one of them is still waiting: one transaction ends all of them (what a panic does not end is cancelled one by one). The next 3 get the next one, and the same change scheduled 3 times counts like 3. The vault is asked about up to 50 changes in one request, so thousands of dead changes do not hide a living one |
| More than 1,000 unexpected changes that it has not even looked at yet | presses `panic()` at once, whether or not one of them is still waiting |
| The recovery key proposes a new admin (`recoverAdmin`) that was not approved | cancels it, however often. It is never a reason for `panic()`: a panic would not stop it, but it would end the replacement of a stolen recovery key. (A new admin scheduled with the **admin** key is a change like any other) |
| A change that was not approved gets executed | presses `panic()` (found only later, on a vault that is already paused: an alert) |
| One block holds so many changes that no node can list it | presses `panic()` once: somebody has paid for hiding one there |
| Pause, evacuation, admin change, epoch bump, upgrade, change of a guardian, the recovery key, the cold wallet, the evacuator, the co-signer, the session manager, the delay or a destination | sends an alert |
| A change would remove another guardian | raises a **GUARDIAN REMOVAL** alarm and cancels it (a panic does not end such a change) |
| A change would remove this very guardian | raises the alarm **THIS GUARDIAN IS BEING REMOVED** before all others, repeats it every 5 minutes while the change waits, and presses `panic()` once, as soon as two nodes have confirmed the change. The vault does not let a guardian cancel its own removal, so another guardian or the owner must (one that was scheduled before this key was a guardian it can cancel, and does) |
| A node fails, lags behind or answers for another chain | goes on with the others; sends an alert when it was the one in use, and for any node that has given no usable answer for ten minutes (once a day) |
| Thousands of small events in a few blocks, too many for a node to list (one stolen key can do that for a few dollars, to hide a change) | asks for the changes alone, down to single blocks and their receipts, cancels them as usual, and sends an alert: a key may be stolen |
| No node can be read 5 times in a row | sends an alert (the vault is not being watched); what it knows already is still cancelled |
| The guardian key is almost out of gas, or is no longer a guardian of the vault | sends an alert (checked every hour) |

It only uses a guardian's own buttons, `cancel(id)` and `panic()`. A guardian can never move funds,
so even a stolen Watchtower key can at worst panic the vault (which also ends policies,
sessions and most pending changes), tighten its settings (remove payees, spenders, the evacuator and the session manager, lower limits,
close envelopes) and veto the owner's changes until it is replaced through the timelock. After replacing a stolen guardian key, compare
all of these settings with what you had set: none of them comes back by itself.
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
  to open it at the start (the Docker image does not have it). The key is then in this program's memory, so run the Watchtower on a machine of its own.
- `expected` lists the owner's pre-approved changes, either as an upgrade
  (`{"upgradeTo": <release>, "salt": "<text>"}`), as `{"data": "0x…", "salt": …}` or as an operation
  `{"id": "0x…"}`. The Watchtower computes ids exactly like `EPKVault.hashOperation`; a unit test
  compares them with the deployed vault and with Foundry.
- Alerts go to the console and `watchtower/alerts.log`, and to Telegram and a webhook when configured
  (next section).
- Progress is kept in `watchtower/state.json`, so a restart continues where it stopped, also in the middle of a
  cancel. On the very first start it also looks for older changes that are still waiting: the last 3,000 blocks at
  once, then further back beside the daily work, through every node, as far as a change can still be executed (or to the
  block in `startBlock`).

**An approval is for one time.** Data and salt of a change are public once it is on the chain, so a thief with the admin key could
schedule exactly the same again. As soon as an entry of `expected` has been carried out, it is not approved any more, also when it is scheduled again in the very next
transaction: use a new salt every time, and take used entries out. What was carried out before the first start, or before the state file
was lost, it cannot know.

**Before you start it for the first time, or again after it was off:** if you executed a change yourself meanwhile, or in the hour before
the first start, list it in `expected` first.
An executed change that nobody approved makes it press `panic()`, because it cannot know that it was you.

## Run it around the clock

`config.example.json` is a starting point for a server; `Dockerfile` + `docker-compose.yml` (Docker) or
`epk-watchtower.service` (systemd) keep it running and start it again after a crash or a reboot. The setup steps
are in those files. The Docker files have not been tried on a live server yet.

| What can go wrong | What it does |
|---|---|
| A node goes down, lags, limits requests or answers nonsense | List **three** or more in `rpcs`, from different providers, and at least two that serve events (`eth_getLogs`): many free addresses do not, or only a few requests a minute, and then you get the alert "no other node could confirm". A free API key of a provider usually solves it; look at how many blocks one request may cover there (some free plans allow only 5–10: it works, but costs many more requests, see below). Every node is read for itself, so one that is slow or fails holds up nobody, and a signed response goes out through all of them at once |
| **One node lies**: invents events, hides events, or says "mined" when nothing was mined | Nothing counts as a fact before **two** nodes say it: that a change is gone, that a cancel was mined, that something was executed, where the chain is. (A node that has not answered at all for ten minutes, or whose chain has stood still that long while another node's goes on, `deadNodeSeconds`, no longer counts; if then only one is left, that one is believed. "Too many requests" is an answer.) What one node says alone is looked into, but it never replaces what others have said and never counts as done: when the next node reports the same event, it is looked at again. A change goes on the list at once and two nodes' reports are cancelled at once; any other event is told when a second node has it too, or with the remark "only … says so". After five inventions a node gets little room, and no gas, for an hour. About the transaction number, the price and the result every node is believed only about itself: it gets the transaction with the number it names, until it says itself that this one was mined, so a lie there keeps nobody else from working. With only two nodes, also while the third is away, a lie is a draw: what needs a panic then leads to an alarm only, until a second node confirms it. For a cancel it goes on trying, which can cost gas for a cancel or two per try that were not needed, but cannot tell you for sure. If the whole chain stands still for ten minutes and the lying node alone goes on, that one is believed until the chain moves again. Use three |
| A node shows an old state of the vault | Whether a change is still waiting is asked at one exact block; a node that does not have it does not count. The majority counts, and an event that would lead to a panic must be confirmed by a second node. If the nodes disagree, it looks again instead of pressing panic |
| A node leaves out an event, or the chain reorganises | Each node is read from where it was itself: the current one on every poll, the others every half minute (`otherNodesSeconds`), and at once when one node alone reports something new. The last 200 blocks are read again each time, the last 3,000 every 3 minutes (`overlapBlocks`, `recheckBlocks`, `recheckMinutes`); from a node that takes only N blocks per request about 4 × N (at least 20) and 40 × N. Nothing is handled twice. If no other node can confirm, you get an alert. About every change that is settled the vault is asked once more after 10 minutes and after an hour, in case a reorganisation has brought it back |
| A response is not mined | Sent again with a higher fee, up to `maxGasPriceGwei`; a panic outbids a cancel that is stuck. Every unexpected change stays on a list, checked in the vault's own storage, until it is really gone. A panic is checked too: is the vault paused? |
| A node reports an absurd gas price | The middle of all nodes' answers is used (of two the lower one), never above the cap; too low a price is raised for the node that asks for it, until it takes the transaction and the transaction is mined. The gas limit never exceeds 300,000 |
| The program hangs | It ends itself after 5 minutes without progress (`stuckSeconds`), and Docker or systemd starts a fresh one |
| It was off for days, or one node was | The present is read first, the blocks in between beside it; nothing is skipped |
| This computer's clock is wrong | The nodes are compared with each other, not with the clock, and you get an alert when it is more than two minutes off, ahead or behind. Keep the clock right all the same |
| Power cut in the middle | The state file is replaced in one step, and a response that was due is sent after the restart |
| The server itself dies | A dead process cannot alert anyone. Create a check at an outside monitor (for example healthchecks.io) and put its address in `WATCHTOWER_PING_URL`: it is called once a minute, only while **every** vault is really being watched, and the monitor alerts you when the calls stop |

**Two of them.** One Watchtower cannot stop its own removal. Run two on separate hosts, with separate guardian
keys, nodes and alert channels. They do not disturb each other: the slower one sees that the change is gone.

**Several vaults.** `vaults` in the config lists them; each is watched in its own thread and keeps its own state and
log. Do not use one guardian key for vaults of different customers: whoever steals it could pause them all.

**Requests.** In a quiet hour the current node gets about 2,300 requests and every other one about 1,300 (measured with three
nodes and the default settings). If a node takes only 100 blocks per event request it is about 5,300 and 2,100, with only 10
blocks about 8,900 and 3,800. Free addresses with a small hourly limit are not enough for that; raise `pollSeconds` or use an
API key.

**For a commercial service.** Free public nodes alone are for the test networks. A Watchtower that guards customers' vaults
needs:

- **Professional nodes** with guaranteed availability and request limits well above the numbers in "Requests", for all vaults
  added up. Which providers and how many is decided before the commercial start. What the program needs: a fact takes two
  nodes that agree, so the failure of any one of them must still leave two that work.
- **An alert channel somebody reads at any hour**, and `WATCHTOWER_PING_URL` at an outside monitor. The Watchtower tells you
  when a node has given no usable answer for ten minutes, when no other node can confirm the recent events, and when no node
  can be read at all; the outside monitor tells you when the Watchtower itself is gone.
- **A test with these very nodes before the start**, under the real load, also with one of them switched off.

**Gas.** Keep some native coin on the guardian key; below `minGasBalance` (0.005) you get an alert. A cancel costs about
35,000 gas, a panic about 39,000.

## Alerts: Telegram and webhook

Alerts are delivered by a background thread with three tries per channel. A slow or unreachable
channel never delays a `cancel` or a `panic`: the Watchtower acts first, the message follows (a unit
test holds a channel stuck and checks that the cancel still goes out at once). Alarms a person must act on overtake
everything that is still waiting in a channel, and are tried for up to half an hour; if Telegram asks for patience, it waits as
long as it is told to.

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
{"source": "epk-watchtower/1.3", "time": "2026-11-11T08:00:00Z", "level": "critical",
 "event": "unexpected_scheduled", "vault": "0x38bc…", "chainId": 97,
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

1. The Watchtower watches the demo vault `0xDfa35ce3…4D711e` (EPKVault 2.4.2, 5-minute timelock; run of 2026-12-24) with the
   guardian2 key; `config.bsc-testnet.json` pre-approves nothing, so every scheduled change is treated as
   unexpected.
2. An attacker who holds the **real admin key** schedules `addDestination(0xBAD1)` — the one change
   that would let money leave the vault for their own address
   ([0xba87a851…](https://testnet.bscscan.com/tx/0xba87a85178be1b17f8c0b0c3a9dd6c3d998a2a3c2b61fdab6342f07301a9e6eb), block 150423364).
3. The Watchtower cancels it **15 blocks (6.8 seconds) later**
   ([0xc4a41536…](https://testnet.bscscan.com/tx/0xc4a41536fef4534f769061efedd591cce8464b2a009ed81194b99acd3d318529), block 150423379).
4. The attacker tries to execute the change anyway and is rejected with `UnknownOperation()` — the
   change no longer exists (proven by the execution trace of that transaction;
   [0x0c18caba…](https://testnet.bscscan.com/tx/0x0c18cabaee3147b639d35110ba341e69062d3527545f71e4c4c3aa08031e3c7d)).
   `0xBAD1` never became an allowed destination; the vault balance stayed 9,940 eUSD.
5. The attacker then tries the emergency route: `setColdWallet(0xBAD2)`, so that an evacuation would pay
   them ([0xd89c1045…](https://testnet.bscscan.com/tx/0xd89c10452877c5b95c323e7d85d0920dbd8f774f80fbf7907b156a6b40cc1933)). The Watchtower raises the **COLD WALLET CHANGE** alarm and
   cancels it **10 blocks (4.5 seconds) later** ([0x7220e49d…](https://testnet.bscscan.com/tx/0x7220e49df9b9df1e0001c746fbe28bbcb6ab4eb42ef3f46609b0255fc47b4fb6)); executing it anyway
   fails with `UnknownOperation()`. The owner's recovery key then evacuates all 9,940 eUSD to the cold wallet
   registered at setup ([0xf3ef850c…](https://testnet.bscscan.com/tx/0xf3ef850c343d672ba6bba9e553c71be43e479e8f59391218b427518bd1e67850)), and the Watchtower reports the vault paused.

The Watchtower's own log of that run: `deployments/bsc-testnet/watchtower/2026-12-24-alerts.log`.
All of it is re-checked by `scripts/v2/verify_evidence.py` (steps W1–W3 and E1–E5, [`docs/TESTNET_V2.md`](../docs/TESTNET_V2.md)).

The same demo ran on **opBNB Testnet** on 2026-12-24 (`config.opbnb-testnet.json`, polling every 2 seconds): the
stolen key's change was cancelled 34 blocks (8.5 seconds) after it was mined, the cold-wallet redirect 33 blocks
(8.3 seconds) later; opBNB makes a block every 0.25 seconds. Log: `deployments/opbnb-testnet/watchtower/2026-12-24-alerts.log`,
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
