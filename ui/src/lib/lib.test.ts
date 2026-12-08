import { describe, expect, it } from "vitest";
import { fmtDuration, fmtMs, fmtScore, fmtSimTime } from "./format";
import { findRanges, segments } from "./highlight";
import { drawableCounts } from "./overlays";
import { sankeyData, totalScore } from "./sankey";

describe("highlight", () => {
  it("gộp các khoảng chồng lấn và không phân biệt hoa thường", () => {
    expect(findRanges("Docker và docker-compose", ["docker", "Docker-Compose"])).toEqual([
      [0, 6],
      [10, 24],
    ]);
  });

  it("ghép các đoạn lại đúng bằng text gốc", () => {
    const text = "Kinh nghiệm Go, Git và GitHub Actions";
    const parts = segments(text, ["Git", "GitHub Actions", "Go"]);
    expect(parts.map((part) => part.text).join("")).toBe(text);
    expect(parts.filter((part) => part.mark).map((part) => part.text)).toEqual([
      "Go",
      "Git",
      "GitHub Actions",
    ]);
  });

  it("bỏ qua cụm rỗng", () => {
    expect(segments("abc", ["", "  "])).toEqual([{ text: "abc", mark: false }]);
  });
});

describe("sankey", () => {
  const pairs = [
    { cv_id: "cv-2", jd_id: "jd-a", score: 0.9 },
    { cv_id: "cv-1", jd_id: "jd-a", score: 0.8 },
    { cv_id: "cv-1", jd_id: "jd-b", score: 0 },
  ];

  it("CV ở cột trái, JD ở cột phải, cạnh có giá trị dương", () => {
    const data = sankeyData(pairs);
    expect(data.nodes).toEqual([
      { name: "cv-1", depth: 0 },
      { name: "cv-2", depth: 0 },
      { name: "jd-a", depth: 1 },
      { name: "jd-b", depth: 1 },
    ]);
    expect(data.links.every((link) => link.value > 0)).toBe(true);
  });

  it("giới hạn số JD, giữ JD nhiều ứng viên nhất", () => {
    const data = sankeyData(pairs, 1);
    expect(data.nodes.filter((node) => node.depth === 1).map((node) => node.name)).toEqual([
      "jd-a",
    ]);
    expect(data.links).toHaveLength(2);
  });

  it("tính tổng điểm", () => {
    expect(totalScore(pairs)).toBeCloseTo(1.7);
  });
});

describe("format", () => {
  it("định dạng thời gian và điểm", () => {
    expect(fmtMs(1500)).toBe("1,5 s");
    expect(fmtMs(null)).toBe("–");
    expect(fmtScore(0.12345)).toBe("0.123");
    expect(fmtSimTime("2026-12-01T08:05:00+07:00")).toBe("01/12 08:05");
    expect(fmtDuration(90_061)).toBe("1 ngày 01:01");
  });
});

describe("overlays", () => {
  it("bỏ bộ đếm của nút không có trong sơ đồ đang hiển thị", () => {
    const counts = { extract: { locked: 1 }, solve_mn: { pending: 2 } };
    const nodes = new Set(["extract", "match"]);
    expect(drawableCounts(counts, (id) => nodes.has(id))).toEqual([["extract", { locked: 1 }]]);
  });
});
