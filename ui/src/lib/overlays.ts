/** Chọn bộ đếm nào được vẽ lên sơ đồ BPMN đang hiển thị. */

/**
 * Chỉ giữ bộ đếm của các nút có trong sơ đồ hiện tại.
 *
 * Khi đổi process, bộ đếm của process cũ có thể tới trước hoặc sau XML mới. bpmn-js ném lỗi
 * "invalid element specified" nếu gắn overlay vào nút không tồn tại, và lỗi đó làm sập cả trang.
 * @param counts Mã nút → bộ đếm.
 * @param has Kiểm tra nút có trong sơ đồ không.
 * @returns Các cặp (mã nút, bộ đếm) vẽ được.
 */
export function drawableCounts<T>(
  counts: Record<string, T>,
  has: (nodeId: string) => boolean,
): [string, T][] {
  return Object.entries(counts).filter(([nodeId]) => has(nodeId));
}
