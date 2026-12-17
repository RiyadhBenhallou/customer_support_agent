const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) || "/api"
const TOKEN_KEY = "support_agent_admin_token"

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  onUnauthorized?: () => void
): Promise<T> {
  const token = getStoredToken()
  const headers = new Headers(options.headers)
  if (token) {
    headers.set("Authorization", `Bearer ${token}`)
  }
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json")
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers })
  if (res.status === 401) {
    onUnauthorized?.()
  }
  if (!res.ok) {
    let detail = res.statusText
    try {
      const errBody = await res.json()
      if (errBody?.detail) {
        detail = String(errBody.detail)
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as T
}

export type AdminOverview = {
  app_name: string
  environment: string
  model: string
  allowed_tools: string[]
  google_authenticated: boolean
  gmail_mcp_enabled: boolean
  slack_configured: boolean
  database_configured: boolean
  poller: {
    enabled: boolean
    running: boolean
    interval_seconds: number
    query: string
    last_run_summary: Record<string, unknown> | null
  }
  stats: {
    email_counts: Record<string, number>
    escalation_count: number
    knowledge_chunk_count: number
  }
}

export type ProcessedEmail = {
  message_id: string
  thread_id: string
  sender: string | null
  subject: string | null
  status: string
  summary: string | null
  processed_at: string
}

export type EscalationItem = {
  id: number
  thread_id: string | null
  message_id: string | null
  customer_email: string | null
  subject: string | null
  reason: string
  slack_notified: boolean
  created_at: string
}

export type KnowledgeChunk = {
  id: number
  title: string | null
  source: string | null
  content: string
  metadata: Record<string, unknown>
  created_at: string
}

export type ChatResponse = {
  reply: string
  session_id: string
  tool_calls: { tool_name: string; args: unknown }[]
}

export const api = {
  login: (username: string, password: string) =>
    request<{ access_token: string; token_type: string; username: string }>(
      "/admin/login",
      {
        method: "POST",
        body: JSON.stringify({ username, password }),
      }
    ),

  me: (onUnauthorized?: () => void) =>
    request<{ username: string }>("/admin/me", {}, onUnauthorized),

  overview: (onUnauthorized?: () => void) =>
    request<AdminOverview>("/admin/overview", {}, onUnauthorized),

  emails: (statusFilter?: string, onUnauthorized?: () => void) => {
    const qs = statusFilter
      ? `?limit=100&status_filter=${encodeURIComponent(statusFilter)}`
      : "?limit=100"
    return request<{ emails: ProcessedEmail[] }>(
      `/admin/emails${qs}`,
      {},
      onUnauthorized
    )
  },

  escalations: (onUnauthorized?: () => void) =>
    request<{ escalations: EscalationItem[] }>(
      "/admin/escalations?limit=100",
      {},
      onUnauthorized
    ),

  knowledge: (onUnauthorized?: () => void) =>
    request<{ chunks: KnowledgeChunk[] }>(
      "/admin/knowledge?limit=100",
      {},
      onUnauthorized
    ),

  addKnowledge: (
    payload: { title?: string; content: string },
    onUnauthorized?: () => void
  ) =>
    request<{ ids: number[]; chunks_indexed: number; status: string }>(
      "/admin/knowledge",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      onUnauthorized
    ),

  uploadKnowledge: (
    file: File,
    title?: string,
    onUnauthorized?: () => void
  ) => {
    const form = new FormData()
    form.append("file", file)
    if (title?.trim()) {
      form.append("title", title.trim())
    }
    return request<{
      filename: string
      title: string
      chunks_indexed: number
      status: string
    }>(
      "/admin/knowledge/upload",
      { method: "POST", body: form },
      onUnauthorized
    )
  },

  deleteKnowledge: (id: number, onUnauthorized?: () => void) =>
    request<{ deleted: boolean; id: number }>(
      `/admin/knowledge/${id}`,
      { method: "DELETE" },
      onUnauthorized
    ),

  pollOnce: (onUnauthorized?: () => void) =>
    request<Record<string, unknown>>(
      "/admin/poller/run-once",
      { method: "POST" },
      onUnauthorized
    ),

  chat: (
    payload: { message: string; session_id?: string },
    onUnauthorized?: () => void
  ) =>
    request<ChatResponse>(
      "/admin/chat",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      onUnauthorized
    ),
}
