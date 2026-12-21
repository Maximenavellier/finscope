"use client";

import { useEffect, useRef } from "react";
import type { ECharts, EChartsOption } from "echarts";
import { cn } from "@/lib/utils";

let echartsCorePromise: Promise<typeof import("echarts/core")> | null = null;

function loadEChartsCore() {
  if (!echartsCorePromise) {
    echartsCorePromise = Promise.all([
      import("echarts/core"),
      import("echarts/charts"),
      import("echarts/components"),
      import("echarts/renderers"),
    ]).then(([core, charts, components, renderers]) => {
      core.use([
        charts.LineChart,
        charts.BarChart,
        charts.PieChart,
        charts.RadarChart,
        charts.ScatterChart,
        components.GridComponent,
        components.TooltipComponent,
        components.LegendComponent,
        components.DataZoomComponent,
        components.MarkLineComponent,
        components.MarkPointComponent,
        components.RadarComponent,
        components.AxisPointerComponent,
        components.TitleComponent,
        renderers.CanvasRenderer,
      ]);
      return core;
    });
  }
  return echartsCorePromise;
}

interface EChartProps {
  option: EChartsOption;
  className?: string;
  style?: React.CSSProperties;
  onInstanceReady?: (instance: ECharts | null) => void;
  onEvents?: Record<string, (params: unknown) => void>;
}

export function EChart({
  option,
  className,
  style,
  onInstanceReady,
  onEvents,
}: EChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<ECharts | null>(null);
  const optionRef = useRef(option);
  const onInstanceReadyRef = useRef(onInstanceReady);
  const onEventsRef = useRef(onEvents);

  useEffect(() => {
    optionRef.current = option;
  }, [option]);

  useEffect(() => {
    onInstanceReadyRef.current = onInstanceReady;
  }, [onInstanceReady]);

  useEffect(() => {
    onEventsRef.current = onEvents;
  }, [onEvents]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    let cancelled = false;
    let observer: ResizeObserver | null = null;
    let boundEvents: [string, (params: unknown) => void][] = [];

    loadEChartsCore().then((core) => {
      if (cancelled || !containerRef.current) return;
      const chart = core.init(el) as unknown as ECharts;
      instanceRef.current = chart;
      onInstanceReadyRef.current?.(chart);
      chart.setOption(optionRef.current, { notMerge: true, lazyUpdate: true });

      if (onEventsRef.current) {
        boundEvents = Object.entries(onEventsRef.current);
        for (const [evt, handler] of boundEvents) {
          chart.on(evt, handler as never);
        }
      }

      observer = new ResizeObserver(() => {
        if (instanceRef.current && !instanceRef.current.isDisposed()) {
          instanceRef.current.resize();
        }
      });
      observer.observe(el);
    });

    return () => {
      cancelled = true;
      observer?.disconnect();
      const chart = instanceRef.current;
      onInstanceReadyRef.current?.(null);
      if (chart && !chart.isDisposed()) {
        for (const [evt, handler] of boundEvents) {
          chart.off(evt, handler as never);
        }
        chart.dispose();
      }
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || chart.isDisposed()) return;
    chart.setOption(option, { notMerge: true, lazyUpdate: true });
  }, [option]);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || chart.isDisposed() || !onEvents) return;
    const entries = Object.entries(onEvents);
    for (const [evt, handler] of entries) {
      chart.on(evt, handler as never);
    }
    return () => {
      if (chart.isDisposed()) return;
      for (const [evt, handler] of entries) {
        chart.off(evt, handler as never);
      }
    };
  }, [onEvents]);

  return <div ref={containerRef} className={cn("w-full h-72", className)} style={style} />;
}
