// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";

import {EPKVault, IEPKVaultEmergency} from "../../contracts/v2/EPKVault.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {TestToken} from "./V2Mocks.sol";

/// Registries deployed with releases 2.4.0 and 2.4.1.
interface IRegistryBefore {
    function fastTrack(address implementation) external;
}

/// A vault created with the REAL 2.4.0 code (the creation code deployed on BSC Testnet and opBNB Testnet,
/// test/v2/fixtures/) and the real 2.4.0 registry, fully configured and used, upgrades to the current
/// release: every storage slot stays as it was, and the vault keeps working by the same rules.
contract EPKVaultUpgrade240Test is Test {
    bytes32 constant IMPL_SLOT = 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;
    uint256 constant DELAY = 1 days;

    EPKVault old240; // the 2.4.0 implementation, not today's source
    EPKVault current;
    EPKRegistry registry; // the 2.4.0 registry: its fastTrack takes only the patch
    EPKVault vault;
    TestToken token;

    address ibiti = makeAddr("ibiti");
    address council = makeAddr("council");
    address admin = makeAddr("admin");
    address guardian = makeAddr("guardian");
    address guardian2 = makeAddr("guardian2");
    address recoveryKey = makeAddr("recovery");
    address manager = makeAddr("sessionManager");
    address coSigner = makeAddr("coSigner");
    address agent = makeAddr("agent");
    address sessionAgent = makeAddr("sessionAgent");
    address friend = makeAddr("friend");
    address cold = makeAddr("coldWallet");
    address evacuator = makeAddr("evacuator");
    uint256 signerPk = 0x51;
    uint256 sessionPk = 0x52;
    uint256 pid;
    uint256 sid;

    function setUp() public {
        old240 = EPKVault(payable(_deploy("EPKVault", "")));
        assertEq(old240.vaultVersion(), 20_400);
        registry = EPKRegistry(_deploy("EPKRegistry", abi.encode(ibiti, address(old240), council)));
        current = new EPKVault();
        token = new TestToken("TKN");
        vault = _newVault(bytes32("real-240"));

        vm.startPrank(admin);
        vault.setAsset(address(token), 100e18, 1 days, 50e18);
        vault.setAsset(vault.NATIVE(), 1 ether, 1 days, type(uint128).max);
        vault.addDestination(friend);
        vault.setCoSigner(coSigner);
        vault.setSessionManager(manager);
        IEPKVaultEmergency(address(vault)).setColdWallet(cold);
        IEPKVaultEmergency(address(vault)).setEvacuator(evacuator);
        pid = vault.createPolicy(vm.addr(signerPk), 0, 0, address(0));
        vault.setAgent(pid, agent, true, 0);
        vault.setCall(pid, address(token), IERC20.transfer.selector, true);
        vault.setEnvelope(1, true, 30 days, 0);
        vault.setEnvelopeCall(1, address(token), IERC20.transfer.selector, true);
        vault.setEnvelopeBudgetCap(1, address(token), 20e18);
        vault.finalizeSetup();
        vm.stopPrank();
        token.mint(address(vault), 1_000e18);
        vm.deal(address(vault), 5 ether);

        // used, not fresh: spent limits, a nonce, an open session with a part of its budget gone
        vm.prank(manager);
        sid = vault.openSession(1, vm.addr(sessionPk), sessionAgent, uint40(_now() + 30 days));
        _pay(pid, signerPk, agent, 10e18, "");
        _pay(sid, sessionPk, sessionAgent, 5e18, "");
    }

    // ------------------------------------------------------------------ helpers

    function _deploy(string memory name, bytes memory args) internal returns (address a) {
        bytes memory code = bytes.concat(
            vm.parseBytes(vm.readFile(string.concat("test/v2/fixtures/", name, "-2.4.0.creation.hex"))), args
        );
        assembly ("memory-safe") {
            a := create(0, add(code, 0x20), mload(code))
        }
        require(a != address(0), "fixture did not deploy");
    }

    function _newVault(bytes32 salt) internal returns (EPKVault) {
        EPKVaultFactory factory = new EPKVaultFactory(address(old240), address(registry));
        address[] memory g = new address[](2);
        g[0] = guardian;
        g[1] = guardian2;
        vm.prank(admin);
        return EPKVault(payable(factory.createVault(g, DELAY, recoveryKey, salt)));
    }

    function _now() internal view returns (uint256) {
        return vm.getBlockTimestamp();
    }

    function _impl(EPKVault v) internal view returns (address) {
        return address(uint160(uint256(vm.load(address(v), IMPL_SLOT))));
    }

    function _pay(uint256 id, uint256 pk, address who, uint256 amount, bytes memory expectedError) internal {
        EPKVault.Call[] memory calls = new EPKVault.Call[](1);
        calls[0] = EPKVault.Call(address(token), 0, abi.encodeCall(IERC20.transfer, (friend, amount)));
        uint256 deadline = _now() + 1 hours;
        bytes32 d = vault.getExecuteDigest(id, who, calls, vault.nonces(id), deadline);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, d);
        if (expectedError.length != 0) vm.expectRevert(expectedError);
        vm.prank(who);
        vault.execute(id, calls, deadline, abi.encodePacked(r, s, v), "");
    }

    function _upgrade(EPKVault v) internal {
        vm.prank(ibiti);
        registry.proposeRelease(address(current));
        vm.prank(admin);
        v.scheduleUpgrade(address(current), bytes32("up"));
        vm.warp(_now() + registry.APPROVAL_DELAY());
        bytes memory op = v.upgradeOperationData(address(current));
        vm.prank(admin);
        v.executeScheduled(op, bytes32("up"));
    }

    /// Everything a customer can read about the vault, in one hash.
    function _settings() internal view returns (bytes32) {
        bytes memory roles = abi.encode(
            vault.admin(), vault.recovery(), vault.isGuardian(guardian), vault.isGuardian(guardian2),
            vault.guardianCount(), vault.coSigner(), vault.registry(), vault.sessionManager()
        );
        bytes memory state = abi.encode(
            vault.coldWallet(), vault.evacuator(), vault.delay(), vault.paused(), vault.setupDone(), vault.epoch(),
            vault.isDestination(friend), vault.nextPolicyId(), vault.nextSessionId()
        );
        return keccak256(abi.encode(roles, state, _rules()));
    }

    function _rules() internal view returns (bytes memory out) {
        bytes4[5] memory getters = [
            EPKVault(payable(address(0))).assets.selector,
            EPKVault(payable(address(0))).policies.selector,
            EPKVault(payable(address(0))).policies.selector,
            EPKVault(payable(address(0))).nonces.selector,
            EPKVault(payable(address(0))).nonces.selector
        ];
        uint256[5] memory keys = [uint256(uint160(address(token))), pid, sid, pid, sid];
        for (uint256 i = 0; i < getters.length; i++) {
            (bool ok, bytes memory ret) = address(vault).staticcall(abi.encodeWithSelector(getters[i], keys[i]));
            require(ok, "getter");
            out = bytes.concat(out, ret);
        }
        (bool ok2, bytes memory env) = address(vault).staticcall(abi.encodeCall(EPKVault(payable(address(0))).envelopes, (1)));
        (bool ok3, bytes memory cap) =
            address(vault).staticcall(abi.encodeCall(EPKVault(payable(address(0))).envelopeBudgetCap, (1, address(token))));
        (bool ok4, bytes memory spent) =
            address(vault).staticcall(abi.encodeCall(EPKVault(payable(address(0))).policyBudgets, (sid, address(token))));
        require(ok2 && ok3 && ok4, "getter");
        out = bytes.concat(out, env, cap, spent);
    }

    // ------------------------------------------------------------------ tests

    function test_real240VaultKeepsEverything() public {
        bytes32 settings = _settings();
        // the 26 slots of a 2.4.0 vault (docs/storage-layout/), read raw
        bytes32[26] memory slots;
        for (uint256 i = 0; i < slots.length; i++) {
            slots[i] = vm.load(address(vault), bytes32(i));
        }

        _upgrade(vault);

        assertEq(_impl(vault), address(current));
        assertEq(vault.vaultVersion(), 20_402);
        assertEq(token.balanceOf(address(vault)), 985e18);
        assertEq(address(vault).balance, 5 ether);
        assertEq(_settings(), settings, "a setting changed");
        for (uint256 i = 0; i < slots.length; i++) {
            assertEq(vm.load(address(vault), bytes32(i)), slots[i], "a storage slot changed");
        }
    }

    function test_real240VaultWorksByTheSameRulesAfterwards() public {
        _upgrade(vault);
        _pay(pid, signerPk, agent, 10e18, "");
        _pay(sid, sessionPk, sessionAgent, 20e18, ""); // the session's own budget, refilled in 7 days
        _pay(
            sid, sessionPk, sessionAgent, 1e18,
            abi.encodeWithSelector(EPKVault.BudgetExceeded.selector, address(token), 1e18, 0)
        );
        _pay(pid, signerPk, agent, 60e18, abi.encodeWithSelector(EPKVault.CoSignatureRequired.selector, address(token), 60e18));
        assertEq(token.balanceOf(friend), 45e18);

        // the 2.4.1 rule now applies to this vault too
        bytes memory change = abi.encodeCall(EPKVault.setAdmin, (cold));
        vm.prank(admin);
        vault.schedule(change, bytes32("bad"));
        vm.warp(_now() + DELAY);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, cold));
        vault.executeScheduled(change, bytes32("bad"));

        // and the evacuation still reaches the owner's cold wallet
        vm.prank(evacuator);
        IEPKVaultEmergency(address(vault)).evacuate(new address[](0));
        assertEq(token.balanceOf(cold), 955e18);
        assertEq(cold.balance, 5 ether);
    }

    /// The bug itself, on the real 2.4.0 code: a cold wallet that later became the admin could evacuate the
    /// vault to itself. The same vault after the upgrade refuses, with the overlap still in place.
    function test_overlapFrom240IsHarmlessAfterTheUpgrade() public {
        EPKVault v = _newVault(bytes32("overlap"));
        vm.startPrank(admin);
        v.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        v.setRecovery(cold); // 2.4.0 accepted this
        v.finalizeSetup();
        vm.stopPrank();
        assertEq(v.recovery(), v.coldWallet());
        token.mint(address(v), 100e18);

        uint256 before = vm.snapshotState();
        vm.prank(cold);
        IEPKVaultEmergency(address(v)).evacuate(new address[](0));
        assertEq(token.balanceOf(cold), 100e18, "2.4.0: one key triggered and received");
        vm.revertToState(before);

        _upgrade(v);
        assertEq(v.recovery(), v.coldWallet(), "roles are left as they are");
        vm.prank(cold);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, cold));
        IEPKVaultEmergency(address(v)).evacuate(new address[](0));
        vm.prank(admin); // another key still can
        IEPKVaultEmergency(address(v)).evacuate(new address[](0));
        assertEq(token.balanceOf(cold), 100e18);
    }

    /// A guardian change scheduled under 2.4.0 survives the upgrade, as before; from then on one per guardian.
    function test_pendingGuardianChangeFrom240() public {
        bytes memory change = abi.encodeCall(EPKVault.replaceGuardian, (guardian, makeAddr("guardian3")));
        vm.startPrank(admin);
        vault.schedule(change, bytes32("a"));
        vault.schedule(change, bytes32("b")); // 2.4.0 accepted any number
        vm.stopPrank();
        _upgrade(vault);
        vm.startPrank(admin);
        vault.schedule(change, bytes32("c"));
        vm.expectRevert(EPKVault.OperationExists.selector);
        vault.schedule(change, bytes32("d"));
        vault.executeScheduled(change, bytes32("a"));
        vm.stopPrank();
        assertTrue(vault.isGuardian(makeAddr("guardian3")));
    }

    /// 2.4.1 is a patch of 2.4.0, so the council of a registry already in use can fast-track it: the vault
    /// then waits only its own timelock.
    function test_real240VaultTakes241ThroughTheFastTrack() public {
        vm.prank(ibiti);
        registry.proposeRelease(address(current));
        vm.prank(council);
        IRegistryBefore(address(registry)).fastTrack(address(current));
        vm.prank(admin);
        vault.scheduleUpgrade(address(current), bytes32("fast"));
        bytes memory op = vault.upgradeOperationData(address(current));
        vm.warp(_now() + DELAY - 1);
        vm.prank(admin);
        vm.expectRevert(EPKVault.OperationNotReady.selector);
        vault.executeScheduled(op, bytes32("fast"));
        vm.warp(_now() + 1);
        vm.prank(admin);
        vault.executeScheduled(op, bytes32("fast"));
        assertEq(vault.vaultVersion(), 20_402);
    }
}
