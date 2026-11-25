import { ArrowRight, X } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"

import { Button } from "./components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "./components/ui/dialog"
import {
  eventLabel,
  fetchJson,
  numberLabel,
  POLICY_LABELS,
  REASONS,
  sessionPath,
  type Account,
  type LedgerEvent,
  type ObservationRecord,
} from "./types"

type RemoteTarget = { kind: "event" | "observation"; id: number }

export type EvidenceTarget = RemoteTarget | { kind: "account"; account: Account }

interface EvidenceDialogProps {
  sessionId: string
  target: EvidenceTarget | null
  onTargetChange: (target: EvidenceTarget | null) => void
}

type Detail = { kind: "event"; record: LedgerEvent } | { kind: "observation"; record: ObservationRecord }

const KST_CLOCK = new Intl.DateTimeFormat("en-US", {
  timeZone: "Asia/Seoul",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
})

function humanReason(code: string) {
  return REASONS[code] ?? code
}

function displayAmount(value: unknown, digits: number, unit: string, signed = false) {
  if ((typeof value !== "string" && typeof value !== "number") || !Number.isFinite(Number(value))) return "—"
  return numberLabel(value, digits, signed) + " " + unit
}

function titleFor(target: EvidenceTarget | null) {
  if (!target) return "Trade evidence"
  if (target.kind === "account") return (POLICY_LABELS[target.account.policy] ?? target.account.policy) + " balances"
  return (target.kind === "event" ? "Event #" : "Observation #") + target.id
}

function DetailList({ entries }: { entries: [string, ReactNode][] }) {
  return (
    <dl className="divide-y rounded-md border">
      {entries.map(([label, value]) => (
        <div key={label} className="grid grid-cols-[minmax(6rem,1fr)_minmax(0,1.3fr)] gap-3 px-3 py-2.5">
          <dt className="self-center text-xs text-muted-foreground">{label}</dt>
          <dd className="min-w-0 break-words text-right text-sm font-medium tabular-nums">{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  )
}

function RawDetail({ data }: { data: unknown }) {
  if (data === null || data === undefined) return null
  return (
    <details className="rounded-md border">
      <summary className="cursor-pointer rounded-md px-3 py-2.5 text-sm font-medium">
        Raw data
      </summary>
      <pre className="max-h-56 overflow-auto border-t bg-muted/50 p-3 font-mono text-xs" tabIndex={0} aria-label="Raw JSON">
        {JSON.stringify(data, null, 2)}
      </pre>
    </details>
  )
}

function AccountDetail({ account }: { account: Account }) {
  const balances = account.balances
  if (!balances) {
    return <p className="text-sm text-muted-foreground">Opening balances will appear after the first valid quote.</p>
  }
  return (
    <DetailList entries={[
      ["HSKSwap WHSK", displayAmount(balances.dex_base, 8, "WHSK")],
      ["HSKSwap USDT", displayAmount(balances.dex_quote, 4, "USDT")],
      ["Gate HSK", displayAmount(balances.cex_base, 8, "HSK")],
      ["Gate USDT", displayAmount(balances.cex_quote, 4, "USDT")],
      ["Excess PnL", displayAmount(account.excess_pnl, 6, "USDT", true)],
      ["Signal recheck", account.pending ? "Pending" : "No pending signal"],
    ]} />
  )
}

function EventDetail({ record, onTargetChange }: {
  record: LedgerEvent
  onTargetChange: EvidenceDialogProps["onTargetChange"]
}) {
  const observation = record.observation
  const entries: [string, ReactNode][] = [["Decision", eventLabel(record)]]
  if (record.reason) entries.push(["Reason", humanReason(record.reason)])
  if (record.payload.bps != null) entries.push(["Expected net return", displayAmount(record.payload.bps, 2, "bps", true)])
  if (record.payload.net != null) entries.push([
    record.kind === "PAIRED_FILL" ? "Paper PnL" : "Expected net PnL",
    displayAmount(record.payload.net, 6, "USDT", true),
  ])
  if (record.account) entries.push(["Account", POLICY_LABELS[record.account.split("/")[1]] ?? record.account])
  entries.push(["Config version", record.version])

  return (
    <>
      <DetailList entries={entries} />
      {observation != null && (
        <Button type="button" variant="outline" size="sm" className="w-fit"
          onClick={() => onTargetChange({ kind: "observation", id: observation })}>
          View observation #{observation} <ArrowRight aria-hidden="true" className="size-3.5" />
        </Button>
      )}
      <RawDetail data={record.payload} />
    </>
  )
}

function ObservationDetail({ record }: { record: ObservationRecord }) {
  const payload = record.payload
  const entries: [string, ReactNode][] = [
    ["Received (KST)", KST_CLOCK.format(record.recorded_ms)],
  ]
  if (payload.error) {
    entries.push(["Rejection reason", humanReason(payload.error)])
  } else {
    entries.push(
      ["Block", payload.block],
      ["Gate order book ID", payload.book_id],
      ["Quote size", displayAmount(payload.quantity, 8, "HSK")],
      ["HSKSwap buy", displayAmount(payload.dex_buy, 6, "USDT")],
      ["HSKSwap sell", displayAmount(payload.dex_sell, 6, "USDT")],
      ["Gate buy", displayAmount(payload.cex_buy, 6, "USDT")],
      ["Gate sell", displayAmount(payload.cex_sell, 6, "USDT")],
    )
  }
  return (
    <>
      <DetailList entries={entries} />
      <RawDetail data={payload.raw} />
    </>
  )
}

function RemoteEvidence({
  target,
  sessionId,
  onTargetChange,
}: {
  target: RemoteTarget
  sessionId: string
  onTargetChange: EvidenceDialogProps["onTargetChange"]
}) {
  const [detail, setDetail] = useState<Detail>()
  const [error, setError] = useState("")
  const [attempt, setAttempt] = useState(0)
  const { kind, id } = target

  useEffect(() => {
    const request = new AbortController()
    const base = sessionPath(sessionId)
    const fetchDetail = async (): Promise<Detail> => kind === "event"
      ? { kind, record: await fetchJson<LedgerEvent>(base + "/events/" + id, { signal: request.signal }) }
      : { kind, record: await fetchJson<ObservationRecord>(base + "/observations/" + id, { signal: request.signal }) }

    void fetchDetail()
      .then((value) => { if (!request.signal.aborted) setDetail(value) })
      .catch((cause: unknown) => {
        if (!request.signal.aborted)
          setError(cause instanceof Error ? cause.message : "Could not load the record.")
      })
    return () => request.abort()
  }, [attempt, id, kind, sessionId])

  if (error) return (
    <div className="space-y-3">
      <p role="alert" className="text-sm font-medium">{error}</p>
      <Button type="button" variant="outline" size="sm" onClick={() => {
        setError("")
        setAttempt((value) => value + 1)
      }}>
        Try again
      </Button>
    </div>
  )
  if (!detail) return <p role="status" className="text-sm text-muted-foreground">Loading record…</p>
  if (detail.kind === "event") return <EventDetail record={detail.record} onTargetChange={onTargetChange} />
  return <ObservationDetail record={detail.record} />
}

export function EvidenceDialog({ sessionId, target, onTargetChange }: EvidenceDialogProps) {
  const opener = useRef<HTMLElement | null>(null)

  return (
    <Dialog open={target !== null} onOpenChange={(open) => { if (!open) onTargetChange(null) }}>
      <DialogContent
        className="max-h-[calc(100dvh-2rem)] gap-4 overflow-y-auto sm:max-w-[30rem]"
        showCloseButton={false}
        onOpenAutoFocus={() => {
          opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
        }}
        onCloseAutoFocus={(event) => {
          if (opener.current?.isConnected) {
            event.preventDefault()
            opener.current.focus()
          }
          opener.current = null
        }}
      >
        <DialogHeader className="pr-8 text-left">
          <DialogTitle>{titleFor(target)}</DialogTitle>
          <DialogDescription className="sr-only">
            {target?.kind === "account" ? "Paper account balances by exchange." : "Evidence recorded during this paper session."}
          </DialogDescription>
        </DialogHeader>
        <DialogClose asChild>
          <Button type="button" variant="ghost" size="icon" className="absolute top-4 right-4" aria-label="Close">
            <X aria-hidden="true" className="size-4" />
          </Button>
        </DialogClose>
        {target?.kind === "account" && <AccountDetail account={target.account} />}
        {target !== null && target.kind !== "account" && (
          <RemoteEvidence key={sessionId + "/" + target.kind + "/" + target.id}
            sessionId={sessionId} target={target} onTargetChange={onTargetChange} />
        )}
      </DialogContent>
    </Dialog>
  )
}
