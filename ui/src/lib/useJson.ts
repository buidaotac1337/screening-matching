/** Hook tải JSON từ API, tải lại khi `key` đổi. */

import { useCallback, useEffect, useState } from "react";
import { getJson } from "../api/client";

/** Kết quả tải. */
export interface JsonState<T> {
  data: T | null;
  error: string | null;
  reload: () => void;
}

/**
 * Tải `path` (bỏ qua khi `path` là `null`), giữ dữ liệu cũ trong lúc tải lại.
 * @param path Đường dẫn API.
 * @param key Giá trị bất kỳ; đổi thì tải lại (ví dụ phiên bản sự kiện SSE).
 * @returns Dữ liệu, lỗi và hàm tải lại.
 */
export function useJson<T>(path: string | null, key: unknown = 0): JsonState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: key và nonce chỉ dùng để kích hoạt tải lại
  useEffect(() => {
    if (path === null) {
      setData(null);
      return;
    }
    let alive = true;
    getJson<T>(path)
      .then((value) => {
        if (alive) {
          setData(value);
          setError(null);
        }
      })
      .catch((reason: unknown) => {
        if (alive) {
          setError(reason instanceof Error ? reason.message : String(reason));
        }
      });
    return () => {
      alive = false;
    };
  }, [path, key, nonce]);
  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, reload };
}
