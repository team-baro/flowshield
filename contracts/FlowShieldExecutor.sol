// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

interface IERC20 {
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
    function approve(address spender, uint256 amount) external returns (bool);
}

interface ISwapRouter02 {
    struct ExactInputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountIn;
        uint256 amountOutMinimum;
        uint160 sqrtPriceLimitX96;
    }

    function exactInputSingle(ExactInputSingleParams calldata params) external payable returns (uint256 amountOut);
}

interface IExactOutputRouter {
    struct ExactOutputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 amountOut;
        uint256 amountInMaximum;
        uint160 sqrtPriceLimitX96;
    }
    function exactOutputSingle(ExactOutputSingleParams calldata params) external payable returns (uint256 amountIn);
}

/// @notice Executes bounded swaps from a fixed treasury through a fixed pool route.
contract FlowShieldExecutor {
    error InvalidConfiguration();
    error WrongChain();
    error Unauthorized();
    error Paused();
    error ReentrantCall();
    error Expired();
    error InvalidExecutionId();
    error DuplicateExecutionId();
    error InvalidAmount();
    error TokenOperationFailed();
    error UnexpectedInputBalance();
    error InsufficientOutput();

    event SwapExecuted(bytes32 indexed executionId, bool indexed buyBase, uint256 amountIn, uint256 amountOut);
    event PauseChanged(bool paused);
    event OperatorChanged(address indexed operator);

    uint256 public immutable chainId;
    address public immutable router;
    address public immutable base;
    address public immutable quote;
    uint24 public immutable fee;
    address public immutable treasury;
    address public immutable owner;
    uint256 public immutable maxBaseInput;
    uint256 public immutable maxQuoteInput;

    address public operator;
    bool public paused = true;
    mapping(bytes32 => bool) public usedExecutionIds;

    bool private executing;

    constructor(
        uint256 chainId_,
        address router_,
        address base_,
        address quote_,
        uint24 fee_,
        address treasury_,
        address owner_,
        address operator_,
        uint256 maxBaseInput_,
        uint256 maxQuoteInput_
    ) {
        if (block.chainid != chainId_) revert WrongChain();
        if (
            router_.code.length == 0 || base_.code.length == 0 || quote_.code.length == 0 || base_ == quote_
                || fee_ == 0 || fee_ >= 1_000_000 || treasury_ == address(0) || treasury_ == address(this)
                || owner_ == address(0) || operator_ == address(0) || maxBaseInput_ == 0 || maxQuoteInput_ == 0
        ) revert InvalidConfiguration();

        chainId = chainId_;
        router = router_;
        base = base_;
        quote = quote_;
        fee = fee_;
        treasury = treasury_;
        owner = owner_;
        operator = operator_;
        maxBaseInput = maxBaseInput_;
        maxQuoteInput = maxQuoteInput_;

        emit PauseChanged(true);
        emit OperatorChanged(operator_);
    }

    function setPaused(bool value) external {
        if (msg.sender != owner) revert Unauthorized();
        paused = value;
        emit PauseChanged(value);
    }

    function setOperator(address value) external {
        if (msg.sender != owner) revert Unauthorized();
        if (value == address(0)) revert InvalidConfiguration();
        operator = value;
        emit OperatorChanged(value);
    }

    function execute(bytes32 executionId, bool buyBase, uint256 amountIn, uint256 minAmountOut, uint256 deadline)
        external
        returns (uint256 amountOut)
    {
        _begin(executionId, deadline);
        uint256 inputLimit = buyBase ? maxQuoteInput : maxBaseInput;
        if (amountIn == 0 || amountIn > inputLimit || minAmountOut == 0) revert InvalidAmount();

        address tokenIn = buyBase ? quote : base;
        address tokenOut = buyBase ? base : quote;
        amountOut = _swap(tokenIn, tokenOut, amountIn, minAmountOut);
        executing = false;

        emit SwapExecuted(executionId, buyBase, amountIn, amountOut);
    }

    function _begin(bytes32 executionId, uint256 deadline) private {
        if (msg.sender != operator) revert Unauthorized();
        if (executing) revert ReentrantCall();
        if (paused) revert Paused();
        if (block.chainid != chainId) revert WrongChain();
        if (block.timestamp > deadline) revert Expired();
        if (executionId == bytes32(0)) revert InvalidExecutionId();
        if (usedExecutionIds[executionId]) revert DuplicateExecutionId();

        executing = true;
        usedExecutionIds[executionId] = true;
    }

    /// Buy exactly the base quantity eligible for the CEX hedge, returning unused quote to treasury.
    function buyExactBase(bytes32 executionId, uint256 amountOut, uint256 maxIn, uint256 deadline)
        external returns (uint256 spent)
    {
        _begin(executionId, deadline);
        if (amountOut == 0 || amountOut > maxBaseInput || maxIn == 0 || maxIn > maxQuoteInput) revert InvalidAmount();
        uint256 startQuote = IERC20(quote).balanceOf(address(this));
        uint256 treasuryQuote = IERC20(quote).balanceOf(treasury);
        uint256 treasuryBase = IERC20(base).balanceOf(treasury);
        _checkedTokenCall(quote, abi.encodeCall(IERC20.transferFrom, (treasury, address(this), maxIn)));
        if (IERC20(quote).balanceOf(address(this)) != startQuote + maxIn) revert UnexpectedInputBalance();
        _checkedTokenCall(quote, abi.encodeCall(IERC20.approve, (router, maxIn)));
        spent = IExactOutputRouter(router).exactOutputSingle(
            IExactOutputRouter.ExactOutputSingleParams(quote, base, fee, treasury, amountOut, maxIn, 0)
        );
        _checkedTokenCall(quote, abi.encodeCall(IERC20.approve, (router, 0)));
        if (spent == 0 || spent > maxIn) revert InvalidAmount();
        if (spent < maxIn) _checkedTokenCall(quote, abi.encodeCall(IERC20.transfer, (treasury, maxIn - spent)));
        if (IERC20(quote).balanceOf(address(this)) != startQuote ||
            IERC20(quote).balanceOf(treasury) + spent != treasuryQuote) revert UnexpectedInputBalance();
        if (IERC20(base).balanceOf(treasury) != treasuryBase + amountOut) revert InsufficientOutput();
        executing = false;
        emit SwapExecuted(executionId, true, spent, amountOut);
    }

    function _swap(address tokenIn, address tokenOut, uint256 amountIn, uint256 minAmountOut)
        private
        returns (uint256 amountOut)
    {
        uint256 startInput = IERC20(tokenIn).balanceOf(address(this));
        uint256 startTreasuryInput = IERC20(tokenIn).balanceOf(treasury);
        uint256 startTreasuryOutput = IERC20(tokenOut).balanceOf(treasury);

        _checkedTokenCall(tokenIn, abi.encodeCall(IERC20.transferFrom, (treasury, address(this), amountIn)));
        if (IERC20(tokenIn).balanceOf(address(this)) != startInput + amountIn) revert UnexpectedInputBalance();
        _checkedTokenCall(tokenIn, abi.encodeCall(IERC20.approve, (router, amountIn)));

        uint256 reportedOut = ISwapRouter02(router)
            .exactInputSingle(
                ISwapRouter02.ExactInputSingleParams({
                    tokenIn: tokenIn,
                    tokenOut: tokenOut,
                    fee: fee,
                    recipient: treasury,
                    amountIn: amountIn,
                    amountOutMinimum: minAmountOut,
                    sqrtPriceLimitX96: 0
                })
            );

        _checkedTokenCall(tokenIn, abi.encodeCall(IERC20.approve, (router, 0)));
        uint256 endTreasuryInput = IERC20(tokenIn).balanceOf(treasury);
        if (
            IERC20(tokenIn).balanceOf(address(this)) != startInput || endTreasuryInput > startTreasuryInput
                || startTreasuryInput - endTreasuryInput != amountIn
        ) revert UnexpectedInputBalance();

        uint256 endTreasuryOutput = IERC20(tokenOut).balanceOf(treasury);
        if (endTreasuryOutput < startTreasuryOutput) revert InsufficientOutput();
        amountOut = endTreasuryOutput - startTreasuryOutput;
        if (amountOut < minAmountOut || amountOut != reportedOut) revert InsufficientOutput();
    }

    function _checkedTokenCall(address token, bytes memory data) private {
        (bool success, bytes memory result) = token.call(data);
        if (!success || (result.length != 0 && (result.length != 32 || !abi.decode(result, (bool))))) {
            revert TokenOperationFailed();
        }
    }
}
