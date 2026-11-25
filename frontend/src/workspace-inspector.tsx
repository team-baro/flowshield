"use client"

import { lazy, Suspense, useId, useState, type FormEvent } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"

import type { EvidenceTarget } from "./evidence-dialog"
import {
  eventLabel,
  MODE_LABELS,
  numberLabel,
  POLICY_LABELS,
  REASONS,
  STATUS_LABELS,
  timeLabel,
  type Account,
  type Cost,
  type Dashboard,
  type LedgerEvent,
  type Session,
} from "./types"

const MarketChart = lazy(async () => ({ default: (await import("./chart")).MarketChart }))

interface InspectorProps {
  dashboard: Dashboard
  events: LedgerEvent[]
  onEvidence?: (target: EvidenceTarget) => void
  onPrompt: (prompt: string) => void
}

const costs: Record<Cost, string> = { base: "Base costs", stress: "Stress costs" }

function accountLabel(account: Account) {
  const policy = POLICY_LABELS[account.policy] ?? account.policy
  return policy + " (" + numberLabel(account.threshold, 0, true) + " bps)"
}

function PositionsPanel({ accounts, selection, onSelect, onEvidence }: Pick<InspectorProps, "onEvidence"> & {
  accounts: Account[]
  selection: string | undefined
  onSelect: (id: string) => void
}) {
  const account = accounts.find(({ id }) => id === selection)
    ?? accounts.find(({ cost, threshold }) => cost === "base" && threshold === 0)
    ?? accounts[0]

  if (!account) return <p className="text-sm text-muted-foreground">No paper accounts yet.</p>

  const balances = account.balances
  const venues = balances && [
    { name: "HSKSwap", asset: "WHSK", amount: balances.dex_base, quote: balances.dex_quote },
    { name: "Gate", asset: "HSK", amount: balances.cex_base, quote: balances.cex_quote },
  ]

  return (
    <div className="grid min-w-0 gap-4">
      <Select value={account.id} onValueChange={onSelect}>
        <SelectTrigger className="w-full" aria-label="Paper account">
          <SelectValue>{costs[account.cost] + " / " + accountLabel(account)}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          {(Object.keys(costs) as Cost[]).map((cost) => (
            <SelectGroup key={cost}>
              <SelectLabel>{costs[cost]}</SelectLabel>
              {accounts.filter((item) => item.cost === cost).sort((a, b) => b.threshold - a.threshold).map((item) => (
                <SelectItem key={item.id} value={item.id}>{accountLabel(item)}</SelectItem>
              ))}
            </SelectGroup>
          ))}
        </SelectContent>
      </Select>

      <div className="grid gap-2">
        <span className="text-xs font-medium text-muted-foreground">Net paper P&amp;L</span>
        <div className="flex flex-wrap items-baseline gap-2">
          <output className="break-all font-mono text-2xl font-semibold tabular-nums">
            {numberLabel(balances ? account.net : null, 6, true)}
          </output>
          <span className="text-xs text-muted-foreground">USDT</span>
        </div>
        <span className="text-xs text-muted-foreground">{account.count} paired {account.count === 1 ? "fill" : "fills"}</span>
      </div>

      {venues ? (
        <dl className="divide-y rounded-md border">
          {venues.map(({ name, asset, amount, quote }) => (
            <div key={name} className="grid min-w-0 gap-1 px-3 py-2.5">
              <dt className="text-xs font-medium text-muted-foreground">{name}</dt>
              <dd className="flex min-w-0 flex-wrap justify-between gap-x-3 gap-y-1 font-mono text-xs tabular-nums">
                <span className="min-w-0 break-all">{numberLabel(amount, 8)} {asset}</span>
                <span className="min-w-0 break-all">{numberLabel(quote, 6)} USDT</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm text-muted-foreground">Paper balances appear after the first valid quote.</p>
      )}

      {onEvidence && venues && (
        <Button type="button" variant="outline" size="sm" className="justify-self-start"
          onClick={() => onEvidence({ kind: "account", account })}>
          Account details
        </Button>
      )}
    </div>
  )
}

function MarketPanel({ dashboard, events, onEvidence }: Omit<InspectorProps, "onPrompt">) {
  const recent = events
    .filter((event) => event.kind === "MARKET_OBSERVED" || event.kind === "MARKET_REJECTED" || event.kind === "PAIRED_FILL")
    .sort((a, b) => b.id - a.id)
    .slice(0, 4)

  return (
    <div className="grid min-w-0 gap-4">
      {onEvidence && (
        <Suspense fallback={<Skeleton className="h-52 w-full" aria-label="Loading net spread chart" />}>
          <MarketChart series={dashboard.series}
            onObservation={(id) => onEvidence({ kind: "observation", id })} />
        </Suspense>
      )}
      <div className="grid min-w-0 gap-2">
        <h3 className="text-sm font-medium">Recent market events</h3>
        {recent.length ? (
          <ul className="divide-y rounded-md border">
            {recent.map((event) => (
              <li key={event.id} className="flex min-w-0 flex-wrap items-center justify-between gap-1 px-3 py-2">
                <div className="min-w-0">
                  <p className="text-xs font-medium">{eventLabel(event)}</p>
                  {event.reason && <p className="break-words text-xs text-muted-foreground">{REASONS[event.reason] ?? event.reason}</p>}
                </div>
                {onEvidence && (
                  <Button type="button" variant="link" size="xs" className="ml-auto px-0"
                    onClick={() => onEvidence({ kind: "event", id: event.id })}>
                    Event #{event.id}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No market events yet.</p>
        )}
      </div>
    </div>
  )
}

interface SettingFieldProps {
  label: string
  value: string | number
  unit: "USDT" | "seconds"
  maximum?: number
  prompt: (value: string) => string
  onPrompt: InspectorProps["onPrompt"]
}

function SettingField({ label, value, unit, maximum, prompt, onPrompt }: SettingFieldProps) {
  const fieldId = useId()
  const [draft, setDraft] = useState(String(value))
  const [error, setError] = useState("")
  const numeric = Number(draft)

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!/^[0-9]+([.][0-9]+)?$/.test(draft) || !Number.isFinite(numeric)) {
      setError("Enter a number without scientific notation.")
      return
    }
    if (unit === "USDT" && numeric === 0) {
      setError("Enter an amount greater than zero.")
      return
    }
    setError("")
    onPrompt(prompt(draft))
  }

  return (
    <form onSubmit={submit} className="grid min-w-0 gap-1.5">
      <label htmlFor={fieldId} className="text-xs font-medium">{label} ({unit})</label>
      <div className="flex min-w-0 items-center gap-2">
        <Input id={fieldId} type="number" min={0} max={maximum} required
          step={unit === "seconds" ? 1 : "any"} value={draft}
          aria-invalid={error ? true : undefined} aria-describedby={error ? fieldId + "-error" : undefined}
          onChange={(event) => {setDraft(event.target.value); setError("")}}
          className="min-w-0 font-mono tabular-nums" />
        <Button type="submit" variant="outline" size="sm" disabled={!draft || numeric === Number(value)}
          aria-label={"Ask to change " + label.toLowerCase()}>
          Ask
        </Button>
      </div>
      {error && <p id={fieldId + "-error"} role="alert" className="text-xs text-muted-foreground">{error}</p>}
    </form>
  )
}

function ControlsPanel({ session, onPrompt }: Pick<InspectorProps, "onPrompt"> & { session: Session }) {
  return (
    <div className="grid min-w-0 gap-4">
      <p className="text-xs leading-relaxed text-muted-foreground">Ask in chat, then confirm the proposal to apply a change.</p>
      <SettingField label="Position size" value={session.notional} unit="USDT" maximum={250}
        prompt={(value) => "Set order size to " + value + " USDT"} onPrompt={onPrompt} />
      <SettingField label="Trade cooldown" value={session.trade_cooldown_seconds ?? 0} unit="seconds"
        prompt={(value) => "Set trade cooldown to " + value + " seconds"} onPrompt={onPrompt} />
      <SettingField label="Loss budget" value={session.max_loss} unit="USDT" maximum={2}
        prompt={(value) => "Set loss budget to " + value + " USDT"} onPrompt={onPrompt} />

      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 border-t pt-3">
        <div>
          <p className="text-xs font-medium">Target asset</p>
          <span className="text-xs text-muted-foreground">HSK {session.enabled ? "enabled" : "disabled"}</span>
        </div>
        <Button type="button" variant="outline" size="sm"
          onClick={() => onPrompt(session.enabled ? "Disable HSK" : "Enable HSK")}>
          Ask to {session.enabled ? "disable" : "enable"}
        </Button>
      </div>
    </div>
  )
}

export function WorkspaceInspector({ dashboard, events, onEvidence, onPrompt }: InspectorProps) {
  const [selection, setSelection] = useState<string>()
  const { session } = dashboard
  const latest = session.latest_market

  return (
    <section aria-label="Market workspace" className="grid min-w-0 gap-4">
      <header className="grid min-w-0 gap-1">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">HSK / USDT</h2>
          <Badge variant="outline">{MODE_LABELS[session.mode]}</Badge>
        </div>
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span>{STATUS_LABELS[session.status] ?? session.status}</span>
          <span className="font-mono tabular-nums">
            {session.last_ms ? timeLabel(session.last_ms) + " KST" : "Awaiting quotes"}
          </span>
        </div>
        {latest?.reason && (
          <p className="text-xs text-muted-foreground">Latest quote rejected: {REASONS[latest.reason] ?? latest.reason}</p>
        )}
      </header>

      <Tabs defaultValue="positions" className="min-w-0 gap-4">
        <TabsList variant="sliding" className="w-full" aria-label="Market workspace sections">
          <TabsTrigger value="positions" className="min-w-0 px-1 text-xs">Positions</TabsTrigger>
          <TabsTrigger value="market" className="min-w-0 px-1 text-xs">Market</TabsTrigger>
          <TabsTrigger value="controls" className="min-w-0 px-1 text-xs">Controls</TabsTrigger>
        </TabsList>
        <TabsContent value="positions" className="fs-tab-panel min-w-0">
          <PositionsPanel accounts={dashboard.accounts} selection={selection} onSelect={setSelection} onEvidence={onEvidence} />
        </TabsContent>
        <TabsContent value="market" className="fs-tab-panel min-w-0">
          <MarketPanel dashboard={dashboard} events={events} onEvidence={onEvidence} />
        </TabsContent>
        <TabsContent value="controls" className="fs-tab-panel min-w-0">
          <ControlsPanel key={session.version} session={session} onPrompt={onPrompt} />
        </TabsContent>
      </Tabs>
    </section>
  )
}
