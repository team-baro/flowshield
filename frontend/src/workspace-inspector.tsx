"use client"

import { t } from "@/i18n";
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

const costs: Record<Cost, string> = { base: t("workspace.cost.base"), stress: t("workspace.cost.stress") }

function accountLabel(account: Account) {
  const policy = POLICY_LABELS[account.policy] ?? account.policy
  return t("workspace.position.accountThreshold", { policy, threshold: numberLabel(account.threshold, 0, true) })
}

function PositionsPanel({ accounts, selection, onSelect, onEvidence }: Pick<InspectorProps, "onEvidence"> & {
  accounts: Account[]
  selection: string | undefined
  onSelect: (id: string) => void
}) {
  const account = accounts.find(({ id }) => id === selection)
    ?? accounts.find(({ cost, threshold }) => cost === "base" && threshold === 0)
    ?? accounts[0]

  if (!account) return <p className="text-sm text-muted-foreground">{t("workspace.position.empty")}</p>

  const balances = account.balances
  const venues = balances && [
    { name: t("workspace.venue.hskSwap"), asset: "WHSK", amount: balances.dex_base, quote: balances.dex_quote },
    { name: t("workspace.venue.gate"), asset: "HSK", amount: balances.cex_base, quote: balances.cex_quote },
  ]

  return (
    <div className="grid min-w-0 gap-4">
      <Select value={account.id} onValueChange={onSelect}>
        <SelectTrigger className="w-full" aria-label={t("workspace.position.account")}>
          <SelectValue>{t("workspace.position.costPolicy", { cost: costs[account.cost], policy: accountLabel(account) })}</SelectValue>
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
        <span className="text-xs font-medium text-muted-foreground">{t("workspace.position.net")}</span>
        <div className="flex flex-wrap items-baseline gap-2">
          <output className="break-all font-mono text-2xl font-semibold tabular-nums">
            {numberLabel(balances ? account.net : null, 6, true)}
          </output>
          <span className="text-xs text-muted-foreground">{t("workspace.unit.usdt")}</span>
        </div>
        <span className="text-xs text-muted-foreground">{t(account.count === 1 ? "workspace.position.pairedFill" : "workspace.position.pairedFills", { count: account.count })}</span>
      </div>

      {venues ? (
        <dl className="divide-y rounded-md border">
          {venues.map(({ name, asset, amount, quote }) => (
            <div key={name} className="grid min-w-0 gap-1 px-3 py-2.5">
              <dt className="text-xs font-medium text-muted-foreground">{name}</dt>
              <dd className="flex min-w-0 flex-wrap justify-between gap-x-3 gap-y-1 font-mono text-xs tabular-nums">
                <span className="min-w-0 break-all">{t("workspace.unit.assetValue", { value: numberLabel(amount, 8), asset })}</span>
                <span className="min-w-0 break-all">{t("workspace.unit.usdtValue", { value: numberLabel(quote, 6) })}</span>
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm text-muted-foreground">{t("workspace.position.noBalances")}</p>
      )}

      {onEvidence && venues && (
        <Button type="button" variant="outline" size="sm" className="justify-self-start"
          onClick={() => onEvidence({ kind: "account", account })}>
          {t("workspace.position.details")}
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
        <Suspense fallback={<Skeleton className="h-52 w-full" aria-label={t("workspace.market.loadingChart")} />}>
          <MarketChart series={dashboard.series}
            onObservation={(id) => onEvidence({ kind: "observation", id })} />
        </Suspense>
      )}
      <div className="grid min-w-0 gap-2">
        <h3 className="text-sm font-medium">{t("workspace.market.recent")}</h3>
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
                    {t("workspace.market.eventId", { id: event.id })}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">{t("workspace.market.empty")}</p>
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
      setError(t("workspace.settings.enterNumber"))
      return
    }
    if (unit === "USDT" && numeric === 0) {
      setError(t("workspace.settings.aboveZero"))
      return
    }
    setError("")
    onPrompt(prompt(draft))
  }

  return (
    <form onSubmit={submit} className="grid min-w-0 gap-1.5">
      <label htmlFor={fieldId} className="text-xs font-medium">{t("workspace.settings.fieldLabel", { label, unit: unit === "seconds" ? t("workspace.unit.seconds") : t("workspace.unit.usdt") })}</label>
      <div className="flex min-w-0 items-center gap-2">
        <Input id={fieldId} type="number" min={0} max={maximum} required
          step={unit === "seconds" ? 1 : "any"} value={draft}
          aria-invalid={error ? true : undefined} aria-describedby={error ? fieldId + "-error" : undefined}
          onChange={(event) => {setDraft(event.target.value); setError("")}}
          className="min-w-0 font-mono tabular-nums" />
        <Button type="submit" variant="outline" size="sm" disabled={!draft || numeric === Number(value)}
          aria-label={t("workspace.settings.askChange", { label: label.toLowerCase() })}>
          {t("workspace.settings.ask")}
        </Button>
      </div>
      {error && <p id={fieldId + "-error"} role="alert" className="text-xs text-muted-foreground">{error}</p>}
    </form>
  )
}

function ControlsPanel({ session, onPrompt }: Pick<InspectorProps, "onPrompt"> & { session: Session }) {
  return (
    <div className="grid min-w-0 gap-4">
      <p className="text-xs leading-relaxed text-muted-foreground">{t("workspace.settings.hint")}</p>
      <SettingField label={t("workspace.settings.size")} value={session.notional} unit="USDT" maximum={250}
        prompt={(value) => t("workspace.settings.sizePrompt", { value })} onPrompt={onPrompt} />
      <SettingField label={t("workspace.settings.cooldown")} value={session.trade_cooldown_seconds ?? 0} unit="seconds"
        prompt={(value) => t("workspace.settings.cooldownPrompt", { value })} onPrompt={onPrompt} />
      <SettingField label={t("workspace.settings.budget")} value={session.max_loss} unit="USDT" maximum={2}
        prompt={(value) => t("workspace.settings.budgetPrompt", { value })} onPrompt={onPrompt} />

      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 border-t pt-3">
        <div>
          <p className="text-xs font-medium">{t("workspace.settings.target")}</p>
          <span className="text-xs text-muted-foreground">{session.enabled ? t("workspace.settings.hskEnabled") : t("workspace.settings.hskDisabled")}</span>
        </div>
        <Button type="button" variant="outline" size="sm"
          onClick={() => onPrompt(session.enabled ? t("workspace.settings.disablePrompt") : t("workspace.settings.enablePrompt"))}>
          {session.enabled ? t("workspace.settings.askDisable") : t("workspace.settings.askEnable")}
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
    <section aria-label={t("workspace.market.workspace")} className="grid min-w-0 gap-4">
      <header className="grid min-w-0 gap-1">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">{t("workspace.market.pair")}</h2>
          <Badge variant="outline">{MODE_LABELS[session.mode]}</Badge>
        </div>
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1 text-xs text-muted-foreground">
          <span>{STATUS_LABELS[session.status] ?? session.status}</span>
          <span className="font-mono tabular-nums">
            {session.last_ms ? t("workspace.unit.timeKst", { time: timeLabel(session.last_ms) }) : t("workspace.market.waiting")}
          </span>
        </div>
        {latest?.reason && (
          <p className="text-xs text-muted-foreground">{t("workspace.market.rejected", { reason: REASONS[latest.reason] ?? latest.reason })}</p>
        )}
      </header>

      <Tabs defaultValue="positions" className="min-w-0 gap-4">
        <TabsList variant="sliding" className="w-full" aria-label={t("workspace.market.sections")}>
          <TabsTrigger value="positions" className="min-w-0 px-1 text-xs">{t("workspace.tab.positions")}</TabsTrigger>
          <TabsTrigger value="market" className="min-w-0 px-1 text-xs">{t("workspace.tab.market")}</TabsTrigger>
          <TabsTrigger value="controls" className="min-w-0 px-1 text-xs">{t("workspace.tab.controls")}</TabsTrigger>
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
