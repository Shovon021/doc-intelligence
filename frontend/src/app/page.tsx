"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileSearch,
  FileSpreadsheet,
  GitCompare,
  RefreshCw,
  Search,
  UploadCloud,
} from "lucide-react";
import DocumentInspector from "@/components/DocumentInspector";
import {
  API_PROXY_BASE,
  clearStaleBrowserApiKey,
  CrossVerificationItem,
  detectLlmProviderFromKey,
  DocumentSummary,
  getLlmConfig,
  getSystemHealth,
  listCrossVerification,
  listDocuments,
  LLM_PROVIDER_OPTIONS,
  reprocessAllFailed,
  runCrossVerification,
  searchDocuments,
  SearchResult,
  setLlmConfig,
  uploadFiles,
  verifyLlmKey,
} from "@/lib/api";

type Tab = "documents" | "search" | "cross-verify";

export default function HomePage() {
  const [activeTab, setActiveTab] = useState<Tab>("documents");
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [docCategory, setDocCategory] = useState<"all" | "pdf" | "images" | "excel" | "other">("all");
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [showKeyInput, setShowKeyInput] = useState(false);
  const [llmProvider, setLlmProvider] = useState("");
  const [llmModel, setLlmModel] = useState("");
  const [llmApiKey, setLlmApiKey] = useState("");
  const [llmVerified, setLlmVerified] = useState(false);
  const [serverLlm, setServerLlm] = useState<{ active: boolean; provider: string; model: string; loaded?: boolean }>({
    active: false,
    provider: "mock-heuristic",
    model: "mock-heuristic",
    loaded: false,
  });
  const [verifyingKey, setVerifyingKey] = useState(false);
  const [showKeyGuide, setShowKeyGuide] = useState(false);
  const [llmNotice, setLlmNotice] = useState<{ ok: boolean; text: string } | null>(null);
  const [keyPromptReason, setKeyPromptReason] = useState<"offline" | "failed" | null>(null);
  const [dismissedOfflinePrompt, setDismissedOfflinePrompt] = useState(false);
  const [promptedFailedIds, setPromptedFailedIds] = useState<string[]>([]);

  // Search state
  const [query, setQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"keyword" | "semantic">("keyword");
  const [supplierFilter, setSupplierFilter] = useState("");
  const [currencyFilter, setCurrencyFilter] = useState("");
  const [needsReviewFilter, setNeedsReviewFilter] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [searching, setSearching] = useState(false);

  // Cross-verification state
  const [crossItems, setCrossItems] = useState<CrossVerificationItem[]>([]);
  const [crossLoading, setCrossLoading] = useState(false);

  useEffect(() => {
    clearStaleBrowserApiKey();
    const cfg = getLlmConfig();
    setLlmProvider(cfg.provider);
    setLlmModel(cfg.model);
    setLlmApiKey(cfg.apiKey);
    setLlmVerified(Boolean(cfg.verified));
    getSystemHealth()
      .then((h) => setServerLlm({ active: h.llm_active, provider: h.llm_provider, model: h.llm_model, loaded: true }))
      .catch(() => setServerLlm((prev) => ({ ...prev, loaded: true })));
  }, []);

  const activateAndVerifyKey = async (prov: string, keyVal: string, modVal: string) => {
    const cleanKey = keyVal.trim();
    const detected = detectLlmProviderFromKey(cleanKey);
    const effProv = detected || prov;
    const opt = LLM_PROVIDER_OPTIONS.find((o) => o.id === effProv);
    const switchedProvider = Boolean(detected && detected !== prov);
    const effModel = (switchedProvider ? opt?.defaultModel : modVal.trim() || opt?.defaultModel) || "";

    if (switchedProvider) {
      setLlmProvider(effProv);
      setLlmModel(effModel);
    }

    if (!cleanKey || !effProv) {
      setLlmVerified(false);
      setLlmConfig({ provider: "", apiKey: "", model: "", verified: false });
      setLlmNotice({
        ok: true,
        text: serverLlm.active
          ? `Using Server Default (${serverLlm.provider.toUpperCase()} • ${serverLlm.model}).`
          : "Using Offline Heuristic mode (no LLM key active).",
      });
      return;
    }

    setVerifyingKey(true);
    setLlmNotice(null);
    try {
      const res = await verifyLlmKey({ provider: effProv, apiKey: cleanKey, model: effModel });
      setLlmProvider(res.provider || effProv);
      setLlmModel(res.model || effModel);
      if (res.ok) {
        setLlmVerified(true);
        setKeyPromptReason(null);
        setLlmConfig({
          provider: res.provider || effProv,
          apiKey: cleanKey,
          model: res.model || effModel,
          verified: true,
        });
        setLlmNotice({ ok: true, text: res.message });
      } else {
        setLlmVerified(false);
        setLlmConfig({ provider: "", apiKey: "", model: "", verified: false });
        setLlmNotice({ ok: false, text: `Key rejected: ${res.message}` });
      }
    } catch (err) {
      setLlmVerified(false);
      setLlmNotice({ ok: false, text: err instanceof Error ? err.message : "Failed to verify key" });
    } finally {
      setVerifyingKey(false);
    }
  };

  const handleResetToDefaultOrClear = () => {
    setLlmProvider("");
    setLlmModel("");
    setLlmApiKey("");
    setLlmVerified(false);
    setKeyPromptReason(null);
    setLlmConfig({ provider: "", apiKey: "", model: "", verified: false });
    setLlmNotice({
      ok: true,
      text: serverLlm.active
        ? `Custom key removed. Switched back to Server Default (${serverLlm.provider.toUpperCase()} • ${serverLlm.model}).`
        : "Custom key removed. Running in Offline Heuristic mode.",
    });
  };

  useEffect(() => {
    if (!serverLlm.loaded) return;
    const hasCustom = Boolean(llmVerified && llmProvider);
    if (!serverLlm.active && !hasCustom && !dismissedOfflinePrompt && !showKeyInput) {
      setKeyPromptReason("offline");
      return;
    }
    const failedLlmDoc = docs.find(
      (d) =>
        d.status === "failed" &&
        d.error_message &&
        !promptedFailedIds.includes(d.id) &&
        /(401|429|503|api key|invalid_api_key|quota|unauthorized|unauthenticated|overloaded)/i.test(d.error_message),
    );
    if (failedLlmDoc) {
      setPromptedFailedIds((prev) => [...prev, failedLlmDoc.id]);
      setKeyPromptReason("failed");
    }
  }, [serverLlm, llmVerified, llmProvider, dismissedOfflinePrompt, showKeyInput, docs, promptedFailedIds]);

  const refreshDocs = useCallback(async () => {
    try {
      const list = await listDocuments();
      setDocs(list);
    } catch {
      // handled gracefully when API unavailable or key invalid
    }
  }, []);

  useEffect(() => {
    refreshDocs();
    const timer = setInterval(() => {
      refreshDocs();
    }, 3500);
    return () => clearInterval(timer);
  }, [refreshDocs]);

  const handleFileChange = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setUploadNotice(null);
    try {
      const res = await uploadFiles(Array.from(files));
      setUploadNotice(`Queued ${res.documents.length} file(s) in batch ${res.batch_id.slice(0, 8)}...`);
      await refreshDocs();
    } catch (err) {
      setUploadNotice(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setSearching(true);
    try {
      const res = await searchDocuments({
        q: query,
        mode: searchMode,
        supplier: supplierFilter,
        currency: currencyFilter,
        needsReview: needsReviewFilter,
      });
      setSearchResults(res);
    } finally {
      setSearching(false);
    }
  };

  const loadCrossVerification = async (rerun = false) => {
    setCrossLoading(true);
    try {
      const data = rerun ? await runCrossVerification() : await listCrossVerification();
      setCrossItems(data);
    } finally {
      setCrossLoading(false);
    }
  };

  useEffect(() => {
    if (activeTab === "cross-verify") {
      loadCrossVerification(false);
    }
  }, [activeTab]);

  const handleCsvExport = async () => {
    const res = await fetch(`${API_PROXY_BASE}/api/documents/export/csv`);
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "extracted_invoices.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const statusBadge = (status: string) => {
    const map: Record<string, string> = {
      completed: "border border-emerald-200 bg-emerald-50/70 text-emerald-800",
      needs_review: "border border-amber-200 bg-amber-50/70 text-amber-800",
      failed: "border border-red-200 bg-red-50/70 text-red-700",
      processing: "border border-neutral-300 bg-neutral-100 text-neutral-800",
      queued: "border border-neutral-200 bg-neutral-50 text-neutral-600",
    };
    return map[status] || "border border-neutral-200 bg-neutral-50 text-neutral-600";
  };

  return (
    <div className="min-h-screen bg-neutral-50 text-neutral-950">
      {/* Header */}
      <header className="border-b border-neutral-800 bg-neutral-950 text-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3.5">
          <div className="flex items-center gap-4">
            <img
              src="/careguide-logo.png"
              alt="Care Guide"
              className="h-9 w-auto select-none object-contain"
            />
            <div className="hidden h-6 w-px bg-neutral-800 sm:block" />
            <div className="hidden sm:block">
              <h1 className="text-sm font-semibold tracking-tight text-white">Document Intelligence</h1>
              <p className="text-[11px] text-neutral-400">
                Multi-Format Ingestion • Grounded Extraction • Cross-Verification
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleCsvExport}
              className="inline-flex items-center gap-1.5 rounded-md border border-neutral-700 bg-neutral-900 px-3 py-1.5 text-xs font-medium text-neutral-100 transition hover:border-neutral-500 hover:bg-neutral-800"
            >
              <Download className="h-3.5 w-3.5" /> Safe CSV Export
            </button>
            <button
              onClick={() => setShowKeyInput(!showKeyInput)}
              className="inline-flex items-center gap-1.5 rounded-md border border-neutral-700 bg-neutral-900 px-3 py-1.5 text-xs font-medium text-neutral-100 transition hover:border-neutral-500 hover:bg-neutral-800"
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  (llmVerified && llmProvider) || serverLlm.active
                    ? "bg-emerald-400"
                    : serverLlm.loaded
                      ? "bg-amber-400"
                      : "bg-neutral-500"
                }`}
              />
              {llmVerified && llmProvider
                ? `LLM API: ${llmProvider.toUpperCase()} (Custom) ✓`
                : serverLlm.active
                  ? `LLM API: ${serverLlm.provider.toUpperCase()} (Default) ✓`
                  : "LLM API: Offline Mode"}
            </button>
          </div>
        </div>
        {showKeyInput && (
          <div className="border-t border-neutral-200 bg-neutral-50 px-6 py-3.5 text-neutral-900">
            <div className="mx-auto max-w-7xl space-y-3">
              {/* Clear Live Status Strip */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-neutral-200 bg-white px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`h-2 w-2 rounded-full ${
                      (llmVerified && llmProvider) || serverLlm.active ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                  {llmVerified && llmProvider ? (
                    <span>
                      <strong>Active Now:</strong> Custom Key (<code>{llmProvider.toUpperCase()}</code> • <code>{llmModel}</code>)
                      {serverLlm.active ? ` — temporarily overriding ${serverLlm.provider.toUpperCase()} Default (default stays saved)` : ""}
                    </span>
                  ) : serverLlm.active ? (
                    <span>
                      <strong>Active Now:</strong> Server Default (<code>{serverLlm.provider.toUpperCase()}</code> • <code>{serverLlm.model}</code>) — ready automatically. Paste another key below anytime to override.
                    </span>
                  ) : (
                    <span>
                      <strong>Active Now:</strong> Offline Mode (No AI key connected — basic regex fallback only).
                    </span>
                  )}
                </div>
                {(llmVerified || llmApiKey || llmProvider) && (
                  <button
                    type="button"
                    onClick={handleResetToDefaultOrClear}
                    className="rounded border border-neutral-300 bg-neutral-50 px-2.5 py-1 text-[11px] font-medium text-neutral-800 hover:bg-neutral-100"
                  >
                    {serverLlm.active ? `Remove Custom & Use ${serverLlm.provider.toUpperCase()} Default` : "Remove Active Key"}
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-neutral-800">
                  {llmVerified ? "Replace Key:" : "Override with New Key:"}
                </span>
                <input
                  type="password"
                  value={llmApiKey}
                  onChange={(e) => {
                    const val = e.target.value;
                    setLlmApiKey(val);
                    setLlmVerified(false);
                    const detected = detectLlmProviderFromKey(val);
                    if (detected) {
                      setLlmProvider(detected);
                      const opt = LLM_PROVIDER_OPTIONS.find((o) => o.id === detected);
                      if (opt) setLlmModel(opt.defaultModel);
                    }
                  }}
                  onPaste={(e) => {
                    const pasted = e.clipboardData.getData("text").trim();
                    if (pasted.length > 10) {
                      e.preventDefault();
                      setLlmApiKey(pasted);
                      const detected = detectLlmProviderFromKey(pasted);
                      const nextProv = detected || llmProvider;
                      const opt = LLM_PROVIDER_OPTIONS.find((o) => o.id === nextProv);
                      const nextModel = (detected && opt ? opt.defaultModel : llmModel) || "";
                      if (detected) {
                        setLlmProvider(detected);
                        setLlmModel(nextModel);
                      }
                      void activateAndVerifyKey(nextProv, pasted, nextModel);
                    }
                  }}
                  placeholder="Paste Gemini (AIza...), Groq (gsk_...), OpenRouter (sk-or-...), or OpenAI key — auto-detects!"
                  className="w-[26rem] rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
                />
                <select
                  value={llmProvider}
                  onChange={(e) => {
                    const pid = e.target.value;
                    setLlmProvider(pid);
                    const opt = LLM_PROVIDER_OPTIONS.find((o) => o.id === pid);
                    setLlmModel(opt?.defaultModel || "");
                    setLlmVerified(false);
                    setLlmNotice(null);
                  }}
                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
                >
                  {LLM_PROVIDER_OPTIONS.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.label}
                    </option>
                  ))}
                </select>
                {llmProvider && (
                  <input
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    placeholder="Model ID"
                    className="w-52 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
                  />
                )}
                <button
                  disabled={verifyingKey}
                  onClick={() => void activateAndVerifyKey(llmProvider, llmApiKey, llmModel)}
                  className="rounded-md bg-neutral-950 px-3 py-1 text-xs font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {verifyingKey ? "Verifying..." : "Verify & Activate"}
                </button>
                <button
                  onClick={() => setShowKeyGuide(!showKeyGuide)}
                  className="rounded-md border border-neutral-300 bg-white px-2.5 py-1 text-xs font-medium text-neutral-800 hover:bg-neutral-100"
                >
                  {showKeyGuide ? "Hide Create Key Guide" : "Create New Key (Free / Paid)"}
                </button>
                {(llmApiKey || llmProvider) && (
                  <button
                    onClick={handleResetToDefaultOrClear}
                    className="rounded-md border border-neutral-300 bg-white px-2.5 py-1 text-xs text-neutral-700 hover:bg-neutral-100"
                  >
                    {serverLlm.active ? "Back to Default" : "Clear Key"}
                  </button>
                )}
              </div>

              {llmNotice && (
                <div
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
                    llmNotice.ok
                      ? "border-neutral-300 bg-white text-neutral-900"
                      : "border-red-200 bg-red-50 text-red-700"
                  }`}
                >
                  {llmNotice.ok ? "✓ " : "✕ "}
                  {llmNotice.text}
                </div>
              )}

              {showKeyGuide && (
                <div className="grid grid-cols-1 gap-3 rounded-lg border border-neutral-200 bg-white p-3 md:grid-cols-2">
                  <div>
                    <p className="mb-1.5 text-xs font-semibold text-neutral-900">
                      Free Tiers (No Credit Card Required)
                    </p>
                    <div className="space-y-1.5">
                      {LLM_PROVIDER_OPTIONS.filter((o) => o.tier === "free").map((o) => (
                        <div key={o.id} className="flex items-center justify-between text-xs">
                          <span className="text-neutral-700">{o.label}</span>
                          <a
                            href={o.signupUrl}
                            target="_blank"
                            rel="noreferrer"
                            onClick={() => {
                              setLlmProvider(o.id);
                              setLlmModel(o.defaultModel);
                            }}
                            className="inline-flex items-center gap-1 font-medium text-neutral-900 underline hover:text-black"
                          >
                            Create Free Key <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <p className="mb-1.5 text-xs font-semibold text-neutral-700">
                      Paid Tiers (Billing Credits Required)
                    </p>
                    <div className="space-y-1.5">
                      {LLM_PROVIDER_OPTIONS.filter((o) => o.tier === "paid").map((o) => (
                        <div key={o.id} className="flex items-center justify-between text-xs">
                          <span className="text-neutral-700">{o.label}</span>
                          <a
                            href={o.signupUrl}
                            target="_blank"
                            rel="noreferrer"
                            onClick={() => {
                              setLlmProvider(o.id);
                              setLlmModel(o.defaultModel);
                            }}
                            className="inline-flex items-center gap-1 font-medium text-neutral-800 underline hover:text-black"
                          >
                            Create Paid Key <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </header>

      {/* Offline LLM fallback notice (shown only when no LLM key is active) */}
      {serverLlm.loaded && !serverLlm.active && !(llmVerified && llmProvider) && (
        <div className="mx-auto max-w-7xl px-6 pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900">
            <span>
              <strong>Offline Mode Active:</strong> No LLM API key is connected — documents use basic offline pattern extraction. OCR, Excel &amp; math checks still run normally.
            </span>
            <button
              type="button"
              onClick={() => setShowKeyInput(true)}
              className="rounded border border-amber-300 bg-white px-2.5 py-1 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
            >
              Add Free / Paid LLM Key
            </button>
          </div>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="border-b border-neutral-200 bg-white">
        <div className="mx-auto flex max-w-7xl gap-2 px-6 pt-2">
          {[
            { id: "documents", label: "Upload & Queue Monitor", icon: UploadCloud },
            { id: "search", label: "Search Documents", icon: Search },
            { id: "cross-verify", label: "Cross-Verification (PDF & Excel)", icon: GitCompare },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id as Tab)}
              className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
                activeTab === id
                  ? "border-neutral-950 text-neutral-950"
                  : "border-transparent text-neutral-500 hover:text-neutral-900"
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl px-6 py-6">
        {activeTab === "documents" && (
          <div className="space-y-6">
            {/* Upload Dropzone */}
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-neutral-300 bg-white p-8 text-center transition hover:border-neutral-900 hover:bg-neutral-50">
              <UploadCloud className="mb-2 h-8 w-8 text-neutral-700" />
              <span className="text-sm font-semibold text-neutral-900">
                {uploading ? "Uploading & streaming to queue..." : "Drop or click to upload PDF, JPG, PNG, TIFF, WEBP, XLSX, XLS, CSV"}
              </span>
              <span className="mt-1 text-xs text-neutral-500">
                Supports multi-page PDFs (1,000+ pages chunked), multi-sheet workbooks, and Bangla/English OCR
              </span>
              <input
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.webp,.xlsx,.xls,.csv"
                onChange={(e) => handleFileChange(e.target.files)}
                className="hidden"
              />
            </label>
            {uploadNotice && (
              <div className="rounded-md border border-neutral-300 bg-white px-4 py-2.5 text-xs font-medium text-neutral-800">
                {uploadNotice}
              </div>
            )}

            {/* Document Queue Table */}
            <div className="overflow-hidden rounded-lg border border-neutral-200 bg-white">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-3.5">
                <div className="flex flex-wrap items-center gap-3">
                  <h2 className="text-sm font-semibold text-neutral-900">Processed & Queued Documents ({docs.length})</h2>
                  <div className="flex flex-wrap gap-1 rounded-md bg-neutral-100 p-1 text-xs">
                    {[
                      { id: "all", label: `All (${docs.length})` },
                      { id: "pdf", label: `PDF (${docs.filter((d) => d.file_type.toLowerCase() === "pdf").length})` },
                      {
                        id: "images",
                        label: `Images (${docs.filter((d) => ["jpg", "jpeg", "png", "tif", "tiff", "webp"].includes(d.file_type.toLowerCase())).length})`,
                      },
                      {
                        id: "excel",
                        label: `Excel / CSV (${docs.filter((d) => ["xlsx", "xls", "csv"].includes(d.file_type.toLowerCase())).length})`,
                      },
                      {
                        id: "other",
                        label: `Needs Review / Failed (${docs.filter((d) => ["needs_review", "failed"].includes(d.status)).length})`,
                      },
                    ].map((cat) => (
                      <button
                        key={cat.id}
                        onClick={() => setDocCategory(cat.id as typeof docCategory)}
                        className={`rounded px-2.5 py-1 font-medium transition ${
                          docCategory === cat.id
                            ? "bg-white text-neutral-950 shadow-sm ring-1 ring-neutral-200"
                            : "text-neutral-600 hover:text-neutral-950"
                        }`}
                      >
                        {cat.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={async () => {
                      await reprocessAllFailed();
                      refreshDocs();
                    }}
                    className="inline-flex items-center gap-1.5 rounded-md border border-neutral-300 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Reprocess Failed
                  </button>
                  <button
                    onClick={refreshDocs}
                    className="inline-flex items-center gap-1.5 rounded-md border border-neutral-200 bg-neutral-100 px-3 py-1.5 text-xs font-medium text-neutral-800 hover:bg-neutral-200"
                  >
                    Refresh
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-neutral-50 text-[11px] uppercase tracking-wide text-neutral-500">
                    <tr>
                      <th className="px-5 py-3">File</th>
                      <th className="px-5 py-3">Type</th>
                      <th className="px-5 py-3">Progress</th>
                      <th className="px-5 py-3">Status</th>
                      <th className="px-5 py-3">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-200">
                    {(() => {
                      const filteredDocs = docs.filter((d) => {
                        const t = d.file_type.toLowerCase();
                        if (docCategory === "pdf") return t === "pdf";
                        if (docCategory === "images") return ["jpg", "jpeg", "png", "tif", "tiff", "webp"].includes(t);
                        if (docCategory === "excel") return ["xlsx", "xls", "csv"].includes(t);
                        if (docCategory === "other") return ["needs_review", "failed"].includes(d.status);
                        return true;
                      });
                      if (filteredDocs.length === 0) {
                        return (
                          <tr>
                            <td colSpan={5} className="px-5 py-8 text-center text-xs text-neutral-500">
                              {docs.length === 0
                                ? "No documents uploaded yet. Upload invoices, scanned receipts, or Excel/CSV ledgers above."
                                : "No documents match this category filter."}
                            </td>
                          </tr>
                        );
                      }
                      return filteredDocs.map((d) => {
                        const pct = d.page_count > 0 ? Math.round((d.processed_pages / d.page_count) * 100) : 0;
                        return (
                          <tr key={d.id} className="hover:bg-neutral-50">
                            <td className="px-5 py-3">
                              <div className="font-medium text-neutral-900">{d.original_filename}</div>
                              {d.error_message && (
                                <div className="text-xs text-red-600">{d.error_message}</div>
                              )}
                            </td>
                            <td className="px-5 py-3 font-mono text-xs uppercase text-neutral-600">{d.file_type}</td>
                            <td className="px-5 py-3 font-mono text-xs text-neutral-600">
                              {d.page_count > 0 ? `${d.processed_pages}/${d.page_count} (${pct}%)` : "-"}
                            </td>
                            <td className="px-5 py-3">
                              <span className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${statusBadge(d.status)}`}>
                                {d.status}
                              </span>
                            </td>
                            <td className="px-5 py-3">
                              <button
                                onClick={() => setSelectedDocId(d.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-neutral-300 bg-white px-2.5 py-1 text-xs font-medium text-neutral-800 transition hover:border-neutral-950 hover:bg-neutral-950 hover:text-white"
                              >
                                <FileSearch className="h-3.5 w-3.5" /> Inspect
                              </button>
                            </td>
                          </tr>
                        );
                      });
                    })()}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {activeTab === "search" && (
          <div className="space-y-5">
            <form onSubmit={handleSearch} className="rounded-lg border border-neutral-200 bg-white p-5">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-6">
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search invoice #, supplier, line items, or semantic concept..."
                  className="md:col-span-2 rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
                />
                <select
                  value={searchMode}
                  onChange={(e) => setSearchMode(e.target.value as "keyword" | "semantic")}
                  className="rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
                >
                  <option value="keyword">Keyword Search</option>
                  <option value="semantic">Semantic Vector Search</option>
                </select>
                <input
                  value={supplierFilter}
                  onChange={(e) => setSupplierFilter(e.target.value)}
                  placeholder="Supplier filter"
                  className="rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
                />
                <input
                  value={currencyFilter}
                  onChange={(e) => setCurrencyFilter(e.target.value)}
                  placeholder="Currency (BDT, USD)"
                  className="rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
                />
                <select
                  value={needsReviewFilter}
                  onChange={(e) => setNeedsReviewFilter(e.target.value)}
                  className="rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
                >
                  <option value="">All review states</option>
                  <option value="true">Needs Review</option>
                  <option value="false">Clean</option>
                </select>
              </div>
              <div className="mt-3 flex justify-end">
                <button
                  type="submit"
                  disabled={searching}
                  className="inline-flex items-center gap-1.5 rounded-md bg-neutral-950 px-4 py-2 text-xs font-semibold text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  <Search className="h-3.5 w-3.5" /> {searching ? "Searching..." : "Search"}
                </button>
              </div>
            </form>

            <div className="space-y-3">
              {searchResults.map((r, i) => (
                <div
                  key={`${r.document_id}-${r.record_id || i}`}
                  onClick={() => setSelectedDocId(r.document_id)}
                  className="cursor-pointer rounded-lg border border-neutral-200 bg-white p-4 transition hover:border-neutral-900"
                >
                  <div className="flex items-center justify-between">
                    <div className="font-semibold text-neutral-900">
                      {r.original_filename} {r.invoice_number ? `• #${r.invoice_number}` : ""}
                    </div>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded bg-neutral-100 px-2 py-0.5 font-mono text-neutral-700">Score: {r.score}</span>
                      <span className={`rounded-full px-2 py-0.5 font-medium ${statusBadge(r.status)}`}>{r.status}</span>
                    </div>
                  </div>
                  <div className="mt-1 text-xs text-neutral-600">
                    Supplier: {r.supplier_name || "-"} • Date: {r.invoice_date || "-"} • Total:{" "}
                    {r.total ? `${r.total} ${r.currency || ""}` : "-"}
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs text-neutral-500">{r.snippet}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "cross-verify" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between rounded-lg border border-neutral-200 bg-white p-4">
              <div>
                <h2 className="text-sm font-semibold text-neutral-900">
                  PDF ↔ PDF & PDF ↔ Excel/CSV Reconciliation
                </h2>
                <p className="text-xs text-neutral-500">
                  Matches normalized invoice numbers and fuzzy supplier names across uploaded documents and spreadsheets.
                </p>
              </div>
              <button
                onClick={() => loadCrossVerification(true)}
                disabled={crossLoading}
                className="inline-flex items-center gap-1.5 rounded-md bg-neutral-950 px-4 py-2 text-xs font-semibold text-white hover:bg-neutral-800 disabled:opacity-50"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                {crossLoading ? "Verifying..." : "Run Cross-Verification"}
              </button>
            </div>

            <div className="space-y-2.5">
              {crossItems.length === 0 ? (
                <div className="rounded-lg border border-neutral-200 bg-white p-8 text-center text-xs text-neutral-500">
                  No cross-verification comparisons yet. Upload multiple PDFs or an Excel/CSV ledger + PDFs and click Run Cross-Verification.
                </div>
              ) : (
                crossItems.map((item) => {
                  const srcDoc = docs.find((d) => d.id === item.source_document_id);
                  const tgtDoc = item.target_document_id ? docs.find((d) => d.id === item.target_document_id) : undefined;
                  return (
                    <div key={item.id} className="rounded-lg border border-neutral-200 bg-white p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                          {item.status === "matched" ? (
                            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                          ) : (
                            <AlertCircle className="h-4 w-4 text-amber-600" />
                          )}
                          <span className="rounded bg-neutral-100 px-2 py-0.5 text-xs font-semibold uppercase text-neutral-700">
                            {item.match_type.replace("_", " ↔ ")}
                          </span>
                          <button
                            type="button"
                            onClick={() => setSelectedDocId(item.source_document_id)}
                            className="text-neutral-950 underline decoration-neutral-400 underline-offset-2 hover:decoration-neutral-950"
                          >
                            {srcDoc?.original_filename || item.source_document_id.slice(0, 8)}
                          </button>
                          {tgtDoc && (
                            <>
                              <span className="text-neutral-400">↔</span>
                              <button
                                type="button"
                                onClick={() => setSelectedDocId(tgtDoc.id)}
                                className="text-neutral-950 underline decoration-neutral-400 underline-offset-2 hover:decoration-neutral-950"
                              >
                                {tgtDoc.original_filename}
                              </button>
                            </>
                          )}
                          <span className="font-mono text-xs text-neutral-500">Score: {item.match_score}</span>
                        </div>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                            item.status === "matched"
                              ? "border border-emerald-200 bg-emerald-50/70 text-emerald-800"
                              : "border border-amber-200 bg-amber-50/70 text-amber-800"
                          }`}
                        >
                          {item.status}
                        </span>
                      </div>
                      {item.discrepancies_json.length > 0 && (
                        <pre className="mt-2 overflow-auto rounded border border-neutral-200 bg-neutral-50 p-2.5 font-mono text-xs text-neutral-700">
                          {JSON.stringify(item.discrepancies_json, null, 2)}
                        </pre>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        )}
      </main>

      {selectedDocId && (
        <DocumentInspector
          documentId={selectedDocId}
          onClose={() => setSelectedDocId(null)}
          onUpdated={refreshDocs}
        />
      )}

      {/* Smart API Key Suggestion Modal (only when offline or after key error) */}
      {keyPromptReason && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-lg border border-neutral-200 bg-white p-5 shadow-2xl">
            <h3 className="text-sm font-semibold text-neutral-950">
              {keyPromptReason === "failed"
                ? "Active LLM API Key Needs Attention"
                : "Connect a Free or Paid AI Key (Optional)"}
            </h3>
            <p className="mt-1.5 text-xs leading-relaxed text-neutral-600">
              {keyPromptReason === "failed"
                ? "A document failed because the active LLM key returned an authentication, model, or quota error. You can paste a new Free (Groq / Gemini / OpenRouter) or Paid key, or switch back to the Server Default."
                : "No default LLM API key is active on the server, so extraction is running in Offline Mode. Add a free Groq or Gemini key for full AI accuracy, or continue offline."}
            </p>
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              {keyPromptReason === "failed" && llmVerified && serverLlm.active && (
                <button
                  type="button"
                  onClick={handleResetToDefaultOrClear}
                  className="rounded-md border border-neutral-300 bg-white px-3 py-1.5 text-xs font-medium text-neutral-800 hover:bg-neutral-100"
                >
                  Use {serverLlm.provider.toUpperCase()} Default
                </button>
              )}
              <button
                type="button"
                onClick={() => {
                  if (keyPromptReason === "offline") setDismissedOfflinePrompt(true);
                  setKeyPromptReason(null);
                }}
                className="rounded-md border border-neutral-300 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50"
              >
                {keyPromptReason === "offline" ? "Continue Offline" : "Dismiss"}
              </button>
              <button
                type="button"
                onClick={() => {
                  if (keyPromptReason === "offline") setDismissedOfflinePrompt(true);
                  setKeyPromptReason(null);
                  setShowKeyInput(true);
                  setShowKeyGuide(true);
                }}
                className="rounded-md bg-neutral-950 px-3 py-1.5 text-xs font-semibold text-white hover:bg-neutral-800"
              >
                Add / Change LLM Key
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
