/** Hook tải nội dung text (XML BPMN). */

import { useEffect, useState } from "react";

/**
 * Tải text của `path` một lần mỗi khi đường dẫn đổi.
 * @param path Đường dẫn API.
 * @returns Nội dung, `null` khi đang tải hoặc lỗi.
 */
export function useText(path: string): string | null {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    setText(null);
    fetch(path)
      .then((response) => (response.ok ? response.text() : null))
      .then((value) => {
        if (alive) {
          setText(value);
        }
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [path]);
  return text;
}
