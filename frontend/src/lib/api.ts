"use client";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

const TOKEN_KEY = "opspilot.token";
const USER_KEY = "opspilot.user";

export interface SessionUser {
  id: string;
  name: string;
  email?: string;
  role: string;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
  /** The policy engine's reasons, when a refused action carries them. */
  get blockedBy(): string[] {
    const d = this.detail as { blocked_by?: unknown } | null;
    return d && typeof d === "object" && Array.isArray(d.blocked_by) ? d.blocked_by.map(String) : [];
  }
}

export function getToken(): string | null {
  return typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY);
}

export function getUser(): SessionUser | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as SessionUser) : null;
  } catch {
    return null;
  }
}

export function setSession(token: string, user: SessionUser) {
  window.localStorage.setItem(TOKEN_KEY, token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearSession() {
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
}

function describe(status: number, detail: unknown): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg}]
    return detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? `${(d.loc as unknown[] | undefined)?.slice(1).join(".") ?? ""} ${String(d.msg)}`.trim() : String(d)))
      .join("; ");
  }
  if (detail && typeof detail === "object") {
    const blocked = (detail as { blocked_by?: unknown }).blocked_by;
    if (Array.isArray(blocked)) return `Blocked by policy: ${blocked.join(", ")}`;
    return JSON.stringify(detail);
  }
  return `Request failed (${status})`;
}

interface Options {
  method?: "GET" | "POST" | "PUT" | "DELETE";
  /** Sent as JSON. */
  body?: unknown;
  /** Sent as multipart form data. */
  form?: FormData;
  /** Skip the Authorization header and the 401 redirect (sign-in, the public application form). */
  anonymous?: boolean;
}

async function request(path: string, opts: Options = {}): Promise<Response> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token && !opts.anonymous) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { method: opts.method ?? (body ? "POST" : "GET"), headers, body, cache: "no-store" });
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_URL}`);
  }
  if (res.ok) return res;
  let detail: unknown;
  try {
    const parsed = await res.json();
    detail = parsed && typeof parsed === "object" && "detail" in parsed ? (parsed as { detail: unknown }).detail : parsed;
  } catch {
    detail = undefined;
  }
  if (res.status === 401 && !opts.anonymous) {
    clearSession();
    if (typeof window !== "undefined" && window.location.pathname !== "/login") window.location.assign("/login");
  }
  throw new ApiError(res.status, describe(res.status, detail), detail);
}

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const res = await request(path, opts);
  return (await res.json()) as T;
}

/** Fetch a file with the session token and hand it to the browser as a download. */
export async function download(path: string, filename: string): Promise<void> {
  const res = await request(path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function query(params: Record<string, string | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  const s = q.toString();
  return s ? `?${s}` : "";
}
