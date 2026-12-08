/** Dữ liệu Sankey CV → JD cho màn "Phân bổ M–N". */

import type { Pair } from "../api/types";

/** Nút Sankey. */
export interface SankeyNode {
  name: string;
  depth: number;
}

/** Cạnh Sankey. */
export interface SankeyLink {
  source: string;
  target: string;
  value: number;
}

/**
 * Nút và cạnh từ các cặp phân bổ; JD nhiều ứng viên nhất xếp trước.
 * @param pairs Cặp (CV, JD, điểm).
 * @param maxJds Giới hạn số JD hiển thị để biểu đồ còn đọc được.
 * @returns Nút (CV ở cột 0, JD ở cột 1) và cạnh, giá trị cạnh là điểm.
 */
export function sankeyData(
  pairs: readonly Pair[],
  maxJds = 12,
): { nodes: SankeyNode[]; links: SankeyLink[] } {
  const perJd = new Map<string, number>();
  for (const pair of pairs) {
    perJd.set(pair.jd_id, (perJd.get(pair.jd_id) ?? 0) + 1);
  }
  const kept = new Set(
    [...perJd.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, maxJds)
      .map(([jd]) => jd),
  );
  const shown = pairs.filter((pair) => kept.has(pair.jd_id));
  const cvs = [...new Set(shown.map((pair) => pair.cv_id))].sort();
  const jds = [...kept].sort();
  return {
    nodes: [...cvs.map((name) => ({ name, depth: 0 })), ...jds.map((name) => ({ name, depth: 1 }))],
    links: shown.map((pair) => ({
      source: pair.cv_id,
      target: pair.jd_id,
      value: Math.max(pair.score, 0.001),
    })),
  };
}

/**
 * Tổng điểm của các cặp.
 * @param pairs Cặp.
 * @returns Tổng điểm.
 */
export function totalScore(pairs: readonly Pair[]): number {
  return pairs.reduce((sum, pair) => sum + pair.score, 0);
}
