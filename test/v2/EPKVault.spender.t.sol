// SPDX-License-Identifier: LicenseRef-IBITI-EPK-1.0
pragma solidity ^0.8.24;

import "forge-std/Test.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";

import {EPKVault, IEPKVaultEmergency} from "../../contracts/v2/EPKVault.sol";
import {EPKRegistry} from "../../contracts/v2/EPKRegistry.sol";
import {EPKVaultFactory} from "../../contracts/v2/EPKVaultFactory.sol";
import {TestToken} from "./V2Mocks.sol";

/// A DEX router as they all are: it pulls what it was approved, takes native value with a call, and hands whatever
/// lies in it to anyone who asks.
contract OpenRouter {
    function trade(address token, uint256 amount) external {
        IERC20(token).transferFrom(msg.sender, address(this), amount);
    }

    function tradeNative() external payable {}

    function sweep(address token, address to) external {
        IERC20(token).transfer(to, IERC20(token).balanceOf(address(this)));
    }

    receive() external payable {}
}

/// Spenders: contracts that may be approved and called with value, but never receive a plain transfer. Before this
/// list a router had to be a destination, and a payments key could "pay" the router, where anyone takes the tokens.
contract EPKVaultSpenderTest is Test {
    uint256 constant DELAY = 1 days;
    uint256 constant PK = 0xA11CE;

    EPKVault vault;
    TestToken token;
    OpenRouter router;
    uint256 pid;

    address admin = makeAddr("admin");
    address guardian = makeAddr("guardian");
    address guardian2 = makeAddr("guardian2");
    address friend = makeAddr("friend");
    address thief = makeAddr("thief");

    function setUp() public {
        EPKVault impl = new EPKVault();
        EPKRegistry registry = new EPKRegistry(makeAddr("registryOwner"), address(impl), address(0));
        EPKVaultFactory factory = new EPKVaultFactory(address(impl), address(registry));
        token = new TestToken("TKN");
        router = new OpenRouter();
        address[] memory g = new address[](2);
        (g[0], g[1]) = (guardian, guardian2);
        vm.startPrank(admin);
        vault = EPKVault(payable(factory.createVault(g, DELAY, address(0), bytes32("s"))));
        vault.setAsset(address(token), 100e18, 1 days, type(uint128).max);
        vault.setAsset(address(0), 1 ether, 1 days, type(uint128).max);
        vault.addDestination(friend);
        _list().setSpender(address(router), true); // during setup: direct
        pid = vault.createPolicy(vm.addr(PK), 0, 1 ether, address(0));
        vault.setAgent(pid, vm.addr(PK), true, 0);
        vault.setCall(pid, address(token), IERC20.transfer.selector, true);
        vault.setCall(pid, address(token), IERC20.transferFrom.selector, true);
        vault.setCall(pid, address(token), IERC20.approve.selector, true);
        vault.setCall(pid, address(router), OpenRouter.trade.selector, true);
        vault.setCall(pid, address(router), OpenRouter.tradeNative.selector, true);
        vault.setCall(pid, address(router), bytes4(0), true); // even if the owner allows plain native transfers to it
        vault.finalizeSetup();
        vm.stopPrank();
        token.mint(address(vault), 1_000e18);
        vm.deal(address(vault), 10 ether);
    }

    function _list() internal view returns (IEPKVaultEmergency) {
        return IEPKVaultEmergency(address(vault));
    }

    function _call(address target, uint256 value, bytes memory data) internal pure returns (EPKVault.Call[] memory c) {
        c = new EPKVault.Call[](1);
        c[0] = EPKVault.Call(target, value, data);
    }

    function _run(EPKVault.Call[] memory c, bytes memory err) internal {
        uint256 deadline = vm.getBlockTimestamp() + 1 hours;
        bytes32 d = vault.getExecuteDigest(pid, vm.addr(PK), c, vault.nonces(pid), deadline);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(PK, d);
        if (err.length != 0) vm.expectRevert(err);
        vm.prank(vm.addr(PK));
        vault.execute(pid, c, deadline, abi.encodePacked(r, s, v), "");
    }

    function _refused() internal view returns (bytes memory) {
        return abi.encodeWithSelector(EPKVault.DestinationNotAllowed.selector, address(router));
    }

    function _trade(uint256 amount) internal view returns (EPKVault.Call[] memory c) {
        c = new EPKVault.Call[](3);
        c[0] = EPKVault.Call(address(token), 0, abi.encodeCall(IERC20.approve, (address(router), amount)));
        c[1] = EPKVault.Call(address(router), 0, abi.encodeCall(OpenRouter.trade, (address(token), amount)));
        c[2] = EPKVault.Call(address(token), 0, abi.encodeCall(IERC20.approve, (address(router), 0)));
    }

    function test_aSpenderIsApprovedAndCalled() public {
        assertTrue(_list().isSpender(address(router)));
        assertFalse(vault.isDestination(address(router)));
        _run(_trade(5e18), "");
        _run(_call(address(router), 0.5 ether, abi.encodeCall(OpenRouter.tradeNative, ())), "");
        assertEq(token.balanceOf(address(router)), 5e18);
        assertEq(address(router).balance, 0.5 ether);
        assertEq(vault.availableToSpend(address(token)), 95e18); // charged like everything else
    }

    /// The stolen payments key: nothing can be parked in the router for the thief to sweep.
    function test_aSpenderNeverReceivesATransfer() public {
        _run(_call(address(token), 0, abi.encodeCall(IERC20.transfer, (address(router), 1e18))), _refused());
        _run(_call(address(token), 0, abi.encodeCall(IERC20.transferFrom, (address(vault), address(router), 1e18))), _refused());
        _run(_call(address(router), 0.5 ether, ""), _refused());
        router.sweep(address(token), thief);
        assertEq(token.balanceOf(thief), 0);
        assertEq(address(router).balance, 0);
        _run(_call(address(token), 0, abi.encodeCall(IERC20.transfer, (friend, 1e18))), ""); // payees are paid as before
    }

    /// Allowing waits in the timelock; the admin or any guardian forbids at once.
    function test_allowingIsTimelockedForbiddingIsInstant() public {
        address other = makeAddr("otherRouter");
        address[3] memory all = [admin, guardian, thief];
        for (uint256 i = 0; i < 3; i++) {
            vm.prank(all[i]);
            vm.expectRevert(EPKVault.NotTimelocked.selector);
            _list().setSpender(other, true);
        }
        vm.prank(thief);
        vm.expectRevert(EPKVault.NotTimelocked.selector);
        _list().setSpender(address(router), false);

        vm.expectEmit(true, true, true, true, address(vault));
        emit EPKVault.SpenderSet(address(router), false);
        vm.prank(guardian);
        _list().setSpender(address(router), false);
        _run(_trade(5e18), _refused());

        bytes memory allow = abi.encodeCall(IEPKVaultEmergency.setSpender, (address(router), true));
        vm.prank(admin);
        vault.schedule(allow, 0);
        vm.warp(vm.getBlockTimestamp() + DELAY);
        vm.prank(admin);
        vault.executeScheduled(allow, 0);
        _run(_trade(5e18), "");
        vm.prank(admin);
        _list().setSpender(address(router), false);
        assertFalse(_list().isSpender(address(router)));
    }

    function test_theVaultAndNobodyAreNoSpenders() public {
        address[2] memory bad = [address(0), address(vault)];
        for (uint256 i = 0; i < 2; i++) {
            bytes memory allow = abi.encodeCall(IEPKVaultEmergency.setSpender, (bad[i], true));
            vm.prank(admin);
            vault.schedule(allow, 0);
            vm.warp(vm.getBlockTimestamp() + DELAY);
            vm.prank(admin);
            vm.expectRevert(abi.encodeWithSelector(EPKVault.BadRole.selector, bad[i]));
            vault.executeScheduled(allow, 0);
        }
    }

    /// A destination keeps working as a spender too, so vaults set up before this list go on as they were.
    function test_aDestinationMayStillBeApproved() public {
        bytes memory add = abi.encodeCall(EPKVault.addDestination, (address(router)));
        vm.prank(admin);
        _list().setSpender(address(router), false);
        vm.prank(admin);
        vault.schedule(add, 0);
        vm.warp(vm.getBlockTimestamp() + DELAY);
        vm.prank(admin);
        vault.executeScheduled(add, 0);
        _run(_trade(5e18), "");
    }
}
