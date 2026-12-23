// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";

import {EPKVault, IEPKVaultEmergency} from "../../contracts/v2/EPKVault.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {TestToken} from "./V2Mocks.sol";

/// Today's code under the next number, for as long as the source still carries 2.4.1 itself.
contract EPKVaultAfter241 is EPKVault {
    function vaultVersion() public pure override returns (uint64) {
        return 20_402;
    }

    function _migrate(uint64) internal override {}
}

interface IRegistry241 {
    function fastTrack(address implementation) external;
}

/// A vault that runs the real 2.4.1 code (test/v2/fixtures/), under the real 2.4.1 registry, moves to today's code:
/// nothing it stores changes, and what was wrong with it is gone.
contract EPKVaultUpgrade241Test is Test {
    uint256 constant DELAY = 1 days;
    uint256 constant PK = 0x51;

    EPKVault old241;
    EPKVault next;
    EPKRegistry registry;
    EPKVault vault;
    TestToken token;
    uint256 pid;

    address ibiti = makeAddr("ibiti");
    address council = makeAddr("council");
    address admin = makeAddr("admin");
    address guardian = makeAddr("guardian");
    address guardian2 = makeAddr("guardian2");
    address recoveryKey = makeAddr("recovery");
    address router = makeAddr("router");
    address friend = makeAddr("friend");
    address cold = makeAddr("coldWallet");
    address evacuator = makeAddr("evacuator");

    function setUp() public {
        old241 = EPKVault(payable(_deploy("EPKVault", "")));
        assertEq(old241.vaultVersion(), 20_401);
        registry = EPKRegistry(_deploy("EPKRegistry", abi.encode(ibiti, address(old241), council)));
        next = new EPKVault();
        if (next.vaultVersion() <= 20_401) next = new EPKVaultAfter241();
        token = new TestToken("TKN");
        EPKVaultFactory factory = new EPKVaultFactory(address(old241), address(registry));
        address[] memory g = new address[](2);
        (g[0], g[1]) = (guardian, guardian2);
        vm.startPrank(admin);
        vault = EPKVault(payable(factory.createVault(g, DELAY, recoveryKey, bytes32("real-241"))));
        vault.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        vault.setAsset(address(0), 1 ether, 1 days, type(uint128).max);
        vault.addDestination(friend);
        vault.addDestination(router); // 2.4.1 had no other way to use a router
        IEPKVaultEmergency(address(vault)).setColdWallet(cold);
        IEPKVaultEmergency(address(vault)).setEvacuator(evacuator);
        pid = vault.createPolicy(vm.addr(PK), 0, 0, address(0));
        vault.setAgent(pid, vm.addr(PK), true, 0);
        vault.setCall(pid, address(token), IERC20.transfer.selector, true);
        vault.finalizeSetup();
        vm.stopPrank();
        token.mint(address(vault), 1_000e18);
        vm.deal(address(vault), 5 ether);
        _pay(friend, 10e18, "");
    }

    function _deploy(string memory name, bytes memory args) internal returns (address a) {
        bytes memory code = bytes.concat(
            vm.parseBytes(vm.readFile(string.concat("test/v2/fixtures/", name, "-2.4.1.creation.hex"))), args
        );
        assembly ("memory-safe") {
            a := create(0, add(code, 0x20), mload(code))
        }
        require(a != address(0), "fixture did not deploy");
    }

    function _pay(address to, uint256 amount, bytes memory expectedError) internal {
        EPKVault.Call[] memory calls = new EPKVault.Call[](1);
        calls[0] = EPKVault.Call(address(token), 0, abi.encodeCall(IERC20.transfer, (to, amount)));
        uint256 deadline = vm.getBlockTimestamp() + 1 hours;
        bytes32 d = vault.getExecuteDigest(pid, vm.addr(PK), calls, vault.nonces(pid), deadline);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(PK, d);
        if (expectedError.length != 0) vm.expectRevert(expectedError);
        vm.prank(vm.addr(PK));
        vault.execute(pid, calls, deadline, abi.encodePacked(r, s, v), "");
    }

    /// The urgent way, through the 2.4.1 registry and with its own call.
    function _upgrade() internal {
        vm.prank(ibiti);
        registry.proposeRelease(address(next));
        vm.prank(council);
        IRegistry241(address(registry)).fastTrack(address(next));
        vm.prank(admin);
        vault.scheduleUpgrade(address(next), 0);
        vm.warp(vm.getBlockTimestamp() + DELAY);
        bytes memory op = vault.upgradeOperationData(address(next));
        vm.prank(admin);
        vault.executeScheduled(op, 0);
        assertEq(vault.vaultVersion(), next.vaultVersion());
    }

    function _settings() internal view returns (bytes32) {
        bytes memory a = abi.encode(
            vault.admin(), vault.recovery(), vault.isGuardian(guardian), vault.isGuardian(guardian2), vault.guardianCount(),
            vault.registry(), vault.coldWallet(), vault.evacuator(), vault.delay(), vault.epoch(), vault.nonces(pid)
        );
        (,,, uint128 max, uint128 left,) = vault.assets(address(token));
        (address signer, bool active,, uint64 epoch,,,,) = vault.policies(pid);
        return keccak256(abi.encode(a, max, left, signer, active, epoch, vault.isDestination(friend), vault.isDestination(router)));
    }

    function test_real241VaultKeepsEverything() public {
        // a change that survives upgrades is waiting: its bookkeeping (slot 26) must stay as well
        bytes memory swap = abi.encodeCall(EPKVault.replaceGuardian, (guardian, makeAddr("guardian3")));
        vm.prank(admin);
        vault.schedule(swap, bytes32("g"));
        bytes32 settings = _settings();
        bytes32[27] memory slots; // docs/storage-layout/EPKVault-2.4.1.json
        for (uint256 i = 0; i < 27; i++) {
            slots[i] = vm.load(address(vault), bytes32(i));
        }
        _upgrade();
        assertEq(_settings(), settings, "a setting changed");
        for (uint256 i = 0; i < 27; i++) {
            assertEq(vm.load(address(vault), bytes32(i)), slots[i], "a storage slot changed");
        }
        assertEq(token.balanceOf(address(vault)), 990e18);
        assertEq(address(vault).balance, 5 ether);
        assertFalse(IEPKVaultEmergency(address(vault)).isSpender(router));

        vm.startPrank(admin);
        vm.expectRevert(EPKVault.OperationExists.selector); // still one per guardian
        vault.schedule(swap, bytes32("h"));
        vault.executeScheduled(swap, bytes32("g"));
        vm.stopPrank();
        assertTrue(vault.isGuardian(makeAddr("guardian3")));
        _pay(friend, 5e18, "");
    }

    /// The freeze itself on the real 2.4.1 code, and the same vault after the upgrade.
    function test_stolenEvacuatorCouldFreezeA241Vault() public {
        bytes memory out = abi.encodeCall(IEPKVaultEmergency.setEvacuator, (address(0)));
        uint256 before = vm.snapshotState();
        for (uint256 i = 0; i < 5; i++) {
            vm.prank(admin);
            vault.schedule(out, bytes32(i));
            vm.warp(vm.getBlockTimestamp() + DELAY);
            vm.prank(evacuator);
            IEPKVaultEmergency(address(vault)).evacuate(new address[](0));
            vm.prank(admin);
            vm.expectRevert(EPKVault.StaleOperation.selector);
            vault.executeScheduled(out, bytes32(i));
        }
        vm.prank(guardian);
        (bool ok,) = address(vault).call(out);
        assertFalse(ok, "2.4.1: nobody could remove it at once");
        vm.revertToState(before);

        _upgrade();
        vm.prank(guardian);
        IEPKVaultEmergency(address(vault)).setEvacuator(address(0));
        assertEq(vault.evacuator(), address(0));
    }

    /// The owner moves the router from the payees to the spenders: nothing can be parked there any more.
    function test_routerMovesToTheSpenders() public {
        _pay(router, 1e18, ""); // what a stolen payments key could do on 2.4.1
        _upgrade();
        _pay(router, 1e18, ""); // the upgrade alone changes no list
        bytes memory allow = abi.encodeCall(IEPKVaultEmergency.setSpender, (router, true));
        vm.startPrank(admin);
        vault.schedule(allow, bytes32("s"));
        vm.warp(vm.getBlockTimestamp() + DELAY);
        vault.executeScheduled(allow, bytes32("s"));
        vault.removeDestination(router); // instant
        vm.stopPrank();
        _pay(router, 1e18, abi.encodeWithSelector(EPKVault.DestinationNotAllowed.selector, router));
        _pay(friend, 1e18, "");
    }
}
