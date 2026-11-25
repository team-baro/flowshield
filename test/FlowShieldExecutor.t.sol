// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {FlowShieldExecutor, ISwapRouter02, IExactOutputRouter} from "../contracts/FlowShieldExecutor.sol";

interface Vm {
    function chainId(uint256 value) external;
    function warp(uint256 value) external;
    function prank(address caller) external;
    function expectRevert(bytes4 selector) external;
    function expectEmit(bool topic1, bool topic2, bool topic3, bool data, address emitter) external;
}

contract TestToken {
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    bool public failTransfer;

    function setFailTransfer() external {
        failTransfer = true;
    }

    function mint(address account, uint256 amount) external {
        balanceOf[account] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        if (failTransfer) return false;
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}

contract TestRouter is ISwapRouter02 {
    error RouterFailed();

    enum Behavior {
        Normal,
        Reverting,
        PartialInput,
        TooLittleOutput,
        WrongOutputReport,
        Reentrant
    }

    Behavior public behavior;
    ExactInputSingleParams public lastSwap;

    function setBehavior(Behavior value) external {
        behavior = value;
    }

    function exactOutputSingle(IExactOutputRouter.ExactOutputSingleParams calldata params) external returns (uint256) {
        uint256 spent = params.amountInMaximum - 1;
        require(TestToken(params.tokenIn).transferFrom(msg.sender, address(this), spent));
        TestToken(params.tokenOut).mint(params.recipient, params.amountOut);
        return spent;
    }

    function exactInputSingle(ExactInputSingleParams calldata params) external payable returns (uint256 amountOut) {
        if (behavior == Behavior.Reverting) revert RouterFailed();
        if (behavior == Behavior.Reentrant) {
            FlowShieldExecutor(msg.sender).execute(bytes32(uint256(2)), true, 1, 1, block.timestamp);
        }

        lastSwap = params;
        uint256 spent = behavior == Behavior.PartialInput ? params.amountIn - 1 : params.amountIn;
        require(TestToken(params.tokenIn).transferFrom(msg.sender, address(this), spent));
        amountOut = params.amountOutMinimum;
        uint256 delivered = behavior == Behavior.TooLittleOutput ? amountOut - 1 : amountOut;
        TestToken(params.tokenOut).mint(params.recipient, delivered);
        if (behavior == Behavior.WrongOutputReport) return amountOut + 1;
    }
}

contract FlowShieldExecutorTest {
    event SwapExecuted(bytes32 indexed executionId, bool indexed buyBase, uint256 amountIn, uint256 amountOut);

    Vm private constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    address private constant OWNER = address(0x1234);
    address private constant OPERATOR = address(0x2345);
    address private constant TREASURY = address(0x3456);
    bytes32 private constant EXECUTION = bytes32(uint256(1));
    uint256 private constant HSK_CHAIN = 177;
    uint256 private constant BASE_CAP = 100 ether;
    uint256 private constant QUOTE_CAP = 50_000_000;

    TestToken private base;
    TestToken private quote;
    TestRouter private router;
    FlowShieldExecutor private executor;

    function setUp() external {
        vm.chainId(HSK_CHAIN);
        vm.warp(1000);
        base = new TestToken();
        quote = new TestToken();
        router = new TestRouter();
        executor = new FlowShieldExecutor(
            HSK_CHAIN,
            address(router),
            address(base),
            address(quote),
            3000,
            TREASURY,
            OWNER,
            OPERATOR,
            BASE_CAP,
            QUOTE_CAP
        );
        base.mint(TREASURY, 300 ether);
        quote.mint(TREASURY, 150_000_000);
        vm.prank(TREASURY);
        base.approve(address(executor), 200 ether);
        vm.prank(TREASURY);
        quote.approve(address(executor), 100_000_000);
    }

    function testBuySendsBaseOnlyToTreasuryAndRevokesAllowance() external {
        _unpause();
        vm.expectEmit(true, true, false, true, address(executor));
        emit SwapExecuted(EXECUTION, true, QUOTE_CAP, 90 ether);
        vm.prank(OPERATOR);
        uint256 amount = executor.execute(EXECUTION, true, QUOTE_CAP, 90 ether, block.timestamp);

        require(amount == 90 ether && base.balanceOf(TREASURY) == 390 ether);
        require(quote.balanceOf(TREASURY) == 100_000_000 && quote.balanceOf(address(executor)) == 0);
        require(quote.allowance(address(executor), address(router)) == 0);
        require(executor.usedExecutionIds(EXECUTION));

        (
            address tokenIn,
            address tokenOut,
            uint24 fee,
            address recipient,
            uint256 inAmount,
            uint256 minOut,
            uint160 limit
        ) = router.lastSwap();
        require(tokenIn == address(quote) && tokenOut == address(base));
        require(fee == 3000 && recipient == TREASURY);
        require(inAmount == QUOTE_CAP && minOut == 90 ether && limit == 0);
    }

    function testExactBaseBuyRefundsAndConsumesPlan() external {
        _unpause();
        vm.prank(OPERATOR);
        uint256 spent = executor.buyExactBase(EXECUTION, BASE_CAP, QUOTE_CAP, block.timestamp);
        require(spent == QUOTE_CAP - 1);
        require(quote.balanceOf(TREASURY) == 150_000_000 - spent);
        require(base.balanceOf(TREASURY) == 300 ether + BASE_CAP);
        require(quote.allowance(address(executor), address(router)) == 0);
        vm.expectRevert(FlowShieldExecutor.DuplicateExecutionId.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, false, 1, 1, block.timestamp);
    }

    function testSellSendsQuoteOnlyToTreasuryAndRevokesAllowance() external {
        _unpause();
        vm.prank(OPERATOR);
        uint256 amount = executor.execute(EXECUTION, false, BASE_CAP, 8_000_000, block.timestamp);
        require(amount == 8_000_000 && quote.balanceOf(TREASURY) == 158_000_000);
        require(base.balanceOf(TREASURY) == 200 ether && base.balanceOf(address(executor)) == 0);
        require(base.allowance(address(executor), address(router)) == 0);
    }

    function testStartsPausedAndOwnerCanPauseAgain() external {
        require(executor.paused());
        vm.expectRevert(FlowShieldExecutor.Paused.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);

        _unpause();
        vm.prank(OWNER);
        executor.setPaused(true);
        vm.expectRevert(FlowShieldExecutor.Paused.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);
    }

    function testAuthorizationAndOperatorRotation() external {
        _unpause();
        vm.expectRevert(FlowShieldExecutor.Unauthorized.selector);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);
        vm.expectRevert(FlowShieldExecutor.Unauthorized.selector);
        executor.setOperator(address(this));
        vm.expectRevert(FlowShieldExecutor.Unauthorized.selector);
        executor.setPaused(true);

        vm.prank(OWNER);
        executor.setOperator(address(this));
        vm.expectRevert(FlowShieldExecutor.Unauthorized.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);
        require(executor.execute(EXECUTION, true, 1, 1, block.timestamp) == 1);
    }

    function testRejectsWrongChainAndInvalidRouterAtDeployment() external {
        vm.expectRevert(FlowShieldExecutor.WrongChain.selector);
        new FlowShieldExecutor(
            HSK_CHAIN + 1,
            address(router),
            address(base),
            address(quote),
            3000,
            TREASURY,
            OWNER,
            OPERATOR,
            BASE_CAP,
            QUOTE_CAP
        );
        vm.expectRevert(FlowShieldExecutor.InvalidConfiguration.selector);
        new FlowShieldExecutor(
            HSK_CHAIN,
            address(0x1111),
            address(base),
            address(quote),
            3000,
            TREASURY,
            OWNER,
            OPERATOR,
            BASE_CAP,
            QUOTE_CAP
        );
        vm.expectRevert(FlowShieldExecutor.InvalidConfiguration.selector);
        new FlowShieldExecutor(
            HSK_CHAIN,
            address(router),
            address(base),
            address(base),
            3000,
            TREASURY,
            OWNER,
            OPERATOR,
            BASE_CAP,
            QUOTE_CAP
        );
    }

    function testRejectsWrongChainAndExpiryAtExecution() external {
        _unpause();
        vm.chainId(HSK_CHAIN + 1);
        vm.expectRevert(FlowShieldExecutor.WrongChain.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);
        vm.chainId(HSK_CHAIN);
        vm.expectRevert(FlowShieldExecutor.Expired.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp - 1);
    }

    function testRejectsZeroExecutionIdAndReuseAcrossDirections() external {
        _unpause();
        vm.expectRevert(FlowShieldExecutor.InvalidExecutionId.selector);
        vm.prank(OPERATOR);
        executor.execute(bytes32(0), true, 1, 1, block.timestamp);

        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 1, 1, block.timestamp);
        vm.expectRevert(FlowShieldExecutor.DuplicateExecutionId.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, false, 1, 1, block.timestamp);
    }

    function testRejectsInvalidAmountForEachSide() external {
        _unpause();
        vm.expectRevert(FlowShieldExecutor.InvalidAmount.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, QUOTE_CAP + 1, 1, block.timestamp);
        vm.expectRevert(FlowShieldExecutor.InvalidAmount.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, false, BASE_CAP + 1, 1, block.timestamp);
        vm.expectRevert(FlowShieldExecutor.InvalidAmount.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, false, 0, 1, block.timestamp);
        vm.expectRevert(FlowShieldExecutor.InvalidAmount.selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, false, 1, 0, block.timestamp);
    }

    function testRouterRevertRollsBackPullAndExecutionId() external {
        _unpause();
        router.setBehavior(TestRouter.Behavior.Reverting);
        _expectFailedSwap(TestRouter.RouterFailed.selector);
        router.setBehavior(TestRouter.Behavior.Normal);
        vm.prank(OPERATOR);
        require(executor.execute(EXECUTION, true, 10, 10, block.timestamp) == 10);
    }

    function testRejectsPartialInputAndOutputBelowLimit() external {
        _unpause();
        router.setBehavior(TestRouter.Behavior.PartialInput);
        _expectFailedSwap(FlowShieldExecutor.UnexpectedInputBalance.selector);
        router.setBehavior(TestRouter.Behavior.TooLittleOutput);
        _expectFailedSwap(FlowShieldExecutor.InsufficientOutput.selector);
        router.setBehavior(TestRouter.Behavior.WrongOutputReport);
        _expectFailedSwap(FlowShieldExecutor.InsufficientOutput.selector);
    }

    function testRejectsFalseReturningToken() external {
        _unpause();
        quote.setFailTransfer();
        _expectFailedSwap(FlowShieldExecutor.TokenOperationFailed.selector);
    }

    function testBlocksReentryFromAuthorizedOperator() external {
        _unpause();
        vm.prank(OWNER);
        executor.setOperator(address(router));
        router.setBehavior(TestRouter.Behavior.Reentrant);
        vm.expectRevert(FlowShieldExecutor.ReentrantCall.selector);
        vm.prank(address(router));
        executor.execute(EXECUTION, true, 10, 10, block.timestamp);
        require(!executor.usedExecutionIds(EXECUTION) && !executor.usedExecutionIds(bytes32(uint256(2))));
    }

    function _expectFailedSwap(bytes4 selector) private {
        vm.expectRevert(selector);
        vm.prank(OPERATOR);
        executor.execute(EXECUTION, true, 10, 10, block.timestamp);
        require(quote.balanceOf(TREASURY) == 150_000_000 && base.balanceOf(TREASURY) == 300 ether);
        require(quote.allowance(TREASURY, address(executor)) == 100_000_000);
        require(quote.allowance(address(executor), address(router)) == 0);
        require(!executor.usedExecutionIds(EXECUTION));
    }

    function _unpause() private {
        vm.prank(OWNER);
        executor.setPaused(false);
    }
}
