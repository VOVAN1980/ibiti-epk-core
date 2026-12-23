# EPKVault 2.4.1 on BSC Testnet and opBNB Testnet — the first urgent security fix

Release 2.4.1 is a security release. It closes two flaws reported privately by **Delynith Security** and two we found
ourselves, and nothing else changes for a vault's owner. What was wrong and how it is fixed:
[`SECURITY_REVIEW_v2.md` §1f](SECURITY_REVIEW_v2.md).

No vault held real funds: EPK runs on test networks only and is **not independently audited**.

Because it is a real fix, it went out on 2026-12-23 the way an urgent fix would go out on a mainnet
([`FAST_TRACK_v2.md`](FAST_TRACK_v2.md)), only with the minute-scale clocks of public test networks:

1. The registry owner deploys the release and proposes it. Alone it cannot make it usable before the public window ends.
2. The **security council**, a second key, flags the patch as urgent. Alone it cannot list any code.
3. Each vault's owner decides, and the vault then waits its own timelock: at least **1 hour** on a mainnet instead of
   the 2-day upgrade wait, **5 minutes** on test networks. Its guardians can veto.

From 2.4.1 the registry's rules are stricter (a patch only on a usable release, the council never the owner). A vault
keeps the registry it was created with, so new vaults get a new registry and factory.

## Contracts

The code is the same on both networks. Each implementation deploys its own emergency module, so the addresses and code
hashes differ (the module's address is an immutable in the vault code).

**BSC Testnet** (chainId 97, explorer [testnet.bscscan.com](https://testnet.bscscan.com))

| Contract | Address |
|---|---|
| EPKVault 2.4.1 implementation (24,421 bytes) | [0x6Fd530e72590f8860D5c66F95597E3685Ef65E65](https://testnet.bscscan.com/address/0x6Fd530e72590f8860D5c66F95597E3685Ef65E65) |
| EPKVaultEmergency — its emergency module (3,758 bytes) | [0x44B6465Db80725c5f93Bc65D9089Ec9Da3B42dc2](https://testnet.bscscan.com/address/0x44B6465Db80725c5f93Bc65D9089Ec9Da3B42dc2) |
| EPKRegistry for new vaults — the 2.4.1 rules, security council, genesis release 2.4.1 | [0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138](https://testnet.bscscan.com/address/0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138) |
| EPKVaultFactory — the SDK's public factory (`networks.bscTestnet.epk.factory`) | [0x251B9939A2F9A5dA21F212De54d7CF127196bFe0](https://testnet.bscscan.com/address/0x251B9939A2F9A5dA21F212De54d7CF127196bFe0) |
| The registry in which the council fast-tracked 2.4.1; its vaults opt in the urgent way | [0x56B66a65300b2344c22191FD27a3C3Dccc958dfC](https://testnet.bscscan.com/address/0x56B66a65300b2344c22191FD27a3C3Dccc958dfC) |
| The registry of the oldest vaults (no council): 2.4.1 is listed there too, the normal way | [0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db](https://testnet.bscscan.com/address/0xe6475FF06BDb17b828B8411Ca12F5a657daCD9db) |
| Upgrade demo vault: created on the release before, now 2.4.1, same address, same 10 eUSD | [0x72bEe38F82BaC85AAA98006Dd22c6FcC43309F9A](https://testnet.bscscan.com/address/0x72bEe38F82BaC85AAA98006Dd22c6FcC43309F9A) |

Code hash on BSC Testnet: `0xef50c91a2454b7f64bb6901eecdffee51e8b82bcb1ce3bdf76d9c2bf52c31a19`.

**opBNB Testnet** (chainId 5611, explorer [testnet.opbnbscan.com](https://testnet.opbnbscan.com))

| Contract | Address |
|---|---|
| EPKVault 2.4.1 implementation (24,421 bytes) | [0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566](https://testnet.opbnbscan.com/address/0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566) |
| EPKVaultEmergency — its emergency module (3,758 bytes) | [0xeD3e6286eD0cCc0d9852f91fFDffB506b5F40B0e](https://testnet.opbnbscan.com/address/0xeD3e6286eD0cCc0d9852f91fFDffB506b5F40B0e) |
| EPKRegistry for new vaults — the 2.4.1 rules, security council, genesis release 2.4.1 | [0x3Bb2d763d6171b355F8110b7ad695773d9d1de92](https://testnet.opbnbscan.com/address/0x3Bb2d763d6171b355F8110b7ad695773d9d1de92) |
| EPKVaultFactory — the SDK's public factory (`networks.opbnbTestnet.epk.factory`) | [0x54F86671760437E672CA555c6F429D75aBba5611](https://testnet.opbnbscan.com/address/0x54F86671760437E672CA555c6F429D75aBba5611) |
| The registry in which the council fast-tracked 2.4.1; its vaults opt in the urgent way | [0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5](https://testnet.opbnbscan.com/address/0x4e7A2d483FBd1f831344ef8472DE0eD680E004E5) |
| The registry of the oldest vaults (no council): 2.4.1 is listed there too, the normal way | [0x81Ac99466291D2324bf459c7345F5506D9b90158](https://testnet.opbnbscan.com/address/0x81Ac99466291D2324bf459c7345F5506D9b90158) |
| Upgrade demo vault: created on the release before, now 2.4.1, same address, same 10 eUSD | [0x8fbaC67d987A8524Bc2e18f26730543D6C58aA20](https://testnet.opbnbscan.com/address/0x8fbaC67d987A8524Bc2e18f26730543D6C58aA20) |

Code hash on opBNB Testnet: `0x9356a66ecb3c4762894cc3d7521b9a70b2aa95dd6d2e5b8f8ad5698d6bf07cec`.

The security council on both networks is the test key `0x714889FEae680E012302679130AE880B010b9560`, separate from the registry
owner. Who holds the two multisigs on a mainnet is not decided yet ([`MAINNET_DEPLOYMENT.md`](MAINNET_DEPLOYMENT.md)).

## What happened (2026-12-23, times UTC)

**BSC Testnet**

| Step | Who | Time | Transaction |
|---|---|---|---|
| A small vault on the release before, through the public factory; setup finished, 10 eUSD in it | vault owner | 02:47:28 – 02:47:32 | [0x551917c8…](https://testnet.bscscan.com/tx/0x551917c8c7927b1d664256b26e49f0fc0f18d60399233af3ac9bd64bebb0a042), [0xd3538cf7…](https://testnet.bscscan.com/tx/0xd3538cf769aeb47e33f0239e4c2710672c5df3cffafeb105a7ac597cf7a765b2) |
| EPKVault 2.4.1 deployed (its constructor creates the emergency module) | registry owner | 02:48:14 | [0xead3539a…](https://testnet.bscscan.com/tx/0xead3539a4b2b20d3a1f5df0a612123650a4aaa49b902bdc8c3f1cf81f22ab625) |
| Proposed in the registry with a council: a 5-minute public window starts | registry owner | 02:48:16 | [0xa854fe89…](https://testnet.bscscan.com/tx/0xa854fe89f9f0f83b54f247fb81859b100a70dd29c3d3d60baddcbe7a76d60610) |
| Proposed in the older registry without a council | registry owner | 02:48:19 | [0x56ee7114…](https://testnet.bscscan.com/tx/0x56ee7114ab93ba3010524d9b627ab0e477295ce32710c3ee0d20267d1278bb64) |
| **Flagged as an urgent fix: usable at once** | **security council** | 02:48:48 | [0x8db5f6e5…](https://testnet.bscscan.com/tx/0x8db5f6e5db0306db7918ed589f2d800bba5c77f5b68f6eddeac3ae9184f2b5c2) |
| The vault's owner schedules the upgrade with the SDK | vault owner | 02:49:12 | [0x4e6c434f…](https://testnet.bscscan.com/tx/0x4e6c434fedd564b372c139d02af19ab48eafd7b12a8018d93b9e4e0c1d01a0e2) |
| Upgrade executed after the vault's own timelock: same address, same 10 eUSD | vault owner | 02:54:30 | [0x4f6e7e00…](https://testnet.bscscan.com/tx/0x4f6e7e009c836fb0659df65f4282470d4b887882888bd205e4789e7cc8940c32) |
| Registry with the 2.4.1 rules for new vaults | registry owner | 02:55:26 | [0xd0cc6deb…](https://testnet.bscscan.com/tx/0xd0cc6deba204a95fdd61be9a497daecaefa01f84c3a847891de16439d89339f7) |
| Public factory on it | registry owner | 02:55:28 | [0x6a634a17…](https://testnet.bscscan.com/tx/0x6a634a17454a9838535fe66873ff26f4015e2bfad0d529935c591252c313a766) |

**opBNB Testnet**

| Step | Who | Time | Transaction |
|---|---|---|---|
| A small vault on the release before, through the public factory; setup finished, 10 eUSD in it | vault owner | 02:34:59 – 02:35:03 | [0xf38016ba…](https://testnet.opbnbscan.com/tx/0xf38016ba5aa37201759d9797d3636f127dc64c6931f2949c72fde74d9c7b4553), [0x9640b34f…](https://testnet.opbnbscan.com/tx/0x9640b34fd6b09a7c84fe2bf48a9fc0d87eabb7417088ad9d9795afe31536bc63) |
| EPKVault 2.4.1 deployed (its constructor creates the emergency module) | registry owner | 02:47:56 | [0xe8751d66…](https://testnet.opbnbscan.com/tx/0xe8751d66eb2dd3fca2ccc6b4681fc426299bd01491bdafc13558961ed6ce202a) |
| Proposed in the registry with a council: a 5-minute public window starts | registry owner | 02:47:58 | [0xe0c365aa…](https://testnet.opbnbscan.com/tx/0xe0c365aa2e30b845c3ad173ec90e9a2b60ff1b8c765385a32a865f09a96ab420) |
| Proposed in the older registry without a council | registry owner | 02:47:59 | [0xbf01a1c3…](https://testnet.opbnbscan.com/tx/0xbf01a1c3005359be388cac4e1f9c04dfc7753180edcd923a5e40c63255bae871) |
| **Flagged as an urgent fix: usable at once** | **security council** | 02:48:45 | [0xb4bcb8a4…](https://testnet.opbnbscan.com/tx/0xb4bcb8a4ac59657d8bccc4de2f9efac20aadeec975aba1f27778efdd50abf272) |
| The vault's owner schedules the upgrade with the SDK | vault owner | 02:49:12 | [0x9a8f062b…](https://testnet.opbnbscan.com/tx/0x9a8f062b6fb74790cef86be64c4acbd46c74c2c23b2f4998444fd3b2a0150529) |
| Upgrade executed after the vault's own timelock: same address, same 10 eUSD | vault owner | 02:54:42 | [0xf36e1159…](https://testnet.opbnbscan.com/tx/0xf36e1159a6ff72dafe589341fbf1c67140e5784f6d6b4c61c36dc173a596ef8b) |
| Registry with the 2.4.1 rules for new vaults | registry owner | 02:55:20 | [0x87a0fac6…](https://testnet.opbnbscan.com/tx/0x87a0fac60f199e9bcb9de10c2f71498090f475e2402a15d59aff7979361d2918) |
| Public factory on it | registry owner | 02:55:22 | [0x157883ef…](https://testnet.opbnbscan.com/tx/0x157883ef1f99123133e6674a3256af6643c187158b44d69e290b6a8ac1913194) |

Logs of the upgrades by the SDK (`EPKUpgrader`, `watchVault`, `sdk/examples/v2-upgrade.ts`):
[BSC Testnet](../deployments/bsc-testnet/release/2026-12-23-sdk-upgrade-2.4.1.log),
[opBNB Testnet](../deployments/opbnb-testnet/release/2026-12-23-sdk-upgrade-2.4.1.log).
An outside integrator's first steps on 2.4.1 (`sdk/examples/v2-quickstart.ts`):
[log](../deployments/bsc-testnet/release/2026-12-23-sdk-quickstart-2.4.1.log).

## Checked right after the release

Read-only checks on both networks ([BSC Testnet](../deployments/bsc-testnet/release/2026-12-23-release-2.4.1-checks.log),
[opBNB Testnet](../deployments/opbnb-testnet/release/2026-12-23-release-2.4.1-checks.log)):

- in the registry of the upgraded vault, 2.4.1 is approved and `isUrgent(2.4.1)` is true;
- `fastTrack` simulated from the **registry owner** and from a **stranger** reverts with `NotCouncil()`: only the second
  key can flag a release as urgent;
- in the new registry the owner cannot hand the ownership to the council: `CouncilIsOwner`;
- the registry without a council has 2.4.1 the normal way, after its public window;
- the upgraded vault runs 2.4.1 at the same address with the same test tokens.

The main demo and the guard demo ran again on new 2.4.1 vaults created through the public factories:
[`TESTNET_V2.md`](TESTNET_V2.md), [`TESTNET_GUARDS.md`](TESTNET_GUARDS.md), [`TESTNET_OPBNB.md`](TESTNET_OPBNB.md),
[`TESTNET_OPBNB_GUARDS.md`](TESTNET_OPBNB_GUARDS.md); live checks in the browser: `docs/proof/`. Earlier releases and
runs are in [`history/README.md`](../history/README.md).

## Check it yourself (no keys needed)

```bash
bash scripts/v2/check_release.sh bsc      # or: opbnb — registries, council, refusals, the upgraded vault, as above
forge build
python scripts/v2/release_manifest.py          # this repository's build is the recorded 2.4.1 code
python scripts/v2/check_release_build.py bsc   # or: opbnb — release, emergency module, registry and factory
                                               # on the chain equal that build byte for byte, and the addresses
                                               # their constructors wrote into them are the recorded ones
```

Reports of the last check: [BSC Testnet](../deployments/bsc-testnet/verification/2026-12-23-release-build-report.txt),
[opBNB Testnet](../deployments/opbnb-testnet/verification/2026-12-23-release-build-report.txt).
