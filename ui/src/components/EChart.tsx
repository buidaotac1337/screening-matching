/** Khung ECharts dùng chung: khởi tạo, cập nhật option, co giãn theo khung. */

import type { EChartsOption } from "echarts";
import * as echarts from "echarts";
import { type ReactNode, useEffect, useRef } from "react";

/**
 * Biểu đồ ECharts.
 * @param props `option` và chiều cao (px).
 * @returns Phần tử.
 */
export function EChart(props: { option: EChartsOption; height?: number }): ReactNode {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  useEffect(() => {
    if (!ref.current) {
      return;
    }
    const instance = echarts.init(ref.current);
    chart.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);
  useEffect(() => {
    chart.current?.setOption(props.option, { notMerge: true });
  }, [props.option]);
  return <div ref={ref} style={{ width: "100%", height: props.height ?? 280 }} />;
}
