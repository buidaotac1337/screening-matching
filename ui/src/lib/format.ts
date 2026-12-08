/** Định dạng số và thời gian cho UI tiếng Việt. */

const NUMBER = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

/**
 * Số có dấu phân cách, `–` nếu thiếu.
 * @param value Giá trị.
 * @returns Chuỗi.
 */
export function fmtNumber(value: number | null | undefined): string {
  return value === null || value === undefined || Number.isNaN(value) ? "–" : NUMBER.format(value);
}

/**
 * Điểm trong [0, 1] với 3 chữ số.
 * @param value Điểm.
 * @returns Chuỗi.
 */
export function fmtScore(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : value.toFixed(3);
}

/**
 * Mili giây, chuyển sang giây khi ≥ 1000.
 * @param ms Mili giây.
 * @returns Chuỗi.
 */
export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) {
    return "–";
  }
  return ms >= 1000 ? `${NUMBER.format(ms / 1000)} s` : `${NUMBER.format(ms)} ms`;
}

/**
 * Giờ mô phỏng dạng `dd/mm HH:MM`.
 * @param iso Thời điểm ISO-8601.
 * @returns Chuỗi.
 */
export function fmtSimTime(iso: string | null | undefined): string {
  if (!iso) {
    return "–";
  }
  const match = /^\d{4}-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(iso);
  return match ? `${match[2]}/${match[1]} ${match[3]}:${match[4]}` : iso;
}

/**
 * Thời lượng giây dạng `1 ngày 02:05`.
 * @param seconds Số giây.
 * @returns Chuỗi.
 */
export function fmtDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const days = Math.floor(total / 86_400);
  const hours = Math.floor((total % 86_400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const clock = `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
  return days > 0 ? `${days} ngày ${clock}` : clock;
}
