"use client";

import { useEffect, useState } from "react";
import { ArrowUpRight, LoaderCircle, Radio } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fetchJson, numberLabel } from "@/types";
import { label } from "./types";

type Asset = "ETH" | "BTC";
interface LiveQuote {
  asset: Asset;
  status: "ok" | "unavailable" | "pending";
  checked_ms: number;
  reason?: string | null;
  block?: number | null;
  block_hash?: string | null;
  book_ms?: number | null;
  quantity?: string | null;
  dex_buy?: string | null;
  dex_sell?: string | null;
  cex_buy?: string | null;
  cex_sell?: string | null;
}

function checkedAt(value: number | null | undefined) {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) return "Unavailable";
  return (
    new Intl.DateTimeFormat("en-GB", {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      timeZone: "UTC",
    }).format(value) + " UTC"
  );
}

export function BlockLink({ hash }: { hash?: string | null }) {
  if (!hash || !/^0x[a-fA-F0-9]{64}$/.test(hash)) return null;
  return (
    <Button variant="link" size="sm" className="w-fit px-0" asChild>
      <a href={"https://hsk.blockscout.com/block/" + hash} target="_blank" rel="noreferrer">
        View block on HashKey Chain <ArrowUpRight />
      </a>
    </Button>
  );
}

export function LiveMarket({ asset }: { asset: Asset }) {
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<LiveQuote | null>(null);

  useEffect(() => {
    if (!attempt) return;
    const request = new AbortController();
    let retryTimer: ReturnType<typeof setTimeout>;
    let active = true;
    let lastCheck: number | undefined;
    function unavailable(reason: string) {
      setBusy(false);
      setResult({ asset, status: "unavailable", checked_ms: lastCheck ?? Date.now(), reason });
    }
    const deadline = setTimeout(() => {
      if (!active) return;
      request.abort();
      clearTimeout(retryTimer);
      unavailable("No live quote arrived within 18 seconds.");
    }, 18000);

    async function check() {
      try {
        const quote = await fetchJson<LiveQuote>("/api/v3/market/" + asset, { signal: request.signal });
        if (!active || request.signal.aborted) return;
        if (quote.asset !== asset) throw new Error("The source returned a different market.");
        lastCheck = quote.checked_ms;
        setResult(quote);
        if (quote.status === "pending" || quote.reason === "PROBE_IN_PROGRESS") {
          retryTimer = setTimeout(() => void check(), 2000);
          return;
        }
        clearTimeout(deadline);
        setBusy(false);
      } catch (error) {
        if (!active || request.signal.aborted) return;
        clearTimeout(deadline);
        unavailable(error instanceof Error ? error.message : "The market feed is unavailable.");
      }
    }
    void check();
    return () => {
      active = false;
      request.abort();
      clearTimeout(retryTimer);
      clearTimeout(deadline);
    };
  }, [attempt, asset]);

  return (
    <section aria-label={asset + " live market check"} className="grid min-w-0 gap-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="w-fit"
        disabled={busy}
        onClick={() => {
          setResult(null);
          setBusy(true);
          setAttempt((n) => n + 1);
        }}
      >
        {busy ? <LoaderCircle className="motion-safe:animate-spin" /> : <Radio />}
        {busy ? "Checking live market" : "Check live market"}
      </Button>
      <div aria-live="polite" className="min-w-0">
        {busy && (
          <p role="status" className="text-xs text-muted-foreground">
            Reading HSKSwap and HashKey Global{result?.checked_ms ? " / " + checkedAt(result.checked_ms) : "…"}
          </p>
        )}
        {!busy && result && (
          <div className="grid min-w-0 gap-2 rounded-lg border bg-muted/30 p-3">
            <h3 className="text-sm font-semibold">
              {result.status === "ok" ? "Live market quote" : "Live market unavailable"}
            </h3>
            <p className="text-xs text-muted-foreground">
              HSKSwap and HashKey Global / Checked {checkedAt(result.checked_ms)}
            </p>
            {result.status === "ok" ? (
              <>
                <p className="text-sm">
                  Executable totals for {numberLabel(result.quantity, 10)} {asset}
                </p>
                <Table scrollLabel={asset + " live quote totals"}>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Venue</TableHead>
                      <TableHead>Buy (USDT)</TableHead>
                      <TableHead>Sell (USDT)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    <TableRow>
                      <TableCell>HSKSwap</TableCell>
                      <TableCell>{numberLabel(result.dex_buy, 8)}</TableCell>
                      <TableCell>{numberLabel(result.dex_sell, 8)}</TableCell>
                    </TableRow>
                    <TableRow>
                      <TableCell>HashKey Global</TableCell>
                      <TableCell>{numberLabel(result.cex_buy, 8)}</TableCell>
                      <TableCell>{numberLabel(result.cex_sell, 8)}</TableCell>
                    </TableRow>
                  </TableBody>
                </Table>
                {result.block != null && (
                  <p className="text-xs text-muted-foreground">
                    HashKey Chain block {numberLabel(result.block, 0)}
                  </p>
                )}
                <BlockLink hash={result.block_hash} />
              </>
            ) : (
              <p className="text-sm">{result.reason ? label(result.reason) : "No executable quote available."}</p>
            )}
            {result.book_ms != null && (
              <p className="text-xs text-muted-foreground">Order book time {checkedAt(result.book_ms)}</p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
