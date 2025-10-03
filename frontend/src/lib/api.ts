export type TokenProvider = () => string | null;

const getBaseUrl = (): string => {
  const fromEnv = import.meta?.env?.VITE_API_BASE_URL as string | undefined;
  // Default to same-origin API to avoid hitting a user's localhost in production
  return (fromEnv && fromEnv.trim()) || "/api";
};

export class ApiClient {
  private readonly baseUrl: string;
  private readonly getToken: TokenProvider;

  constructor(getToken: TokenProvider) {
    this.baseUrl = getBaseUrl();
    this.getToken = getToken;
  }

  private headers(extra?: HeadersInit): HeadersInit {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    const token = this.getToken();
    if (token) headers["Authorization"] = `Bearer ${token}`;
    return { ...headers, ...(extra || {}) };
  }

  private async handle<T>(resp: Response): Promise<T> {
    const isJson = resp.headers.get("content-type")?.includes("application/json");
    const data = isJson ? await resp.json() : (await resp.text());
    if (!resp.ok) {
      const detail = (data as any)?.detail || (data as any)?.error || data;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data as T;
  }

  // Auth
  async register(email: string, username: string, password: string) {
    const resp = await fetch(`${this.baseUrl}/auth/register`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ email, username, password }),
    });
    return this.handle(resp);
  }

  async login(email: string, password: string): Promise<{ access: string; refresh: string }> {
    const resp = await fetch(`${this.baseUrl}/auth/login`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ email, password }),
    });
    return this.handle(resp);
  }

  async me(): Promise<{ id: string; email: string; username: string }> {
    const resp = await fetch(`${this.baseUrl}/auth/me`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle(resp);
  }

  // Persona
  async getPersona(): Promise<{ data: any }> {
    const resp = await fetch(`${this.baseUrl}/persona`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle(resp);
  }

  async updatePersona(data: any): Promise<{ data: any }> {
    const resp = await fetch(`${this.baseUrl}/persona`, {
      method: "PUT",
      headers: this.headers(),
      body: JSON.stringify({ data }),
    });
    return this.handle(resp);
  }

  // Query
  async runQuery(query: string, opts?: { mode?: string; agentic?: boolean; conversation_id?: string }) {
    const body: any = { query };
    if (opts?.mode) body.mode = opts.mode;
    if (typeof opts?.agentic === "boolean") body.agentic = opts.agentic;
    if (opts?.conversation_id) body.conversation_id = opts.conversation_id;
    const resp = await fetch(`${this.baseUrl}/query/run`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(body),
    });
    return this.handle<{ answer: string; sources?: any[]; intent?: string; used_memories?: any[]; token_usage?: any; latency_ms?: number }>(resp);
  }

  async streamQuery(query: string, opts?: { mode?: string; agentic?: boolean; conversation_id?: string; onChunk?: (t: string) => void; onStatus?: (s: string) => void; signal?: AbortSignal }) {
    const body: any = { query };
    if (opts?.mode) body.mode = opts.mode;
    if (typeof opts?.agentic === "boolean") body.agentic = opts.agentic;
    if (opts?.conversation_id) body.conversation_id = opts.conversation_id;
    const resp = await fetch(`${this.baseUrl}/query/stream`, {
      method: "POST",
      headers: { ...this.headers(), Accept: "*/*" },
      body: JSON.stringify(body),
      signal: opts?.signal,
      cache: "no-store",
    });
    if (!resp.ok) {
      const text = await resp.text();
      throw new Error(text || `HTTP ${resp.status}`);
    }
    const ctype = resp.headers.get("content-type") || "";
    if (ctype.includes("application/json")) {
      const data = await resp.json().catch(async () => ({ answer: await resp.text() }));
      const answer = (data as any)?.answer || (data as any)?.text || "";
      if (answer && opts?.onChunk) opts.onChunk(answer);
      return;
    }
    const reader = resp.body?.getReader();
    if (!reader) return;
    const decoder = new TextDecoder();
    let buffer = "";
    let doneEvent = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // Robustly parse SSE frames; handle CRLF and multiple lines
      while (true) {
        const idxLF = buffer.indexOf("\n\n");
        const idxCRLF = buffer.indexOf("\r\n\r\n");
        let splitIndex = -1;
        let sepLen = 2;
        if (idxLF !== -1 && (idxCRLF === -1 || idxLF < idxCRLF)) { splitIndex = idxLF; sepLen = 2; }
        else if (idxCRLF !== -1) { splitIndex = idxCRLF; sepLen = 4; }
        if (splitIndex === -1) break;
        const frame = buffer.slice(0, splitIndex);
        buffer = buffer.slice(splitIndex + sepLen);
        const lines = frame.split(/\r?\n/);
        let eventType: string | null = null;
        for (const line of lines) {
          if (line.startsWith("event: ")) eventType = line.slice(7).trim();
          else if (line.startsWith("data: ")) {
            const chunk = line.slice(6);
            if (eventType === "done") { doneEvent = true; break; }
            if (eventType === "status") { if (opts?.onStatus) opts.onStatus(chunk); }
            else { if (opts?.onChunk) opts.onChunk(chunk); }
          }
        }
        if (doneEvent) break;
      }
      if (doneEvent) break;
    }
  }

  // Conversations
  async listConversations() {
    const resp = await fetch(`${this.baseUrl}/conversations/`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle<Array<{ id: string; title: string; created_at: string; updated_at: string }>>(resp);
  }

  async createConversation(title: string) {
    const resp = await fetch(`${this.baseUrl}/conversations/`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ title }),
    });
    return this.handle<{ id: string; title: string }>(resp);
  }

  async getConversation(id: string) {
    const resp = await fetch(`${this.baseUrl}/conversations/${id}/`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle<{ id: string; title: string; messages: Array<{ id: string; role: 'user' | 'assistant'; content: string; created_at: string }> }>(resp);
  }

  // Docs
  async listDocs(params?: { scope?: "global" | "personal"; status?: string; tag?: string; page?: number }) {
    const usp = new URLSearchParams();
    if (params?.scope) usp.set("scope", params.scope);
    if (params?.status) usp.set("status", params.status);
    if (params?.tag) usp.set("tag", params.tag);
    if (params?.page) usp.set("page", String(params.page));
    const qs = usp.toString();
    const resp = await fetch(`${this.baseUrl}/docs${qs ? `?${qs}` : ""}`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle<{ results: Array<{ id: string; title: string; scope: string; status: string; created_at: string }>; count: number; page: number; num_pages: number }>(resp);
  }

  async uploadDoc(args: { file?: File; text?: string; scope: "global" | "personal"; metadata?: any; tags?: string[] }) {
    const form = new FormData();
    form.set("scope", args.scope);
    if (args.file) form.set("file", args.file);
    if (args.text) form.set("text", args.text);
    if (args.metadata) form.set("metadata", JSON.stringify(args.metadata));
    if (args.tags) form.set("tags", JSON.stringify(args.tags));
    const headers: HeadersInit = {};
    const token = this.getToken();
    if (token) (headers as any)["Authorization"] = `Bearer ${token}`;
    const resp = await fetch(`${this.baseUrl}/docs/upload`, {
      method: "POST",
      headers,
      body: form,
    });
    return this.handle<{ job_id: string }>(resp);
  }

  async deleteDoc(id: string): Promise<{ ok: boolean }> {
    const resp = await fetch(`${this.baseUrl}/docs/${id}`, {
      method: "DELETE",
      headers: this.headers(),
    });
    // Some DRF deletes return 204 without JSON
    if (resp.status === 204) return { ok: true } as any;
    return this.handle(resp);
  }

  async reindexDoc(id: string): Promise<{ ok: boolean } | { job_id: string }> {
    const resp = await fetch(`${this.baseUrl}/docs/reindex/${id}`, {
      method: "POST",
      headers: this.headers(),
    });
    return this.handle(resp);
  }

  // Diagnostics
  async listVectorStoreFiles(params?: { scope?: "global" | "personal" }) {
    const usp = new URLSearchParams();
    if (params?.scope) usp.set("scope", params.scope);
    const qs = usp.toString();
    const resp = await fetch(`${this.baseUrl}/diag/vector-store-files${qs ? `?${qs}` : ""}`, {
      method: "GET",
      headers: this.headers(),
    });
    return this.handle<{ vector_store_id: string; files: Array<{ id: string; status?: string }> }>(resp);
  }
}


