// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {EPKVault, EPKVaultEmergency, IEPKVaultEmergency} from "../../contracts/v2/EPKVault.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {TestToken, FalseToken} from "./V2Mocks.sol";

/// A cold wallet contract that tries to re-enter the vault while it receives native coin.
contract ReenteringColdWallet {
    EPKVault public vault;
    bytes4 public reentryError;

    function setVault(EPKVault v) external {
        vault = v;
    }

    receive() external payable {
        try IEPKVaultEmergency(address(vault)).evacuate(new address[](0)) {
            reentryError = bytes4(0xffffffff); // must never happen
        } catch (bytes memory err) {
            reentryError = bytes4(err);
        }
    }
}

/// A token that answers `transfer` with a number instead of `true`.
contract AmountToken {
    mapping(address => uint256) public balanceOf;

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function transfer(address to, uint256 amount) external returns (uint256) {
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return amount;
    }
}

/// A vault whose roles already overlap, as a vault configured before 2.4.1 could be (test only: writes the
/// roles straight into storage).
contract EPKVaultOverlap is EPKVault {
    function forceRoles(address admin_, address recovery_, address coldWallet_) external {
        admin = admin_;
        recovery = recovery_;
        coldWallet = coldWallet_;
        setupDone = true;
        assets[NATIVE].tracked = true;
        _trackedAssets.push(NATIVE);
    }
}

/// Emergency evacuation to the owner's cold wallet (vault 2.3.0) — docs/EVACUATION_v2.md, attacks E1–E12.
contract EPKVaultEvacuationTest is Test {
    EPKVaultFactory factory;
    EPKVault vault;
    TestToken token;
    TestToken untracked;
    FalseToken falseToken;

    address admin = makeAddr("admin");
    address guardian = makeAddr("guardian");
    address guardian2 = makeAddr("guardian2");
    address recoveryKey = makeAddr("recovery");
    address manager = makeAddr("sessionManager");
    address coSigner = makeAddr("coSigner");
    address agent = makeAddr("agent");
    address cold = makeAddr("coldWallet");
    address watchtower = makeAddr("watchtower");
    address attacker = makeAddr("attacker");

    uint256 constant DELAY = 1 days;

    function setUp() public {
        EPKVault impl = new EPKVault();
        EPKRegistry registry = new EPKRegistry(makeAddr("registryOwner"), address(impl), address(0));
        factory = new EPKVaultFactory(address(impl), address(registry));
        token = new TestToken("TKN");
        untracked = new TestToken("UNT");
        falseToken = new FalseToken();
        vault = _newVault(DELAY, bytes32("main"));
        vm.startPrank(admin);
        vault.setAsset(address(token), 100e18, 1 days, type(uint128).max); // daily limit far below the balance
        vault.setAsset(vault.NATIVE(), 1 ether, 1 days, type(uint128).max);
        vault.setSessionManager(manager);
        vault.setCoSigner(coSigner);
        uint256 pid = vault.createPolicy(makeAddr("signer"), 0, 1 ether, address(0));
        vault.setAgent(pid, agent, true, 0);
        IEPKVaultEmergency(address(vault)).setColdWallet(cold); // during setup: direct
        vault.finalizeSetup();
        vm.stopPrank();
        token.mint(address(vault), 1_000e18);
        untracked.mint(address(vault), 500e18);
        vm.deal(address(vault), 10 ether);
    }

    // ------------------------------------------------------------------ helpers

    function _newVault(uint256 delay, bytes32 salt) internal returns (EPKVault v) {
        address[] memory g = new address[](2);
        g[0] = guardian;
        g[1] = guardian2;
        vm.prank(admin);
        v = EPKVault(payable(factory.createVault(g, delay, recoveryKey, salt)));
    }

    function _now() internal view returns (uint256) {
        return vm.getBlockTimestamp();
    }

    function _all() internal pure returns (address[] memory) {
        return new address[](0);
    }

    function _timelocked(EPKVault v, bytes memory data, bytes32 salt, uint256 wait) internal {
        vm.prank(admin);
        v.schedule(data, salt);
        vm.warp(_now() + wait);
        vm.prank(admin);
        v.executeScheduled(data, salt);
    }

    // ------------------------------------------------------------------ what it does

    /// The admin evacuates: every tracked asset goes to the cold wallet — whole balances, far above the
    /// daily limits — and the vault is paused and revoked like after `panic`. Untracked tokens stay.
    function test_adminEvacuatesEverythingToTheColdWalletLikePanic() public {
        uint64 epochBefore = vault.epoch();
        vm.expectEmit(true, true, true, true, address(vault));
        emit EPKVault.Evacuated(address(token), 1_000e18, cold, admin);
        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(token.balanceOf(cold), 1_000e18);
        assertEq(cold.balance, 10 ether);
        assertEq(token.balanceOf(address(vault)), 0);
        assertEq(address(vault).balance, 0);
        assertEq(untracked.balanceOf(address(vault)), 500e18); // never touched
        assertTrue(vault.paused());
        assertEq(vault.epoch(), epochBefore + 1);
    }

    function test_recoveryKeyEvacuates() public {
        vm.prank(recoveryKey);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(token.balanceOf(cold), 1_000e18);
    }

    /// The optional evacuator (e.g. a Watchtower) is off by default; once set through the timelock it can
    /// evacuate — to the cold wallet only.
    function test_evacuatorOnlyOnceSetThroughTheTimelock() public {
        vm.prank(watchtower);
        vm.expectRevert(EPKVault.NotEvacuator.selector);
        IEPKVaultEmergency(address(vault)).evacuate(_all());

        _timelocked(vault, abi.encodeCall(IEPKVaultEmergency.setEvacuator, (watchtower)), bytes32("e"), DELAY);
        assertEq(vault.evacuator(), watchtower);
        vm.prank(watchtower);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(token.balanceOf(cold), 1_000e18);
    }

    /// Repeating it is harmless: nothing is left to move, the vault stays paused.
    function test_evacuateTwiceIsHarmless() public {
        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(token.balanceOf(cold), 1_000e18);
        assertTrue(vault.paused());
    }

    // ------------------------------------------------------------------ attacks

    /// E1 + guardian rule: guardians, agents, the session manager, the co-signer, the cold wallet itself and
    /// strangers can never evacuate.
    function test_E1_noOtherRoleCanEvacuate() public {
        address[7] memory nope = [guardian, guardian2, agent, manager, coSigner, cold, attacker];
        for (uint256 i = 0; i < nope.length; i++) {
            vm.prank(nope[i]);
            vm.expectRevert(EPKVault.NotEvacuator.selector);
            IEPKVaultEmergency(address(vault)).evacuate(_all());
        }
        assertEq(token.balanceOf(address(vault)), 1_000e18);
    }

    function testFuzz_E1_onlyTheThreeRolesCanEvacuate(address caller) public {
        vm.assume(caller != admin && caller != recoveryKey && caller != address(0));
        vm.prank(caller);
        vm.expectRevert(EPKVault.NotEvacuator.selector);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
    }

    /// E1: a policy or session batch can never be configured to call the vault itself.
    function test_E1_batchesCanNeverTargetTheVault() public {
        EPKVault fresh = _newVault(DELAY, bytes32("fresh"));
        vm.startPrank(admin);
        uint256 pid = fresh.createPolicy(makeAddr("s2"), 0, 0, address(0));
        vm.expectRevert(EPKVault.BadTarget.selector);
        fresh.setCall(pid, address(fresh), IEPKVaultEmergency.evacuate.selector, true);
        vm.expectRevert(EPKVault.BadTarget.selector);
        fresh.setCall(pid, address(fresh), IEPKVaultEmergency.setColdWallet.selector, true);
        vm.stopPrank();
    }

    /// E2: a stolen admin key schedules "cold wallet = mine". It waits 3 x delay (here 3 days), any guardian
    /// cancels it, and evacuation meanwhile still goes only to the owner's cold wallet.
    function test_E2_stolenAdminKeyCannotRedirectTheColdWallet() public {
        bytes memory change = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (attacker));
        vm.prank(admin);
        bytes32 id = vault.schedule(change, bytes32("x"));

        vm.warp(_now() + 3 days - 1);
        vm.prank(admin);
        vm.expectRevert(EPKVault.OperationNotReady.selector);
        vault.executeScheduled(change, bytes32("x"));

        vm.prank(guardian);
        vault.cancel(id);
        vm.warp(_now() + 1 days);
        vm.prank(admin);
        vm.expectRevert(EPKVault.UnknownOperation.selector);
        vault.executeScheduled(change, bytes32("x"));

        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(token.balanceOf(cold), 1_000e18);
        assertEq(token.balanceOf(attacker), 0);
    }

    /// E2 / decision 2: on production networks a cold-wallet change waits at least 2 days, even with the
    /// shortest (1-hour) vault delay.
    function test_E2_coldWalletChangeWaitsAtLeastTwoDays() public {
        EPKVault v = _newVault(1 hours, bytes32("short"));
        vm.prank(admin);
        v.finalizeSetup();
        address newCold = makeAddr("newCold");
        bytes memory change = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (newCold));
        vm.prank(admin);
        v.schedule(change, bytes32("c"));
        vm.warp(_now() + 2 days - 1);
        vm.prank(admin);
        vm.expectRevert(EPKVault.OperationNotReady.selector);
        v.executeScheduled(change, bytes32("c"));
        vm.warp(_now() + 1);
        vm.prank(admin);
        v.executeScheduled(change, bytes32("c"));
        assertEq(v.coldWallet(), newCold);
    }

    /// On test networks the same change takes 3 x delay: 15 minutes with the 5-minute test-network delay.
    function test_testnet_coldWalletChangeInFifteenMinutes() public {
        vm.chainId(97);
        EPKVault impl = new EPKVault();
        EPKRegistry r = new EPKRegistry(makeAddr("registryOwner"), address(impl), address(0));
        factory = new EPKVaultFactory(address(impl), address(r));
        EPKVault v = _newVault(5 minutes, bytes32("testnet"));
        vm.prank(admin);
        v.finalizeSetup();
        bytes memory change = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (makeAddr("c2")));
        vm.prank(admin);
        v.schedule(change, bytes32("t"));
        vm.warp(_now() + 15 minutes - 1);
        vm.prank(admin);
        vm.expectRevert(EPKVault.OperationNotReady.selector);
        v.executeScheduled(change, bytes32("t"));
        vm.warp(_now() + 1);
        vm.prank(admin);
        v.executeScheduled(change, bytes32("t"));
        assertEq(v.coldWallet(), makeAddr("c2"));
    }

    /// E10: a cold-wallet change is an ordinary operation — a panic kills it.
    function test_E10_panicKillsAPendingColdWalletChange() public {
        bytes memory change = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (attacker));
        vm.prank(admin);
        vault.schedule(change, bytes32("p"));
        vm.prank(guardian);
        vault.panic();
        vm.warp(_now() + 4 days);
        vm.prank(admin);
        vm.expectRevert(EPKVault.StaleOperation.selector);
        vault.executeScheduled(change, bytes32("p"));
        assertEq(vault.coldWallet(), cold);
    }

    /// E2: after setup the admin cannot set the cold wallet or the evacuator directly.
    function test_E2_noDirectChangeAfterSetup() public {
        vm.startPrank(admin);
        vm.expectRevert(EPKVault.NotTimelocked.selector);
        IEPKVaultEmergency(address(vault)).setColdWallet(attacker);
        vm.expectRevert(EPKVault.NotTimelocked.selector);
        IEPKVaultEmergency(address(vault)).setEvacuator(attacker);
        vm.stopPrank();
    }

    /// E7: the recovery key cannot schedule a cold-wallet change; it can cancel one.
    function test_E7_recoveryKeyCannotRedirectButCanCancel() public {
        bytes memory change = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (attacker));
        vm.prank(recoveryKey);
        vm.expectRevert(EPKVault.NotAdmin.selector);
        vault.schedule(change, bytes32("r"));
        vm.prank(admin);
        bytes32 id = vault.schedule(change, bytes32("r"));
        vm.prank(recoveryKey);
        vault.cancel(id);
    }

    /// Separate keys: the cold wallet and the evacuator never share a key with a role that runs the vault
    /// or with each other (so theft through evacuation always needs two keys).
    function test_separateKeysAreEnforced() public {
        EPKVault v = _newVault(DELAY, bytes32("keys"));
        vm.startPrank(admin);
        v.setSessionManager(manager);
        v.setCoSigner(coSigner);
        address[7] memory taken = [admin, guardian, guardian2, recoveryKey, manager, coSigner, address(v)];
        for (uint256 i = 0; i < taken.length; i++) {
            vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, taken[i]));
            IEPKVaultEmergency(address(v)).setColdWallet(taken[i]);
            vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, taken[i]));
            IEPKVaultEmergency(address(v)).setEvacuator(taken[i]);
        }
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, cold));
        IEPKVaultEmergency(address(v)).setEvacuator(cold);
        IEPKVaultEmergency(address(v)).setEvacuator(watchtower);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, watchtower));
        IEPKVaultEmergency(address(v)).setColdWallet(watchtower);
        IEPKVaultEmergency(address(v)).setEvacuator(address(0)); // switching the evacuator off is always possible
        assertEq(v.evacuator(), address(0));
        vm.stopPrank();
    }

    /// 2.4.1 (report of 2026-12-19): the rule holds both ways. Once the cold wallet or the evacuator is set,
    /// no role setter accepts its key — during setup (no delay) as well as later.
    function test_separateKeysAreEnforcedBothWays() public {
        EPKVault v = _newVault(DELAY, bytes32("both"));
        vm.startPrank(admin);
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        IEPKVaultEmergency(address(v)).setEvacuator(watchtower);
        address[2] memory keys = [cold, watchtower];
        for (uint256 i = 0; i < keys.length; i++) {
            bytes memory bad = abi.encodeWithSelector(EPKVault.BadRole.selector, keys[i]);
            vm.expectRevert(bad);
            v.setAdmin(keys[i]);
            vm.expectRevert(bad);
            v.setRecovery(keys[i]);
            vm.expectRevert(bad);
            v.setGuardian(keys[i], true);
            vm.expectRevert(bad);
            v.replaceGuardian(guardian, keys[i]);
            vm.expectRevert(bad);
            v.setSessionManager(keys[i]);
            vm.expectRevert(bad);
            v.setCoSigner(keys[i]);
        }
        v.setRecovery(address(0)); // "no recovery key" stays possible while evacuation is on
        assertEq(v.recovery(), address(0));
        vm.stopPrank();
    }

    /// 2.4.1: after setup the timelock refuses it too — here the recovery key tries to make the cold wallet
    /// the admin (the one-key evacuation of the report).
    function test_recoveryCannotMakeTheColdWalletTheAdmin() public {
        vm.prank(recoveryKey);
        vault.recoverAdmin(cold, bytes32("rc"));
        vm.warp(_now() + 2 * DELAY);
        vm.prank(recoveryKey);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, cold));
        vault.executeScheduled(abi.encodeCall(EPKVault.setAdmin, (cold)), bytes32("rc"));
        assertEq(vault.admin(), admin);
    }

    /// 2.4.1: even a vault whose roles already overlap (configured before 2.4.1) never lets ONE key both
    /// trigger the evacuation and receive it; a second, separate trigger key still can.
    function test_triggerKeyIsNeverTheReceivingKey() public {
        EPKVaultOverlap v = new EPKVaultOverlap();
        v.forceRoles(cold, recoveryKey, cold); // admin = cold wallet (the state the report reached)
        vm.deal(address(v), 5 ether);
        vm.prank(cold);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, cold));
        IEPKVaultEmergency(address(v)).evacuate(_all());
        assertEq(address(v).balance, 5 ether);

        vm.prank(recoveryKey);
        IEPKVaultEmergency(address(v)).evacuate(_all());
        assertEq(cold.balance, 5 ether);
    }

    /// E8: a cold wallet contract that re-enters while receiving native coin is refused; the evacuation of
    /// everything else completes.
    function test_E8_reentrantColdWalletIsRefused() public {
        ReenteringColdWallet rcw = new ReenteringColdWallet();
        EPKVault v = _newVault(DELAY, bytes32("reenter"));
        rcw.setVault(v);
        vm.startPrank(admin);
        v.setAsset(v.NATIVE(), 1 ether, 1 days, type(uint128).max);
        IEPKVaultEmergency(address(v)).setColdWallet(address(rcw));
        v.finalizeSetup();
        vm.stopPrank();
        vm.deal(address(v), 3 ether);
        vm.prank(admin);
        IEPKVaultEmergency(address(v)).evacuate(_all());
        assertEq(address(rcw).balance, 3 ether);
        assertEq(rcw.reentryError(), EPKVault.Reentrancy.selector);
    }

    /// E9: a token that refuses names itself and stops the call; an explicit list evacuates the rest.
    function test_E9_refusingTokenIsNamedAndCanBeLeftOut() public {
        EPKVault v = _newVault(DELAY, bytes32("false"));
        vm.startPrank(admin);
        v.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        v.setAsset(address(falseToken), 100e18, 1 days, type(uint128).max);
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        v.finalizeSetup();
        vm.stopPrank();
        token.mint(address(v), 7e18);

        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.TokenCallFailed.selector, address(falseToken)));
        IEPKVaultEmergency(address(v)).evacuate(_all());

        address[] memory only = new address[](1);
        only[0] = address(token);
        vm.prank(admin);
        IEPKVaultEmergency(address(v)).evacuate(only);
        assertEq(token.balanceOf(cold), 7e18);
    }

    /// E9: untracked tokens are never called by an evacuation.
    function test_E9_untrackedTokenIsRefused() public {
        address[] memory list = new address[](1);
        list[0] = address(untracked);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.UntrackedAsset.selector, address(untracked)));
        IEPKVaultEmergency(address(vault)).evacuate(list);
    }

    /// E9: a token that cannot even say its balance (paused, broken, upgraded into something else) is named too.
    function test_E9_tokenWithoutABalanceIsNamedAndCanBeLeftOut() public {
        vm.mockCallRevert(address(token), abi.encodeWithSelector(token.balanceOf.selector), "paused by issuer");
        vm.prank(recoveryKey);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.TokenCallFailed.selector, address(token)));
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        address[] memory only = new address[](1); // the native coin
        vm.prank(recoveryKey);
        IEPKVaultEmergency(address(vault)).evacuate(only);
        assertEq(cold.balance, 10 ether);
    }

    // ------------------------------------------------------------------ a stolen key cannot protect itself

    /// The thief of one key evacuates again and again; meanwhile the owner schedules `wayOut`. Returns true if it worked.
    function _besieged(address thief, bytes memory wayOut, uint256 wait) internal returns (bool ok) {
        bytes32 salt = keccak256(abi.encode(wayOut, _now()));
        vm.prank(admin);
        vault.schedule(wayOut, salt);
        for (uint256 i = 0; i < 4; i++) {
            vm.warp(_now() + wait / 4);
            vm.prank(thief);
            IEPKVaultEmergency(address(vault)).evacuate(_all());
        }
        vm.prank(admin);
        (ok,) = address(vault).call(abi.encodeCall(EPKVault.executeScheduled, (wayOut, salt)));
    }

    /// The evacuator is a hot key on a server. The admin or any guardian removes a stolen one at once.
    function test_stolenEvacuatorIsRemovedAtOnce() public {
        bytes memory set = abi.encodeCall(IEPKVaultEmergency.setEvacuator, (watchtower));
        _timelocked(vault, set, bytes32("e"), DELAY);
        address[4] memory others = [watchtower, recoveryKey, manager, makeAddr("stranger")];
        for (uint256 i = 0; i < 4; i++) {
            vm.prank(others[i]);
            vm.expectRevert(EPKVault.NotTimelocked.selector);
            IEPKVaultEmergency(address(vault)).setEvacuator(address(0));
        }
        vm.prank(guardian); // removing only: a guardian cannot put another key there
        vm.expectRevert(EPKVault.NotTimelocked.selector);
        IEPKVaultEmergency(address(vault)).setEvacuator(guardian2);
        vm.prank(guardian);
        IEPKVaultEmergency(address(vault)).setEvacuator(address(0));
        assertEq(vault.evacuator(), address(0));
        vm.prank(watchtower);
        vm.expectRevert(EPKVault.NotEvacuator.selector);
        IEPKVaultEmergency(address(vault)).evacuate(_all());

        _timelocked(vault, set, bytes32("e2"), DELAY);
        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).setEvacuator(address(0));
        assertEq(vault.evacuator(), address(0));
    }

    /// `cancel` refuses the recovery key on its own replacement, and evacuating does not get around that: this one
    /// change goes on, everything else ends. So a stolen recovery key is replaced within the documented time.
    function test_stolenRecoveryKeyCannotEndItsOwnReplacement() public {
        address fresh = makeAddr("newRecovery");
        assertTrue(_besieged(recoveryKey, abi.encodeCall(EPKVault.setRecovery, (fresh)), 3 * DELAY));
        assertEq(vault.recovery(), fresh);
        assertTrue(vault.paused());
        // and with the thief gone the vault comes back
        _timelocked(vault, abi.encodeCall(EPKVault.unpause, ()), bytes32("u"), DELAY);
        assertFalse(vault.paused());
    }

    /// A stolen evacuator ends pending changes too, the replacement of the recovery key included, but one call removes it.
    function test_stolenEvacuatorEndsChangesOnlyUntilItIsRemoved() public {
        _timelocked(vault, abi.encodeCall(IEPKVaultEmergency.setEvacuator, (watchtower)), bytes32("e"), DELAY);
        address fresh = makeAddr("newRecovery");
        assertFalse(_besieged(watchtower, abi.encodeCall(EPKVault.setDelay, (3 * DELAY)), DELAY));
        assertFalse(_besieged(watchtower, abi.encodeCall(EPKVault.setRecovery, (fresh)), 3 * DELAY));
        vm.prank(guardian);
        IEPKVaultEmergency(address(vault)).setEvacuator(address(0));
        assertTrue(_besieged(recoveryKey, abi.encodeCall(EPKVault.setRecovery, (fresh)), 3 * DELAY)); // both were stolen
        _timelocked(vault, abi.encodeCall(EPKVault.setDelay, (3 * DELAY)), bytes32("d"), DELAY);
        assertEq(vault.delay(), 3 * DELAY);
    }

    /// The exception is for the recovery key's own replacement only: neither another evacuation nor another change with
    /// the same id keeps anything alive.
    function test_nothingElseOutlivesAnEvacuation() public {
        _timelocked(vault, abi.encodeCall(IEPKVaultEmergency.setEvacuator, (watchtower)), bytes32("e"), DELAY);
        bytes memory replace = abi.encodeCall(EPKVault.setRecovery, (attacker));
        vm.prank(admin); // a stolen admin key, and only the evacuator is awake
        vault.schedule(replace, 0);
        vm.prank(watchtower);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        vm.warp(_now() + 3 * DELAY);
        vm.prank(admin);
        vm.expectRevert(EPKVault.StaleOperation.selector);
        vault.executeScheduled(replace, 0);

        // a vetoed `recoverAdmin`, no recovery key any more, and then an ordinary change with the very same id
        bytes memory take = abi.encodeCall(EPKVault.setAdmin, (attacker));
        vm.prank(recoveryKey);
        bytes32 id = vault.recoverAdmin(attacker, 0);
        vm.prank(guardian);
        vault.cancel(id);
        _timelocked(vault, abi.encodeCall(EPKVault.setRecovery, (address(0))), bytes32("r"), 3 * DELAY);
        vm.prank(admin);
        vault.schedule(take, 0);
        vm.prank(watchtower);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        vm.warp(_now() + DELAY);
        vm.prank(admin);
        vm.expectRevert(EPKVault.StaleOperation.selector);
        vault.executeScheduled(take, 0);
    }

    /// A panic, and the admin's own evacuation, do end the replacement of the recovery key: a thief with the admin key
    /// may have scheduled it.
    function test_panicAndTheAdminStillEndAReplacementOfTheRecoveryKey() public {
        bytes memory replace = abi.encodeCall(EPKVault.setRecovery, (attacker));
        for (uint256 i = 0; i < 2; i++) {
            vm.prank(admin);
            vault.schedule(replace, bytes32(i));
            if (i == 0) {
                vm.prank(guardian);
                vault.panic();
            } else {
                vm.prank(admin);
                IEPKVaultEmergency(address(vault)).evacuate(_all());
            }
            vm.prank(recoveryKey); // cannot bring it back to life
            IEPKVaultEmergency(address(vault)).evacuate(_all());
            vm.warp(_now() + 3 * DELAY);
            vm.prank(admin);
            vm.expectRevert(EPKVault.StaleOperation.selector);
            vault.executeScheduled(replace, bytes32(i));
        }
        assertEq(vault.recovery(), recoveryKey);
    }

    /// Of several replacements only the one scheduled last goes on, so there is never more than one to watch.
    function test_onlyTheLatestReplacementOutlivesAnEvacuation() public {
        bytes memory first = abi.encodeCall(EPKVault.setRecovery, (makeAddr("first")));
        bytes memory last = abi.encodeCall(EPKVault.setRecovery, (makeAddr("last")));
        vm.startPrank(admin);
        vault.schedule(first, 0);
        vault.schedule(last, 0);
        vm.stopPrank();
        vm.prank(recoveryKey);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        vm.warp(_now() + 3 * DELAY);
        vm.startPrank(admin);
        vm.expectRevert(EPKVault.StaleOperation.selector);
        vault.executeScheduled(first, 0);
        vault.executeScheduled(last, 0);
        vm.stopPrank();
        assertEq(vault.recovery(), makeAddr("last"));
    }

    /// Whoever evacuates, and paused or not: every policy, session and pending change ends, as with `panic`.
    /// (A version of this rule that skipped vaults which were paused already let a thief pause first and keep a
    /// scheduled redirect of the cold wallet alive.)
    function test_evacuationOfAPausedVaultEndsEverythingToo() public {
        _timelocked(vault, abi.encodeCall(IEPKVaultEmergency.setEvacuator, (watchtower)), bytes32("e"), DELAY);
        bytes memory redirect = abi.encodeCall(IEPKVaultEmergency.setColdWallet, (attacker));
        address[3] memory who = [admin, recoveryKey, watchtower];
        for (uint256 i = 0; i < 3; i++) {
            // setUp funds the first run. Give each later caller a non-empty vault too.
            if (i != 0) {
                token.mint(address(vault), 1_000e18);
                vm.deal(address(vault), 10 ether);
            }
            vm.startPrank(admin); // a stolen admin key
            vault.pause();
            vault.schedule(redirect, bytes32(i));
            vm.stopPrank();
            uint64 epoch = vault.epoch();
            vm.prank(who[i]);
            IEPKVaultEmergency(address(vault)).evacuate(_all());
            assertEq(vault.epoch(), epoch + 1);
            assertEq(token.balanceOf(cold), (i + 1) * 1_000e18);
            assertEq(cold.balance, (i + 1) * 10 ether);
            assertEq(token.balanceOf(address(vault)), 0);
            assertEq(address(vault).balance, 0);
            assertEq(untracked.balanceOf(address(vault)), 500e18);
            vm.warp(_now() + 3 * DELAY);
            vm.prank(admin);
            vm.expectRevert(EPKVault.StaleOperation.selector);
            vault.executeScheduled(redirect, bytes32(i));
        }
        assertEq(vault.coldWallet(), cold);
    }

    /// The admin key is stolen, the guardians are silent, and the thief pauses first. The recovery key alone still
    /// holds out: before every deadline an evacuation, which ends the ordinary changes (a shorter delay, a guardian of
    /// the thief's own, a role for the new admin), and a cancel for each guardian that is being replaced, which no
    /// evacuation ends. After 2 x delay the new admin takes over.
    function test_recoveryKeyAloneHoldsOutUntilTheNewAdmin() public {
        address newAdmin = makeAddr("newAdmin");
        vm.prank(recoveryKey);
        vault.recoverAdmin(newAdmin, 0);
        bytes[4] memory tricks = [
            abi.encodeCall(EPKVault.addDestination, (attacker)),
            abi.encodeCall(EPKVault.setDelay, (1 hours)),
            abi.encodeCall(EPKVault.setGuardian, (attacker, true)),
            abi.encodeCall(EPKVault.setGuardian, (newAdmin, true))
        ];
        bytes memory key = abi.encodeCall(EPKVault.setRecovery, (attacker)); // outlives the evacuations, but takes 3 x delay
        vm.startPrank(admin);
        vault.pause();
        vault.schedule(key, 0);
        vm.stopPrank();
        bytes[2] memory swaps = [
            abi.encodeCall(EPKVault.replaceGuardian, (guardian, attacker)),
            abi.encodeCall(EPKVault.replaceGuardian, (guardian2, newAdmin))
        ];
        for (uint256 i = 0; i < 2; i++) {
            vm.startPrank(admin);
            for (uint256 k = 0; k < 4; k++) {
                vault.schedule(tricks[k], bytes32(i));
            }
            vault.schedule(swaps[0], bytes32(i));
            vault.schedule(swaps[1], bytes32(i));
            vm.stopPrank();
            vm.warp(_now() + DELAY - 1);
            vm.startPrank(recoveryKey);
            IEPKVaultEmergency(address(vault)).evacuate(_all());
            vault.cancel(vault.hashOperation(swaps[0], bytes32(i)));
            vault.cancel(vault.hashOperation(swaps[1], bytes32(i)));
            vm.stopPrank();
            vm.warp(_now() + 1);
            for (uint256 k = 0; k < 4; k++) {
                vm.prank(admin);
                vm.expectRevert(EPKVault.StaleOperation.selector);
                vault.executeScheduled(tricks[k], bytes32(i));
            }
        }
        vm.prank(recoveryKey);
        vault.executeScheduled(abi.encodeCall(EPKVault.setAdmin, (newAdmin)), 0);
        assertEq(vault.admin(), newAdmin);
        bytes32 id = vault.hashOperation(key, 0);
        vm.prank(newAdmin);
        vault.cancel(id);
        vm.warp(_now() + DELAY);
        vm.prank(newAdmin);
        vm.expectRevert(EPKVault.UnknownOperation.selector);
        vault.executeScheduled(key, 0);
        assertEq(vault.recovery(), recoveryKey);
    }

    /// The reason for those cancels: an evacuation alone leaves a guardian's replacement alive, and with it the thief wins.
    function test_anEvacuationDoesNotEndAGuardiansReplacement() public {
        address newAdmin = makeAddr("newAdmin");
        vm.prank(recoveryKey);
        bytes32 rescue = vault.recoverAdmin(newAdmin, 0);
        bytes memory swap = abi.encodeCall(EPKVault.replaceGuardian, (guardian, attacker));
        vm.prank(admin);
        vault.schedule(swap, 0);
        vm.prank(recoveryKey);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        vm.warp(_now() + DELAY);
        vm.prank(admin);
        vault.executeScheduled(swap, 0);
        vm.prank(attacker);
        vault.cancel(rescue);
    }

    /// Nothing but `cancel` stops the recovery key's new admin: a panic does not.
    function test_aPanicDoesNotStopRecoverAdmin() public {
        vm.prank(recoveryKey);
        vault.recoverAdmin(attacker, 0);
        vm.prank(guardian);
        vault.panic();
        vm.warp(_now() + 2 * DELAY);
        vm.prank(recoveryKey);
        vault.executeScheduled(abi.encodeCall(EPKVault.setAdmin, (attacker)), 0);
        assertEq(vault.admin(), attacker);
    }

    /// A token that answers `transfer` with the amount instead of `true` can be paid with, so it can be evacuated too.
    function test_E9_tokenThatAnswersWithTheAmount() public {
        AmountToken odd = new AmountToken();
        _timelocked(vault, abi.encodeCall(EPKVault.setAsset, (address(odd), 100e18, 1 days, type(uint128).max)), bytes32("odd"), DELAY);
        odd.mint(address(vault), 5e18);
        vm.prank(admin);
        IEPKVaultEmergency(address(vault)).evacuate(_all());
        assertEq(odd.balanceOf(cold), 5e18);
        assertEq(token.balanceOf(cold), 1_000e18);
    }

    /// Native coin is an asset like any other: untracked, it stays behind.
    function test_untrackedNativeCoinStaysBehind() public {
        EPKVault v = _newVault(DELAY, bytes32("native"));
        vm.startPrank(admin);
        v.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        v.finalizeSetup();
        vm.stopPrank();
        vm.deal(address(v), 3 ether);
        vm.prank(admin);
        IEPKVaultEmergency(address(v)).evacuate(_all());
        assertEq(address(v).balance, 3 ether);
        address[] memory native = new address[](1);
        vm.prank(admin);
        vm.expectRevert(abi.encodeWithSelector(EPKVault.UntrackedAsset.selector, address(0)));
        IEPKVaultEmergency(address(v)).evacuate(native);
    }

    /// SPEC: no funds move during setup.
    function test_noEvacuationBeforeTheSetupIsFinished() public {
        EPKVault v = _newVault(DELAY, bytes32("setup"));
        vm.startPrank(admin);
        v.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        IEPKVaultEmergency(address(v)).setColdWallet(cold);
        vm.stopPrank();
        token.mint(address(v), 7e18);
        vm.prank(admin);
        vm.expectRevert(EPKVault.SetupNotFinished.selector);
        IEPKVaultEmergency(address(v)).evacuate(_all());
        assertEq(token.balanceOf(address(v)), 7e18);
    }

    /// E11: no cold wallet registered — evacuation is off.
    function test_E11_noColdWalletNoEvacuation() public {
        EPKVault v = _newVault(DELAY, bytes32("none"));
        vm.prank(admin);
        v.finalizeSetup();
        vm.prank(admin);
        vm.expectRevert(EPKVault.NoColdWallet.selector);
        IEPKVaultEmergency(address(v)).evacuate(_all());
    }

    /// Size guard (design §6): the vault keeps at least 100 bytes under the EIP-170 limit of 24,576 bytes.
    function test_vaultKeepsAtLeast100BytesUnderEIP170() public {
        assertLe(address(new EPKVault()).code.length, 24_476);
    }

    /// Called directly (not through a vault), the emergency module has no admin, cold wallet or assets.
    function test_moduleCalledDirectlyDoesNothing() public {
        EPKVaultEmergency m = new EPKVaultEmergency();
        vm.prank(admin);
        vm.expectRevert(EPKVault.NotEvacuator.selector);
        m.evacuate(_all());
        vm.prank(admin);
        vm.expectRevert(EPKVault.NotTimelocked.selector);
        m.setColdWallet(attacker);
    }

    /// Any other unknown call to the vault still reverts (the module has no other functions).
    function test_unknownCallsStillRevert() public {
        (bool ok,) = address(vault).call(abi.encodeWithSignature("drain(address)", attacker));
        assertFalse(ok);
        (ok,) = address(vault).call{value: 1}(abi.encodeWithSignature("evacuate(address[])", new address[](0)));
        assertFalse(ok); // not payable
    }

    /// Ordinary operation is untouched: without an evacuation nothing changes for policies, limits and
    /// the timelock (the full existing suite runs on the same vault code).
    function test_evacuationIsNotNeededForOrdinaryUse() public view {
        assertFalse(vault.paused());
        assertEq(vault.coldWallet(), cold);
        assertEq(vault.evacuator(), address(0));
    }
}
