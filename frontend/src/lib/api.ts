// All API requests flow through the Next.js server-side proxy (/api/backend/*)
// so API_KEY remains strictly server-side and never appears in client bundles.
export const API_PROXY_BASE = "/api/backend";

export function getApiKey(): string {
  if (typeof window !== "undefined") {
    return window.localStorage.getItem("doc_intel_api_key") || "";
  }
  return "";
}

export function setApiKey(key: string): void {
  if (typeof window !== "undefined") {
    if (key.trim()) {
      window.localStorage.setItem("doc_intel_api_key", key.trim());
    } else {
      window.localStorage.removeItem("doc_intel_api_key");
    }
  }
}

export interface LlmConfig {
  provider: string; // "" (server default) | "gemini" | "groq" | "openrouter" | "openai" | "anthropic"
  apiKey: string;
  model: string;
  verified?: boolean;
}

export function detectLlmProviderFromKey(key: string): string | null {
  const k = key.trim();
  if (!k) return null;
  if (k.startsWith("AIza")) return "gemini";
  if (k.startsWith("gsk_")) return "groq";
  if (k.startsWith("xai-")) return "xai";
  if (k.startsWith("sk-or-")) return "openrouter";
  if (k.startsWith("sk-ant-")) return "anthropic";
  if (k.startsWith("sk-")) return "openai";
  return null;
}

export const LLM_PROVIDER_OPTIONS = [
  { id: "", label: "Server Default (.env / Auto)", tier: "auto", defaultModel: "", signupUrl: "" },
  { id: "groq", label: "Groq — GPT-OSS 120B (Free Tier, Recommended)", tier: "free", defaultModel: "openai/gpt-oss-120b", signupUrl: "https://console.groq.com/keys" },
  { id: "gemini", label: "Google Gemini (Free Tier)", tier: "free", defaultModel: "gemini-3.8-flash", signupUrl: "https://aistudio.google.com/apikey" },
  { id: "openrouter", label: "OpenRouter (Free & Paid Models)", tier: "free", defaultModel: "meta-llama/llama-3.3-70b-instruct:free", signupUrl: "https://openrouter.ai/keys" },
  { id: "xai", label: "xAI Grok (Paid Credits)", tier: "paid", defaultModel: "grok-3-mini", signupUrl: "https://console.x.ai" },
  { id: "openai", label: "OpenAI (Paid Credits)", tier: "paid", defaultModel: "gpt-4o-mini", signupUrl: "https://platform.openai.com/api-keys" },
  { id: "anthropic", label: "Anthropic Claude (Paid Credits)", tier: "paid", defaultModel: "claude-3-5-haiku-latest", signupUrl: "https://console.anthropic.com/settings/keys" },
];

export async function getSystemHealth(): Promise<{
  status: string;
  llm_active: boolean;
  llm_provider: string;
  llm_model: string;
}> {
  return apiFetch("/health");
}

export async function verifyLlmKey(cfg: {
  provider: string;
  apiKey: string;
  model: string;
}): Promise<{ ok: boolean; provider: string; model: string; message: string }> {
  return apiFetch("/api/llm/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: cfg.provider || null,
      api_key: cfg.apiKey,
      model: cfg.model || null,
    }),
  });
}

export function getLlmConfig(): LlmConfig {
  if (typeof window !== "undefined") {
    try {
      const raw = window.sessionStorage.getItem("doc_intel_llm_config");
      if (raw) return JSON.parse(raw) as LlmConfig;
    } catch {
      // ignore invalid session JSON
    }
  }
  return { provider: "", apiKey: "", model: "" };
}

export function setLlmConfig(cfg: LlmConfig): void {
  if (typeof window !== "undefined") {
    if (!cfg.apiKey.trim()) {
      window.sessionStorage.removeItem("doc_intel_llm_config");
    } else {
      window.sessionStorage.setItem("doc_intel_llm_config", JSON.stringify({
        provider: cfg.provider,
        apiKey: cfg.apiKey.trim(),
        model: cfg.model.trim(),
        verified: Boolean(cfg.verified),
      }));
    }
  }
}

export interface DocumentSummary {
  id: string;
  batch_id: string | null;
  original_filename: string;
  file_type: string;
  file_size_bytes: number;
  page_count: number;
  processed_pages: number;
  status: string;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ValidationIssue {
  id: string;
  rule_code: string;
  severity: string;
  field_name: string | null;
  message: string;
  resolved: boolean;
  created_at: string;
}

export interface ExtractedRecord {
  id: string;
  document_id: string;
  segment_index: number;
  page_start: number;
  page_end: number;
  invoice_number: string | null;
  invoice_date: string | null;
  date_ambiguous: boolean;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: string | null;
  tax: string | null;
  discount: string | null;
  shipping: string | null;
  rounding: string | null;
  total: string | null;
  currency: string | null;
  line_items_json: Array<{
    description?: string | null;
    quantity?: string | null;
    unit_price?: string | null;
    total?: string | null;
    source_evidence?: string | null;
  }>;
  confidence_scores_json: Record<string, number>;
  source_evidence_json: Record<string, string | null>;
  grounding_flags_json: string[];
  is_duplicate: boolean;
  duplicate_of_record_id: string | null;
  is_verified: boolean;
  needs_review: boolean;
  validation_issues: ValidationIssue[];
}

export interface DocumentDetail extends DocumentSummary {
  pages: Array<{
    page_number: number;
    extraction_method: string;
    raw_text: string;
    ocr_confidence: number | null;
    status: string;
    error_message: string | null;
  }>;
  records: ExtractedRecord[];
  history: Array<{
    id: string;
    event_type: string;
    actor: string;
    details_json: Record<string, unknown>;
    created_at: string;
  }>;
  spreadsheet_rows_json: Array<Record<string, unknown>> | null;
}

export interface CrossVerificationItem {
  id: string;
  source_document_id: string;
  target_document_id: string | null;
  source_record_id: string | null;
  target_record_id: string | null;
  match_type: string;
  match_score: number;
  status: string;
  discrepancies_json: Array<Record<string, unknown>>;
  created_at: string;
}

export interface SearchResult {
  document_id: string;
  record_id: string | null;
  original_filename: string;
  file_type: string;
  status: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  total: string | null;
  currency: string | null;
  needs_review: boolean;
  score: number;
  snippet: string;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  const overrideKey = getApiKey();
  if (overrideKey) {
    headers.set("X-API-Key", overrideKey);
  }
  const llm = getLlmConfig();
  if (llm.apiKey && llm.provider) {
    headers.set("X-LLM-Provider", llm.provider);
    headers.set("X-LLM-API-Key", llm.apiKey);
    if (llm.model) headers.set("X-LLM-Model", llm.model);
  }
  const res = await fetch(`${API_PROXY_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function uploadFiles(files: File[]): Promise<{ batch_id: string; documents: DocumentSummary[] }> {
  const form = new FormData();
  for (const f of files) {
    form.append("files", f);
  }
  return apiFetch("/api/documents/upload", { method: "POST", body: form });
}

export async function listDocuments(status?: string): Promise<DocumentSummary[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return apiFetch(`/api/documents${qs}`);
}

export async function getDocumentDetail(id: string): Promise<DocumentDetail> {
  return apiFetch(`/api/documents/${encodeURIComponent(id)}`);
}

export async function saveCorrection(
  documentId: string,
  recordId: string,
  payload: Record<string, unknown>,
): Promise<ExtractedRecord> {
  return apiFetch(`/api/documents/${encodeURIComponent(documentId)}/records/${encodeURIComponent(recordId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function reprocessDocument(id: string): Promise<void> {
  await apiFetch(`/api/documents/${encodeURIComponent(id)}/reprocess`, { method: "POST" });
}

export async function reprocessAllFailed(): Promise<{ requeued_count: number }> {
  return apiFetch(`/api/documents/reprocess-failed`, { method: "POST" });
}

export async function searchDocuments(params: {
  q?: string;
  mode: "keyword" | "semantic";
  supplier?: string;
  currency?: string;
  needsReview?: string;
}): Promise<SearchResult[]> {
  const sp = new URLSearchParams();
  sp.set("mode", params.mode);
  if (params.q) sp.set("q", params.q);
  if (params.supplier) sp.set("supplier", params.supplier);
  if (params.currency) sp.set("currency", params.currency);
  if (params.needsReview === "true" || params.needsReview === "false") {
    sp.set("needs_review", params.needsReview);
  }
  return apiFetch(`/api/search?${sp.toString()}`);
}

export async function listCrossVerification(): Promise<CrossVerificationItem[]> {
  return apiFetch("/api/cross-verify");
}

export async function runCrossVerification(): Promise<CrossVerificationItem[]> {
  return apiFetch("/api/cross-verify", { method: "POST" });
}
