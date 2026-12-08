/** Gọi API (SPEC §4L: UI chỉ gọi API, không đọc DB). */

/** Người duyệt mô phỏng, gửi qua header `X-Actor` để ghi audit. */
export const ACTOR = "recruiter-demo";

/** Lỗi HTTP kèm thông điệp của server. */
export class ApiError extends Error {
  /** Mã HTTP. */
  readonly status: number;

  /**
   * @param status Mã HTTP.
   * @param message Thông điệp.
   */
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function parse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.text();
    throw new ApiError(response.status, body || response.statusText);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

/**
 * GET JSON.
 * @param path Đường dẫn API.
 * @returns Nội dung đã parse.
 */
export async function getJson<T>(path: string): Promise<T> {
  return parse<T>(await fetch(path, { headers: { "X-Actor": ACTOR } }));
}

/**
 * POST JSON.
 * @param path Đường dẫn API.
 * @param body Thân request.
 * @returns Nội dung đã parse (rỗng với 204).
 */
export async function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  return parse<T>(
    await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Actor": ACTOR },
      body: JSON.stringify(body),
    }),
  );
}
