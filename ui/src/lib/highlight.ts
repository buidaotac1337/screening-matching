/** Tô evidence ngược lại trong text sau parse (màn "Theo dấu một CV"). */

/** Một đoạn text, có hoặc không được tô. */
export interface Segment {
  text: string;
  mark: boolean;
}

/**
 * Khoảng [start, end) của mọi lần xuất hiện các cụm (không phân biệt hoa thường), đã gộp chồng lấn.
 * @param text Text gốc.
 * @param terms Cụm cần tìm.
 * @returns Các khoảng tăng dần, không chồng lấn.
 */
export function findRanges(text: string, terms: readonly string[]): [number, number][] {
  const lower = text.toLocaleLowerCase("vi");
  const ranges: [number, number][] = [];
  for (const term of new Set(terms.map((t) => t.trim()).filter((t) => t.length > 0))) {
    const needle = term.toLocaleLowerCase("vi");
    for (let at = lower.indexOf(needle); at >= 0; at = lower.indexOf(needle, at + needle.length)) {
      ranges.push([at, at + needle.length]);
    }
  }
  ranges.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: [number, number][] = [];
  for (const [start, end] of ranges) {
    const last = merged.at(-1);
    if (last && start <= last[1]) {
      last[1] = Math.max(last[1], end);
    } else {
      merged.push([start, end]);
    }
  }
  return merged;
}

/**
 * Cắt text thành các đoạn tô/không tô.
 * @param text Text gốc.
 * @param terms Cụm cần tô.
 * @returns Các đoạn theo thứ tự, ghép lại đúng bằng `text`.
 */
export function segments(text: string, terms: readonly string[]): Segment[] {
  const out: Segment[] = [];
  let cursor = 0;
  for (const [start, end] of findRanges(text, terms)) {
    if (start > cursor) {
      out.push({ text: text.slice(cursor, start), mark: false });
    }
    out.push({ text: text.slice(start, end), mark: true });
    cursor = end;
  }
  if (cursor < text.length) {
    out.push({ text: text.slice(cursor), mark: false });
  }
  return out;
}
