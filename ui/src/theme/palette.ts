/** Đọc màu từ token CSS (`tokens.css`) cho các thư viện vẽ bằng canvas/SVG, không khai báo màu lần hai. */

/**
 * Giá trị của một biến CSS trên `:root`.
 * @param name Tên token, không có `--`.
 * @param fallback Giá trị khi chạy ngoài trình duyệt (test).
 * @returns Chuỗi màu.
 */
export function token(name: string, fallback = "#808080"): string {
  if (typeof document === "undefined") {
    return fallback;
  }
  const value = getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
  return value || fallback;
}

/** Thứ tự màu biểu đồ cố định theo hệ thiết kế (viz-1 → viz-5). */
export const VIZ_TOKENS: readonly string[] = ["viz-1", "viz-2", "viz-3", "viz-4", "viz-5"];

/**
 * Màu mặc định cho bpmn-js: nền node, nét và nhãn.
 * @returns Cấu hình `bpmnRenderer`.
 */
export function bpmnColors(): {
  defaultFillColor: string;
  defaultStrokeColor: string;
  defaultLabelColor: string;
} {
  return {
    defaultFillColor: token("surface-container-high"),
    defaultStrokeColor: token("outline"),
    defaultLabelColor: token("on-surface"),
  };
}

/**
 * Theme ECharts tối, phẳng: nền trong suốt, chữ on-surface-variant, đường lưới outline-variant.
 * @returns Đối tượng theme cho `echarts.registerTheme`.
 */
export function chartTheme(): Record<string, unknown> {
  const text = token("on-surface-variant");
  const line = token("outline-variant");
  const axis = {
    axisLine: { lineStyle: { color: line } },
    axisTick: { lineStyle: { color: line } },
    axisLabel: { color: text },
    splitLine: { lineStyle: { color: line } },
    nameTextStyle: { color: text },
  };
  return {
    color: VIZ_TOKENS.map((name) => token(name)),
    backgroundColor: "transparent",
    textStyle: { color: text, fontFamily: token("font-sans", "sans-serif") },
    title: { textStyle: { color: token("on-surface") } },
    legend: { textStyle: { color: text } },
    tooltip: {
      backgroundColor: token("surface-bright"),
      borderWidth: 0,
      textStyle: { color: token("on-surface") },
    },
    // Nhãn ngoài cột mặc định có viền chữ sáng, trên nền tối thành nhòe; bỏ viền, dùng màu chữ chính.
    bar: { label: { color: token("on-surface"), textBorderWidth: 0 } },
    sankey: { label: { color: token("on-surface"), textBorderWidth: 0 } },
    categoryAxis: axis,
    valueAxis: axis,
    timeAxis: axis,
    logAxis: axis,
  };
}
