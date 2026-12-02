import { t } from "@/i18n";
import { useId, useMemo, useState } from "react";
import { ArrowUpRight, ChevronLeft, ChevronRight } from "lucide-react";
import { Line, LineChart, ReferenceDot, ReferenceLine, XAxis, YAxis } from "recharts";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";

import { numberLabel, type ChartPoint } from "./types";

const chartConfig = {
  bps: { label: t("dashboard.spreadUnit"), color: "var(--chart-1, var(--foreground))" },
} satisfies ChartConfig;

function plotData(points: ChartPoint[]) {
  return points.flatMap<{ observation: number; bps: number | null }>((point, index) => {
    const previous = points[index - 1];
    const sample = { observation: point.observation, bps: Number(point.bps) };
    if (previous && point.observation > previous.observation + 1) {
      return [{ observation: previous.observation + 1, bps: null }, sample];
    }
    return [sample];
  });
}

function spreadTicks(points: ChartPoint[]) {
  const values = points.map((point) => Number(point.bps));
  const low = Math.min(-1, ...values);
  const high = Math.max(1, ...values);
  const roughStep = (high - low) / 5;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const factor = [1, 2, 2.5, 5, 10].find((candidate) => candidate * magnitude >= roughStep) ?? 10;
  const step = factor * magnitude;
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  return Array.from({ length: last - first + 1 }, (_, index) => (first + index) * step);
}

export function MarketChart({ series, onObservation }: {
  series: ChartPoint[];
  onObservation: (observation: number) => void;
}) {
  const titleId = useId();
  const [selected, setSelected] = useState<number | null>(null);
  const data = useMemo(() => plotData(series), [series]);
  const bpsTicks = useMemo(() => spreadTicks(series), [series]);
  const latest = series.length - 1;
  const selection = series.findIndex((point) => point.observation === selected);
  const index = selection < 0 ? latest : selection;
  const point = series[index];
  const firstObservation = series[0]?.observation ?? 0;
  const lastObservation = series[latest]?.observation ?? firstObservation;
  const axisTicks = firstObservation === lastObservation ? [firstObservation] : [firstObservation, lastObservation];

  function choose(next: number) {
    setSelected(next === latest ? null : series[next].observation);
  }

  return (
    <Card aria-labelledby={titleId} className="min-w-0 gap-3 py-4 shadow-none sm:py-5">
      <CardHeader className="gap-1 px-4 sm:px-6">
        <CardTitle><h2 id={titleId}>{t("dashboard.spread")}</h2></CardTitle>
        <CardDescription>{t("dashboard.bestDirection")}</CardDescription>
      </CardHeader>
      <CardContent className="min-w-0 px-4 sm:px-6">
        <output aria-label={t("dashboard.selectedSpread")} className="flex items-baseline gap-2 text-muted-foreground">
          <span className="font-mono text-3xl font-semibold tabular-nums tracking-tight text-foreground">
            {numberLabel(point?.bps, 2, true)}
          </span>
          <span className="text-xs">{t("dashboard.basisPointsUnit")}</span>
        </output>

        {point ? (
          <ChartContainer config={chartConfig} className="mt-2 aspect-auto h-48 min-w-0 w-full sm:h-52">
            <LineChart
              accessibilityLayer
              data={data}
              margin={{ top: 8, right: 22, bottom: 0, left: -8 }}
              onClick={({ activeLabel }) => {
                const next = series.findIndex(({ observation }) => observation === Number(activeLabel));
                if (next >= 0) choose(next);
              }}
            >
              <XAxis
                type="number"
                dataKey="observation"
                domain={firstObservation === lastObservation
                  ? [firstObservation - 1, lastObservation + 1] : [firstObservation, lastObservation]}
                ticks={axisTicks}
                interval={0}
                tickLine={false}
                axisLine={false}
                tickMargin={8}
                tickFormatter={(value) => "#" + value}
              />
              <YAxis
                domain={[bpsTicks[0], bpsTicks[bpsTicks.length - 1]]}
                ticks={bpsTicks}
                interval={0}
                tickLine={false}
                axisLine={false}
                tickMargin={6}
                width={52}
                tickFormatter={(value) => numberLabel(value, 1, true)}
              />
              <ReferenceLine y={0} stroke="var(--muted-foreground)" strokeDasharray="4 4" strokeOpacity={0.5} />
              <ChartTooltip
                cursor={false}
                content={<ChartTooltipContent labelFormatter={(value) => t("dashboard.observationId", { id: String(value) })} />}
              />
              <Line
                dataKey="bps"
                type="linear"
                stroke="var(--color-bps)"
                strokeWidth={2}
                isAnimationActive={false}
                connectNulls={false}
                dot={{ r: 1.75, fill: "var(--color-bps)", strokeWidth: 0 }}
                activeDot={{ r: 4 }}
              />
              <ReferenceDot
                key={point.observation}
                className="fs-observation-marker"
                x={point.observation}
                y={Number(point.bps)}
                r={4}
                fill="var(--color-bps)"
                stroke="var(--card)"
                strokeWidth={1}
                ifOverflow="visible"
              />
            </LineChart>
          </ChartContainer>
        ) : (
          <p className="grid h-48 place-items-center text-center text-sm text-muted-foreground sm:h-52">
            {t("dashboard.noQuotes")}
          </p>
        )}
      </CardContent>
      <CardFooter className="flex-wrap justify-between gap-2 px-4 sm:px-6">
        <p className="text-xs text-muted-foreground">{t("dashboard.breakEven")}</p>
        {point && (
          <div className="flex flex-wrap items-center gap-1">
            <Button
              type="button" variant="ghost" size="icon-sm" aria-label={t("dashboard.previousObservation")}
              disabled={index === 0} onClick={() => choose(index - 1)}
            >
              <ChevronLeft />
            </Button>
            <Button
              type="button" variant="ghost" size="icon-sm" aria-label={t("dashboard.nextObservation")}
              disabled={index === latest} onClick={() => choose(index + 1)}
            >
              <ChevronRight />
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={() => onObservation(point.observation)}>
              {t("dashboard.observationId", { id: point.observation })} <ArrowUpRight aria-hidden="true" />
            </Button>
          </div>
        )}
      </CardFooter>
    </Card>
  );
}
