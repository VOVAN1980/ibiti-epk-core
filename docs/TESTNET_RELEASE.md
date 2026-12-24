# EPKVault 2.4.2 on BSC Testnet and opBNB Testnet — what our own audit found, fixed

Release 2.4.2 carries every fix of our own audit before the independent one. What was wrong, how it is fixed and which test
shows it: [`SECURITY_REVIEW_v2.md` §1g](SECURITY_REVIEW_v2.md). No way was found to take money beyond the limits. The findings
that matter most to a vault's owner:

- a stolen evacuator key could end every pending change again and again, its own removal included. It is now removed at once,
  by the admin or any guardian;
- a stolen recovery key could end its own replacement the same way. That one change now outlives the evacuations of that key;
- an urgent fix could be held up in the registry by another release listed before it. The council now names the release the
  fix builds on;
- a DEX router had to be an allowed payee, and what is sent to a router can be taken by anyone. Routers are now *spenders*:
  they may take tokens through an approval and never receive a plain transfer;
- round trips within one batch hardly counted against the limit. DexGuard refuses them.

No vault held real funds: EPK runs on test networks only and is **not independently audited**.

Because these are real fixes, the release went out on 2026-12-24 the way an urgent fix would go out on a mainnet
([`FAST_TRACK_v2.md`](FAST_TRACK_v2.md)), only with the minute-scale clocks of public test networks:

1. The registry owner deploys the release and proposes it. Alone it cannot make it usable before the public window ends.
2. The **security council**, a second key, flags the patch as urgent. Alone it cannot list any code.
3. Each vault's owner decides, and the vault then waits its own timelock: at least **1 hour** on a mainnet instead of
   the 2-day upgrade wait, **5 minutes** on test networks. Its guardians can veto.

A vault keeps the registry it was created with, and the registry's rules changed with 2.4.2, so new vaults get a new registry
and factory. **A vault that comes from an older release** keeps its payees and its guards; what to do after the upgrade is in
[`INTEGRATION_v2.md`](INTEGRATION_v2.md).

## Contracts

The code is the same on both networks. Each implementation deploys its own emergency module, so the addresses and code
hashes differ (the module's address is an immutable in the vault code).

**BSC Testnet** (chainId 97, explorer [testnet.bscscan.com](https://testnet.bscscan.com))

| Contract | Address |
|---|---|
| EPKVault 2.4.2 implementation (24,452 bytes) | [0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a](https://testnet.bscscan.com/address/0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a) |
| EPKVaultEmergency — its emergency module (4,247 bytes) | [0x55E5A81ad38C0681B16DF2eF97aD4091b803185C](https://testnet.bscscan.com/address/0x55E5A81ad38C0681B16DF2eF97aD4091b803185C) |
| EPKRegistry for new vaults — the 2.4.2 rules, security council, genesis release 2.4.2 | [0x8983E0644f95364b133AD56ba45e006BE54041BD](https://testnet.bscscan.com/address/0x8983E0644f95364b133AD56ba45e006BE54041BD) |
| EPKVaultFactory — the SDK's public factory (`networks.bscTestnet.epk.factory`) | [0x6058f288453136946f6e5E5071dB975804e69B1a](https://testnet.bscscan.com/address/0x6058f288453136946f6e5E5071dB975804e69B1a) |
| The registry of the 2.4.1 vaults: 2.4.2 was fast-tracked there | [0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138](https://testnet.bscscan.com/address/0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138) |
| The registry of the 2.4.0 vaults: fast-tracked there too | [0x56B66a65300b2344c22191FD27a3C3Dccc958dfC](https://testnet.bscscan.com/address/0x56B66a65300b2344c22191FD27a3C3Dccc958dfC) |
| The registry of the oldest vaults (no council): 2.4.2 is listed there the normal way | [0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db](https://testnet.bscscan.com/address/0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db) |
| Upgrade demo vault: created on 2.4.1, now 2.4.2, same address, same 10 eUSD | [0x30d296B69716fd20409bC1235A2cA67C9b3d09d6](https://testnet.bscscan.com/address/0x30d296B69716fd20409bC1235A2cA67C9b3d09d6) |

Code hash on BSC Testnet: `0xab917b4b2d426e2b448694bd9bf758b963625da576719a43b61134c49f454675`.

**opBNB Testnet** (chainId 5611, explorer [testnet.opbnbscan.com](https://testnet.opbnbscan.com))

| Contract | Address |
|---|---|
| EPKVault 2.4.2 implementation (24,452 bytes) | [0x76F4A114c50092e1022473eF6c6da15c8c6723B1](https://testnet.opbnbscan.com/address/0x76F4A114c50092e1022473eF6c6da15c8c6723B1) |
| EPKVaultEmergency — its emergency module (4,247 bytes) | [0x592c4cD1AF935fcC8b06bF738de66322Bba1DA3f](https://testnet.opbnbscan.com/address/0x592c4cD1AF935fcC8b06bF738de66322Bba1DA3f) |
| EPKRegistry for new vaults — the 2.4.2 rules, security council, genesis release 2.4.2 | [0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd](https://testnet.opbnbscan.com/address/0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd) |
| EPKVaultFactory — the SDK's public factory (`networks.opbnbTestnet.epk.factory`) | [0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF](https://testnet.opbnbscan.com/address/0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF) |
| The registry of the 2.4.1 vaults: 2.4.2 was fast-tracked there | [0x3Bb2d763d6171b355F8110b7ad695773d9d1de92](https://testnet.opbnbscan.com/address/0x3Bb2d763d6171b355F8110b7ad695773d9d1de92) |
| The registry of the 2.4.0 vaults: fast-tracked there too | [0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5](https://testnet.opbnbscan.com/address/0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5) |
| The registry of the oldest vaults (no council): 2.4.2 is listed there the normal way | [0x81Ac99466291D2324bf459c7345F5506D9b90158](https://testnet.opbnbscan.com/address/0x81Ac99466291D2324bf459c7345F5506D9b90158) |
| Upgrade demo vault: created on 2.4.1, now 2.4.2, same address, same 10 eUSD | [0x3995FdBDA2E0c8ef3A2872c65Eb94e968c726F37](https://testnet.opbnbscan.com/address/0x3995FdBDA2E0c8ef3A2872c65Eb94e968c726F37) |

Code hash on opBNB Testnet: `0x227f36d8af6f9b6b3b258d23e9f6337ccbcbeb43fe5b040fafb013b89850ee3e`.

The security council on both networks is the test key `0x714889FEae680E012302679130AE880B010b9560`, separate from the registry
owner. Who holds the two multisigs on a mainnet is not decided yet ([`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md)).

## What happened (2026-12-24, times UTC)

**BSC Testnet**

| Step | Who | Time | Transaction |
|---|---|---|---|
| A small vault on release 2.4.1, through its public factory; setup finished, 10 eUSD in it | vault owner | 22:06:14 – 22:06:18 | [0x5a9b31b0…](https://testnet.bscscan.com/tx/0x5a9b31b0acaacdd4b4a99bab33a820db5a8f9b460266928d95e4e2e1642e24be), [0x044c75df…](https://testnet.bscscan.com/tx/0x044c75dff129a32779ec1130e76cfd95a6a141f497b9c2a736b0ebf29c27b5df) |
| EPKVault 2.4.2 deployed (its constructor creates the emergency module) | registry owner | 22:10:44 | [0x3087585d…](https://testnet.bscscan.com/tx/0x3087585dc25a9bee05fe3d22ee56947363421090e96b57ef55a92d1db8722421) |
| Proposed in the registry of the 2.4.1 vaults: a 5-minute public window starts | registry owner | 22:10:48 | [0x8234ec5c…](https://testnet.bscscan.com/tx/0x8234ec5cf0f9a4dc2f7933b27830261536157f655fb23281a2dc436d9e7a64f8) |
| Proposed in the registry of the 2.4.0 vaults | registry owner | 22:10:51 | [0x9d79e256…](https://testnet.bscscan.com/tx/0x9d79e2569cfa154512bc1d7fa7eaab78a2332d60c4d5f322e3c3bbbdf50e6c71) |
| Proposed in the oldest registry, which has no council | registry owner | 22:10:55 | [0xbc325040…](https://testnet.bscscan.com/tx/0xbc32504056bb698f3a8023bf8c5b5f43d1f06523c5bbae7828e1a253306816f7) |
| **Flagged as an urgent fix in the first two registries: usable at once** | **security council** | 22:11:20, 22:11:22 | [0x1797bed0…](https://testnet.bscscan.com/tx/0x1797bed06555ea2add5c81dd6d441197f8ac8720904c872f36045cd8cbefff2d), [0x6e2f44f1…](https://testnet.bscscan.com/tx/0x6e2f44f1a27e90bfcda9297a20bc482e99e94ef05730c2ced50d0b03be30fd47) |
| The vault's owner schedules the upgrade with the SDK | vault owner | 22:11:37 | [0x07c088bb…](https://testnet.bscscan.com/tx/0x07c088bba92aa4be645f6b5205c1abe74e00d67ec4ffb1650a1ff36e55abe206) |
| Upgrade executed after the vault's own timelock: same address, same 10 eUSD | vault owner | 22:16:45 | [0xf9ab09f5…](https://testnet.bscscan.com/tx/0xf9ab09f55895ab4ecf9eb8e78de52f82e4c8a8fa6ca03ffb1fa0b03ef863c363) |
| Registry with the 2.4.2 rules for new vaults | registry owner | 22:17:02 | [0xe9e71ce7…](https://testnet.bscscan.com/tx/0xe9e71ce76acf83c2bc002f289eced6dfe861f5a60fabd6e053f1a51b20fe23af) |
| Public factory on it | registry owner | 22:17:03 | [0x671060b6…](https://testnet.bscscan.com/tx/0x671060b66163d7f2768ff4955a0c002d05f93f70b44fccdba51a2f00acdfbdce) |

**opBNB Testnet**

| Step | Who | Time | Transaction |
|---|---|---|---|
| A small vault on release 2.4.1, through its public factory; setup finished, 10 eUSD in it | vault owner | 22:06:37 – 22:06:39 | [0x21f126b6…](https://testnet.opbnbscan.com/tx/0x21f126b6053e20eed4635d8ac50b744f004b511beec1296714a8a843ba1e10be), [0x56f5dfd5…](https://testnet.opbnbscan.com/tx/0x56f5dfd5f3c133093b1a4485e8287e8aca4471c8def971f5f098aea293adc17d) |
| EPKVault 2.4.2 deployed (its constructor creates the emergency module) | registry owner | 22:07:58 | [0xb913592e…](https://testnet.opbnbscan.com/tx/0xb913592e81efeb95250f94fde3178803e067992bfb967f49f28007071a72a57e) |
| Proposed in the registry of the 2.4.1 vaults: a 5-minute public window starts | registry owner | 22:07:59 | [0x0e5b793e…](https://testnet.opbnbscan.com/tx/0x0e5b793eb3d10d44dd5e4ce0e19ca6f128782bbb1f83c44ec750609ca389497d) |
| Proposed in the registry of the 2.4.0 vaults | registry owner | 22:08:01 | [0xdbae3a3f…](https://testnet.opbnbscan.com/tx/0xdbae3a3fcb2a692de20305f9463722aa8d9c3f3c78870ee8fe27440275a49f53) |
| Proposed in the oldest registry, which has no council | registry owner | 22:08:02 | [0x28e4aaef…](https://testnet.opbnbscan.com/tx/0x28e4aaefbb89d10982aed82fed34c5f2273c446882f39b3bce872b72931e1aea) |
| **Flagged as an urgent fix in the first two registries: usable at once** | **security council** | 22:08:21, 22:08:22 | [0x054a55ec…](https://testnet.opbnbscan.com/tx/0x054a55ec7690ad023349dddb46acf3f025c8813eecaf46d90f162d46097d4d3e), [0x9f3f7430…](https://testnet.opbnbscan.com/tx/0x9f3f74304400d970d0490ee68b5f9fef53a7977225300edb96040a964f90d67b) |
| The vault's owner schedules the upgrade with the SDK | vault owner | 22:11:40 | [0x166b6e4a…](https://testnet.opbnbscan.com/tx/0x166b6e4a52e84b835b5df399368a12979227833e46a8f653a9897210c011fba6) |
| Upgrade executed after the vault's own timelock: same address, same 10 eUSD | vault owner | 22:16:46 | [0xd80b304a…](https://testnet.opbnbscan.com/tx/0xd80b304ae79a7218130fdee1b4077bf969161b70a070ce452bbdf7618f84e7f9) |
| Registry with the 2.4.2 rules for new vaults | registry owner | 22:18:10 | [0xd974ab8d…](https://testnet.opbnbscan.com/tx/0xd974ab8d2b96880543c54a475914cfd35551aa7b5f9f4a07147449a9f09b3f64) |
| Public factory on it | registry owner | 22:18:11 | [0x8313b822…](https://testnet.opbnbscan.com/tx/0x8313b82247d33b6964c36c6b42d59df9b3216535766b9c63668384f80200d4cf) |

Logs of the upgrades by the SDK (`EPKUpgrader`, `watchVault`, `sdk/examples/v2-upgrade.ts`):
[BSC Testnet](../deployments/bsc-testnet/release/2026-12-24-sdk-upgrade-2.4.2.log),
[opBNB Testnet](../deployments/opbnb-testnet/release/2026-12-24-sdk-upgrade-2.4.2.log).
An outside integrator's first steps on 2.4.2 (`sdk/examples/v2-quickstart.ts`):
[log](../deployments/bsc-testnet/release/2026-12-24-sdk-quickstart-2.4.2.log).

## Checked right after the release

Read-only checks on both networks ([BSC Testnet](../deployments/bsc-testnet/release/2026-12-24-release-2.4.2-checks.log),
[opBNB Testnet](../deployments/opbnb-testnet/release/2026-12-24-release-2.4.2-checks.log)):

- in the registries of the 2.4.0 and 2.4.1 vaults, 2.4.2 is approved and `isUrgent(2.4.2)` is true;
- in the registry for new vaults, `fastTrack` simulated from the **registry owner** and from a **stranger** reverts with
  `NotCouncil()`: only the second key can flag a release as urgent;
- there the owner cannot hand the ownership to the council: `CouncilIsOwner`;
- the registry without a council has 2.4.2 the normal way, after its public window;
- the upgraded vault runs 2.4.2 at the same address with the same test tokens.

The main demo and the guard demo ran again on new 2.4.2 vaults created through the public factories:
[`TESTNET_V2.md`](TESTNET_V2.md), [`TESTNET_GUARDS.md`](TESTNET_GUARDS.md), [`TESTNET_OPBNB.md`](TESTNET_OPBNB.md),
[`TESTNET_OPBNB_GUARDS.md`](TESTNET_OPBNB_GUARDS.md); live checks in the browser: `docs/proof/`. Earlier releases and
runs are in [`history/README.md`](../history/README.md).

## Check it yourself (no keys needed)

```bash
bash scripts/v2/check_release.sh bsc      # or: opbnb — registries, council, refusals, the upgraded vault, as above
forge build
python scripts/v2/release_manifest.py          # this repository's build is the recorded 2.4.2 code
python scripts/v2/check_release_build.py bsc   # or: opbnb — release, emergency module, registry and factory
                                               # on the chain equal that build byte for byte, and the addresses
                                               # their constructors wrote into them are the recorded ones
```

Reports of the last check: [BSC Testnet](../deployments/bsc-testnet/verification/2026-12-24-release-build-report.txt),
[opBNB Testnet](../deployments/opbnb-testnet/verification/2026-12-24-release-build-report.txt).
