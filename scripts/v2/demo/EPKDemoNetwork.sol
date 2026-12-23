// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import {Vm, VmSafe} from "forge-std/Vm.sol";

/// @title Where the demo of each test network keeps its records
/// @notice EPK is not audited: the demo scripts run only on the public test networks listed here (and on a
///         local chain), never on a mainnet. Each network keeps its own records under deployments/<network>/.
library EPKDemoNetwork {
    Vm private constant VM = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    /// @notice Is this `forge script` without --broadcast? Then nothing is sent, and no record of it may be written: it
    ///         would name contracts that do not exist, and replace the record of those that do.
    function rehearsal() internal view returns (bool) {
        return VM.isContext(VmSafe.ForgeContext.ScriptDryRun);
    }

    /// @notice Write a record of what this run sends; a rehearsal writes nothing. Foundry runs a script to its end before it
    ///         sends, so if nothing could be sent the record is there all the same: take it away.
    function save(string memory json, string memory path) internal {
        if (rehearsal()) return;
        VM.createDir(dir(), true); // a new network has none yet
        VM.writeJson(json, path);
    }

    /// @notice deployments/<network> for this chain; reverts on any other chain.
    function dir() internal view returns (string memory) {
        uint256 id = block.chainid;
        if (id == 97) return "deployments/bsc-testnet";
        if (id == 5611) return "deployments/opbnb-testnet";
        if (id == 11155111) return "deployments/sepolia";
        if (id == 31337) return "deployments/local";
        revert("EPK: test networks only");
    }

    /// @notice deployments/<network>/<name>
    function file(string memory name) internal view returns (string memory) {
        return string.concat(dir(), "/", name);
    }
}
