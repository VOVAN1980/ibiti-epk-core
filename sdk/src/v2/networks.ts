import type { Address } from "viem";

/**
 * Public EPK deployments and well-known contracts per network.
 *
 * BSC Testnet and opBNB Testnet: an EPK factory anyone can use to create their own vault (you become its admin) — new vaults start
 * on EPKVault 2.4.2 and opt into later releases of the same registry — on the test-network rules (5-minute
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
      factory: "0x6058f288453136946f6e5E5071dB975804e69B1a" as Address,
      registry: "0x8983E0644f95364b133AD56ba45e006BE54041BD" as Address,
      /** EPKVault 2.4.2, the implementation new vaults run (the registry's genesis release) */
      implementation: "0x17aF4EDDd01E34F8B5719b34E80cBE195e95a13a" as Address,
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
    /** the live guard demo on EPKVault 2.4.2 (docs/TESTNET_GUARDS.md) — read-only reference */
    demo: {
      guardVault: "0xE6466cCa2035F570F82ad8f270950ac83b0c0c3F" as Address,
      dexGuard: "0x75d88947272Cb7801FFcD5BC8ff1b58E322A93b0" as Address,
      threatFeed: "0x40F35DF9B6Ff7BcE360DD51B73B529340dE47a90" as Address,
      compositeGuard: "0x58845d95C1B9226fcE2676d8d07F911266D89E1e" as Address,
    },
  },
  opbnbTestnet: {
    chainId: 5611,
    epk: {
      factory: "0xE2B458e55C9A580466bb3A283bc9b7942F9b3eCF" as Address,
      registry: "0x2Bab9ed8E900CCF320D64F0123d2C8aE7c90Cbbd" as Address,
      /** EPKVault 2.4.2, the implementation new vaults run (the registry's genesis release) */
      implementation: "0x76F4A114c50092e1022473eF6c6da15c8c6723B1" as Address,
      /** the registry's security council (a test key on test networks) */
      council: "0x714889FEae680E012302679130AE880B010b9560" as Address,
    },
    dex: {
      pancakeV2Router: "0x62FF25CFD64E55673168c3656f4902bD7Aa5F0f4" as Address,
      wbnb: "0x4200000000000000000000000000000000000006" as Address,
    },
  },
} as const;
