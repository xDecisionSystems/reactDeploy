import type { Job, Project, Session } from "./types";

let csrfToken = "";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (csrfToken && options.method && options.method !== "GET") {
    headers.set("X-CSRF-Token", csrfToken);
  }
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers, credentials: "same-origin" });
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      message = body.detail || message;
    } catch {
      // Keep the HTTP status when the response is not JSON.
    }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) return response.json() as Promise<T>;
  return (await response.text()) as T;
}

export const api = {
  setCsrf(value: string) {
    csrfToken = value;
  },
  async session() {
    const session = await request<Session>("/api/auth/session");
    csrfToken = session.csrf_token;
    return session;
  },
  async login(username: string, password: string) {
    const session = await request<Session>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    csrfToken = session.csrf_token;
    return session;
  },
  logout: () => request<void>("/api/auth/logout", { method: "POST" }),
  projects: () => request<Project[]>("/api/projects"),
  createProject: (data: FormData) =>
    request<Project>("/api/projects", { method: "POST", body: data }),
  patchProject: (id: string, data: Record<string, unknown>) =>
    request<Project>(`/api/projects/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
  jobs: (id: string) => request<Job[]>(`/api/projects/${id}/jobs`),
  logs: (id: string) => request<string>(`/api/jobs/${id}/logs`),
  updateGit: (id: string) =>
    request<Job>(`/api/projects/${id}/updates/git`, { method: "POST" }),
  updateUpload: (id: string, data: FormData) =>
    request<Job>(`/api/projects/${id}/updates/upload`, { method: "POST", body: data }),
  stop: (id: string) => request<Project>(`/api/projects/${id}/stop`, { method: "POST" }),
  start: (id: string) => request<Project>(`/api/projects/${id}/start`, { method: "POST" }),
  delete: (id: string, confirmName: string) =>
    request<void>(`/api/projects/${id}`, {
      method: "DELETE",
      body: JSON.stringify({ confirm_name: confirmName }),
    }),
};
