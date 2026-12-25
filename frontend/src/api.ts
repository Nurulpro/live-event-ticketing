import { noteServerTime } from "./time";
import type { Violation } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly violations: Violation[] = [],
    readonly taken: string[] = [],
  ) {
    super(message);
  }
}

/** No answer at all: the request may or may not have reached the server. */
export class NetworkError extends Error {
  constructor() {
    super("We could not reach the server. Check your connection and try again.");
  }
}

function csrfToken(): string {
  return /(?:^|; )csrftoken=([^;]*)/.exec(document.cookie)?.[1] ?? "";
}

type Options = { body?: unknown; headers?: Record<string, string>; signal?: AbortSignal };

async function request<T>(method: "GET" | "POST", path: string, options: Options = {}): Promise<T> {
  const sentAt = performance.now();
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal: options.signal,
      headers: {
        ...(method === "POST" ? { "Content-Type": "application/json", "X-CSRFToken": csrfToken() } : {}),
        ...options.headers,
      },
      body: method === "POST" ? JSON.stringify(options.body ?? {}) : undefined,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new NetworkError();
  }
  const serverTime = Number(response.headers.get("X-Server-Time"));
  if (serverTime) noteServerTime(serverTime, sentAt, performance.now());

  const data = await response.json().catch(() => null);
  if (response.ok) return data as T;
  if (response.status === 401) window.dispatchEvent(new Event("signed-out"));
  const error = data?.error;
  throw new ApiError(
    response.status,
    error?.code ?? "SERVER_ERROR",
    error?.message ?? "Something went wrong on our side. Try again in a moment.",
    error?.violations,
    error?.taken,
  );
}

export const get = <T>(path: string, signal?: AbortSignal) => request<T>("GET", path, { signal });
export const post = <T>(path: string, body?: unknown, options: Omit<Options, "body"> = {}) =>
  request<T>("POST", path, { ...options, body });

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}
