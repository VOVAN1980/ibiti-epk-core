import type { Address } from "viem";

/**
 * Public EPK deployments and well-known contracts per network.
 *
 * BSC Testnet and opBNB Testnet: an EPK factory anyone can use to create their own vault (you become its admin) — new vaults start
 * on EPKVault 2.4.1 and opt into later releases of the same registry — on the test-network rules (5-minute
 * release window and upgrade wait — the same code runs with production delays on mainnets). The registry has a
 * security council (`council`, a test key here) that may fast-track an urgent patch release; each vault still
 * opts in itself (docs/FAST_TRACK_v2.md). Also the PancakeSwap V2 testnet router and WBNB of both, and on BSC Testnet
 * Chainlink testnet feeds for DexGuard configs.
 * Testnet only — EPK is not audited and not deployed on any mainnet.
 */
export const networks = {
  bscTestnet: {
    chainId: 97,
    epk: {
      factory: "0x251B9939A2F9A5dA21F212De54d7CF127196bFe0" as Address,
      registry: "0x58F6DBC46F0910c756AE1876f5CeC66a06Aa1138" as Address,
      /** EPKVault 2.4.1, the implementation new vaults run (the registry's genesis release) */
      implementation: "0x6Fd530e72590f8860D5c66F95597E3685Ef65E65" as Address,
      /** the registry's security council (a test key on test networks) */
      council: "0x714889FEae680E012302679130AE880B010b9560" as Address,
    },
    dex: {
      pancakeV2Router: "0xD99D1c33F9fC3444f8101754aBC46c52416550D1" as Address,
      wbnb: "0xae13d989daC2f0dEbFf460aC112a837C89BAa7cd" as Address,
    },
    tokens: {
      BUSD: "0x78867BbEeF44f2326bF8DDd1941a4439382EF2A7" as Address,
      CAKE: "0xFa60D973F7642B748046464e165A65B7323b0DEE" as Address,
    },
    chainlink: {
      "BNB/USD": "0x2514895c72f50D8bd4B4F9b1110F0D6bD2c97526" as Address,
      "BUSD/USD": "0x9331b55D9830EF609A2aBCfAc0FBCE050A52fdEa" as Address,
      "USDT/USD": "0xEca2605f0BCF2BA5966372C99837b1F182d3D620" as Address,
      "CAKE/USD": "0x81faeDDfeBc2F8Ac524327d70Cf913001732224C" as Address,
    },
    /** the live guard demo on EPKVault 2.4.1 (docs/TESTNET_GUARDS.md) — read-only reference */
    demo: {
      guardVault: "0x1BBf00c9d7BaC15D9f33eD062037Eb8fb111eBf9" as Address,
      dexGuard: "0x9B67712dfe24C3325c2D9459eC27f6EF347F5Bc7" as Address,
      threatFeed: "0x6866E70C1178eFb239015C1813A3034358aB12B9" as Address,
      compositeGuard: "0xDC476856BFC361F4b9Ac29bB23e871f9EEB008fC" as Address,
    },
  },
  opbnbTestnet: {
    chainId: 5611,
    epk: {
      factory: "0x54F86671760437E672CA555c6F429D75aBba5611" as Address,
      registry: "0x3Bb2d763d6171b355F8110b7ad695773d9d1de92" as Address,
      /** EPKVault 2.4.1, the implementation new vaults run (the registry's genesis release) */
      implementation: "0x8b83BABACdC7E477F40Bd11c92CcBb8b692D4566" as Address,
      /** the registry's security council (a test key on test networks) */
      council: "0x714889FEae680E012302679130AE880B010b9560" as Address,
    },
    dex: {
      pancakeV2Router: "0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4" as Address,
      wbnb: "0x4200000000000000000000000000000000000006" as Address,
    },
  },
} as const;
