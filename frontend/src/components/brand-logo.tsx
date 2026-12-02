const mark = "/brand/flowshield-mark.svg";

export function BrandLogo({ wordmark = false }: { wordmark?: boolean }) {
  // The enclosing home link or assistant name supplies the accessible label.
  const symbol = <img src={mark} width={64} height={64} alt="" className="block h-7 w-auto scheme-light" />;
  if (!wordmark) return symbol;

  return (
    <picture className="block shrink-0">
      <source media="(min-width: 48rem)" srcSet="/brand/flowshield-logo.svg" width={284} height={64} />
      {symbol}
    </picture>
  );
}
