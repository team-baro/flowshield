import { locale, t } from "@/i18n";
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

const KST_CLOCK = new Intl.DateTimeFormat(locale, {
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
  return t("dashboard.amountUnit", { value: numberLabel(value, digits, signed), unit })
}

function titleFor(target: EvidenceTarget | null) {
  if (!target) return t("dashboard.tradeEvidence")
  if (target.kind === "account") return t("dashboard.accountBalances", { policy: POLICY_LABELS[target.account.policy] ?? target.account.policy })
  return target.kind === "event"
    ? t("dashboard.eventId", { id: target.id })
    : t("dashboard.observationId", { id: target.id })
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
        {t("dashboard.rawData")}
      </summary>
      <pre className="max-h-56 overflow-auto border-t bg-muted/50 p-3 font-mono text-xs" tabIndex={0} aria-label={t("dashboard.rawJson")}>
        {JSON.stringify(data, null, 2)}
      </pre>
    </details>
  )
}

function AccountDetail({ account }: { account: Account }) {
  const balances = account.balances
  if (!balances) {
    return <p className="text-sm text-muted-foreground">{t("dashboard.openingBalances")}</p>
  }
  return (
    <DetailList entries={[
      [t("dashboard.hskSwapBase"), displayAmount(balances.dex_base, 8, "WHSK")],
      [t("dashboard.hskSwapQuote"), displayAmount(balances.dex_quote, 4, "USDT")],
      [t("dashboard.gateBase"), displayAmount(balances.cex_base, 8, "HSK")],
      [t("dashboard.gateQuote"), displayAmount(balances.cex_quote, 4, "USDT")],
      [t("dashboard.excessPnl"), displayAmount(account.excess_pnl, 6, "USDT", true)],
      [t("dashboard.signalRecheck"), account.pending ? t("dashboard.pending") : t("dashboard.noPending")],
    ]} />
  )
}

function EventDetail({ record, onTargetChange }: {
  record: LedgerEvent
  onTargetChange: EvidenceDialogProps["onTargetChange"]
}) {
  const observation = record.observation
  const entries: [string, ReactNode][] = [[t("dashboard.decision"), eventLabel(record)]]
  if (record.reason) entries.push([t("dashboard.reason"), humanReason(record.reason)])
  if (record.payload.bps != null) entries.push([t("dashboard.expectedReturn"), displayAmount(record.payload.bps, 2, t("dashboard.basisPointsUnit"), true)])
  if (record.payload.net != null) entries.push([
    record.kind === "PAIRED_FILL" ? t("dashboard.paperPnl") : t("dashboard.expectedNetPnl"),
    displayAmount(record.payload.net, 6, "USDT", true),
  ])
  if (record.account) entries.push([t("dashboard.account"), POLICY_LABELS[record.account.split("/")[1]] ?? record.account])
  entries.push([t("dashboard.configVersion"), record.version])

  return (
    <>
      <DetailList entries={entries} />
      {observation != null && (
        <Button type="button" variant="outline" size="sm" className="w-fit"
          onClick={() => onTargetChange({ kind: "observation", id: observation })}>
          {t("dashboard.viewObservation", { id: observation })} <ArrowRight aria-hidden="true" className="size-3.5" />
        </Button>
      )}
      <RawDetail data={record.payload} />
    </>
  )
}

function ObservationDetail({ record }: { record: ObservationRecord }) {
  const payload = record.payload
  const entries: [string, ReactNode][] = [
    [t("dashboard.receivedKst"), KST_CLOCK.format(record.recorded_ms)],
  ]
  if (payload.error) {
    entries.push([t("dashboard.rejectionReason"), humanReason(payload.error)])
  } else {
    entries.push(
      [t("dashboard.block"), payload.block],
      [t("dashboard.gateBookId"), payload.book_id],
      [t("dashboard.quoteSize"), displayAmount(payload.quantity, 8, "HSK")],
      [t("dashboard.hskSwapBuy"), displayAmount(payload.dex_buy, 6, "USDT")],
      [t("dashboard.hskSwapSell"), displayAmount(payload.dex_sell, 6, "USDT")],
      [t("dashboard.gateBuy"), displayAmount(payload.cex_buy, 6, "USDT")],
      [t("dashboard.gateSell"), displayAmount(payload.cex_sell, 6, "USDT")],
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
          setError(cause instanceof Error ? cause.message : t("dashboard.loadRecordError"))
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
        {t("dashboard.tryAgain")}
      </Button>
    </div>
  )
  if (!detail) return <p role="status" className="text-sm text-muted-foreground">{t("dashboard.loadingRecord")}</p>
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
            {target?.kind === "account" ? t("dashboard.accountBalanceDescription") : t("dashboard.evidenceDescription")}
          </DialogDescription>
        </DialogHeader>
        <DialogClose asChild>
          <Button type="button" variant="ghost" size="icon" className="absolute top-4 right-4" aria-label={t("actions.close")}>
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
