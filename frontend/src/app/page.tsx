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
  Sparkles,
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
    const effModel = modVal.trim() || opt?.defaultModel || "";

    if (detected && detected !== prov) {
      setLlmProvider(detected);
      setLlmModel(effModel);
    }

    if (!cleanKey || !effProv) {
      setLlmVerified(false);
      setLlmConfig({ provider: "", apiKey: "", model: "", verified: false });
      setLlmNotice({ ok: true, text: "Using Offline Heuristic mode (no LLM key active)." });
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
      completed: "bg-emerald-100 text-emerald-800",
      needs_review: "bg-amber-100 text-amber-800",
      failed: "bg-red-100 text-red-800",
      processing: "bg-sky-100 text-sky-800",
      queued: "bg-slate-100 text-slate-700",
    };
    return map[status] || "bg-slate-100 text-slate-700";
  };

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Header */}
      <header className="border-b bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-600 text-white font-bold">
              DI
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">CareGuide Document Intelligence</h1>
              <p className="text-xs text-slate-500">
                Multi-Format Ingestion • Grounded AI Extraction • Validation & Cross-Verification
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleCsvExport}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5" /> Safe CSV Export
            </button>
            <button
              onClick={() => setShowKeyInput(!showKeyInput)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium ${
                (llmVerified && llmProvider) || serverLlm.active
                  ? "border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                  : serverLlm.loaded
                    ? "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100"
                    : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              {llmVerified && llmProvider
                ? `LLM API: ${llmProvider.toUpperCase()} ✓`
                : serverLlm.active
                  ? `LLM API: ${serverLlm.provider.toUpperCase()} ✓`
                  : "LLM API: Offline Mode"}
            </button>
          </div>
        </div>
        {showKeyInput && (
          <div className="border-t bg-slate-50 px-6 py-3.5">
            <div className="mx-auto max-w-7xl space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-slate-700">Paste Any LLM Key:</span>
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
                    if (pasted.length > 15) {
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
                  className="rounded-md bg-teal-600 px-3 py-1 text-xs font-medium text-white hover:bg-teal-700 disabled:opacity-50"
                >
                  {verifyingKey ? "Verifying..." : "Verify & Activate"}
                </button>
                <button
                  onClick={() => setShowKeyGuide(!showKeyGuide)}
                  className="rounded-md border border-teal-300 bg-white px-2.5 py-1 text-xs font-medium text-teal-700 hover:bg-teal-50"
                >
                  {showKeyGuide ? "Hide Create Key Guide" : "Create New Key (Free / Paid)"}
                </button>
                {(llmApiKey || llmProvider) && (
                  <button
                    onClick={() => {
                      setLlmProvider("");
                      setLlmModel("");
                      setLlmApiKey("");
                      setLlmVerified(false);
                      setLlmConfig({ provider: "", apiKey: "", model: "", verified: false });
                      setLlmNotice({ ok: true, text: "Key cleared. Using offline heuristic." });
                    }}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100"
                  >
                    Clear
                  </button>
                )}
              </div>

              {llmNotice && (
                <div
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium ${
                    llmNotice.ok
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-red-200 bg-red-50 text-red-700"
                  }`}
                >
                  {llmNotice.ok ? "✓ " : "✕ "}
                  {llmNotice.text}
                </div>
              )}

              {showKeyGuide && (
                <div className="grid grid-cols-1 gap-3 rounded-lg border bg-white p-3 md:grid-cols-2">
                  <div>
                    <p className="mb-1.5 text-xs font-semibold text-emerald-700">
                      Free Tiers (No Credit Card Required)
                    </p>
                    <div className="space-y-1.5">
                      {LLM_PROVIDER_OPTIONS.filter((o) => o.tier === "free").map((o) => (
                        <div key={o.id} className="flex items-center justify-between text-xs">
                          <span className="text-slate-700">{o.label}</span>
                          <a
                            href={o.signupUrl}
                            target="_blank"
                            rel="noreferrer"
                            onClick={() => {
                              setLlmProvider(o.id);
                              setLlmModel(o.defaultModel);
                            }}
                            className="inline-flex items-center gap-1 font-medium text-teal-700 underline hover:text-teal-900"
                          >
                            Create Free Key <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <p className="mb-1.5 text-xs font-semibold text-slate-700">
                      Paid Tiers (Billing Credits Required)
                    </p>
                    <div className="space-y-1.5">
                      {LLM_PROVIDER_OPTIONS.filter((o) => o.tier === "paid").map((o) => (
                        <div key={o.id} className="flex items-center justify-between text-xs">
                          <span className="text-slate-700">{o.label}</span>
                          <a
                            href={o.signupUrl}
                            target="_blank"
                            rel="noreferrer"
                            onClick={() => {
                              setLlmProvider(o.id);
                              setLlmModel(o.defaultModel);
                            }}
                            className="inline-flex items-center gap-1 font-medium text-slate-700 underline hover:text-slate-900"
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
      <div className="mx-auto max-w-7xl px-6 pt-5">
        <div className="flex gap-2 border-b">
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
                  ? "border-teal-600 text-teal-700"
                  : "border-transparent text-slate-500 hover:text-slate-800"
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
            <label className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-teal-300 bg-white p-8 text-center transition hover:border-teal-500 hover:bg-teal-50/30">
              <UploadCloud className="mb-2 h-9 w-9 text-teal-600" />
              <span className="text-sm font-semibold text-slate-800">
                {uploading ? "Uploading & streaming to queue..." : "Drop or click to upload PDF, JPG, PNG, TIFF, WEBP, XLSX, XLS, CSV"}
              </span>
              <span className="mt-1 text-xs text-slate-500">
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
              <div className="rounded-lg border border-teal-200 bg-teal-50 px-4 py-2.5 text-xs font-medium text-teal-800">
                {uploadNotice}
              </div>
            )}

            {/* Document Queue Table */}
            <div className="overflow-hidden rounded-xl border bg-white shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3.5">
                <div className="flex flex-wrap items-center gap-3">
                  <h2 className="text-sm font-semibold text-slate-800">Processed & Queued Documents ({docs.length})</h2>
                  <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1 text-xs">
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
                        className={`rounded-md px-2.5 py-1 font-medium transition ${
                          docCategory === cat.id
                            ? "bg-white text-teal-700 shadow-sm"
                            : "text-slate-600 hover:text-slate-900"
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
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Reprocess Failed
                  </button>
                  <button
                    onClick={refreshDocs}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-200"
                  >
                    Refresh
                  </button>
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="bg-slate-50 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-5 py-3">File</th>
                      <th className="px-5 py-3">Type</th>
                      <th className="px-5 py-3">Progress</th>
                      <th className="px-5 py-3">Status</th>
                      <th className="px-5 py-3">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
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
                            <td colSpan={5} className="px-5 py-8 text-center text-xs text-slate-500">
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
                          <tr key={d.id} className="hover:bg-slate-50">
                            <td className="px-5 py-3">
                              <div className="font-medium text-slate-900">{d.original_filename}</div>
                              {d.error_message && (
                                <div className="text-xs text-red-600">{d.error_message}</div>
                              )}
                            </td>
                            <td className="px-5 py-3 text-xs uppercase text-slate-600">{d.file_type}</td>
                            <td className="px-5 py-3 text-xs text-slate-600">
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
                                className="inline-flex items-center gap-1 rounded-md bg-teal-50 px-2.5 py-1 text-xs font-medium text-teal-700 hover:bg-teal-100"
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
            <form onSubmit={handleSearch} className="rounded-xl border bg-white p-5 shadow-sm">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-6">
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search invoice #, supplier, line items, or semantic concept..."
                  className="md:col-span-2 rounded-lg border px-3 py-2 text-sm"
                />
                <select
                  value={searchMode}
                  onChange={(e) => setSearchMode(e.target.value as "keyword" | "semantic")}
                  className="rounded-lg border px-3 py-2 text-sm"
                >
                  <option value="keyword">Keyword Search</option>
                  <option value="semantic">Semantic Vector Search</option>
                </select>
                <input
                  value={supplierFilter}
                  onChange={(e) => setSupplierFilter(e.target.value)}
                  placeholder="Supplier filter"
                  className="rounded-lg border px-3 py-2 text-sm"
                />
                <input
                  value={currencyFilter}
                  onChange={(e) => setCurrencyFilter(e.target.value)}
                  placeholder="Currency (BDT, USD)"
                  className="rounded-lg border px-3 py-2 text-sm"
                />
                <select
                  value={needsReviewFilter}
                  onChange={(e) => setNeedsReviewFilter(e.target.value)}
                  className="rounded-lg border px-3 py-2 text-sm"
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
                  className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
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
                  className="cursor-pointer rounded-xl border bg-white p-4 shadow-sm transition hover:border-teal-400"
                >
                  <div className="flex items-center justify-between">
                    <div className="font-semibold text-slate-900">
                      {r.original_filename} {r.invoice_number ? `• #${r.invoice_number}` : ""}
                    </div>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-700">Score: {r.score}</span>
                      <span className={`rounded-full px-2 py-0.5 font-medium ${statusBadge(r.status)}`}>{r.status}</span>
                    </div>
                  </div>
                  <div className="mt-1 text-xs text-slate-600">
                    Supplier: {r.supplier_name || "-"} • Date: {r.invoice_date || "-"} • Total:{" "}
                    {r.total ? `${r.total} ${r.currency || ""}` : "-"}
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs text-slate-500">{r.snippet}</p>
                </div>
              ))}
            </div>
          </div>
        )}

        {activeTab === "cross-verify" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between rounded-xl border bg-white p-4 shadow-sm">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  PDF ↔ PDF & PDF ↔ Excel/CSV Reconciliation
                </h2>
                <p className="text-xs text-slate-500">
                  Matches normalized invoice numbers and fuzzy supplier names across uploaded documents and spreadsheets.
                </p>
              </div>
              <button
                onClick={() => loadCrossVerification(true)}
                disabled={crossLoading}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                {crossLoading ? "Verifying..." : "Run Cross-Verification"}
              </button>
            </div>

            <div className="space-y-2.5">
              {crossItems.length === 0 ? (
                <div className="rounded-xl border bg-white p-8 text-center text-xs text-slate-500">
                  No cross-verification comparisons yet. Upload multiple PDFs or an Excel/CSV ledger + PDFs and click Run Cross-Verification.
                </div>
              ) : (
                crossItems.map((item) => {
                  const srcDoc = docs.find((d) => d.id === item.source_document_id);
                  const tgtDoc = item.target_document_id ? docs.find((d) => d.id === item.target_document_id) : undefined;
                  return (
                    <div key={item.id} className="rounded-xl border bg-white p-4 shadow-sm">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                          {item.status === "matched" ? (
                            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                          ) : (
                            <AlertCircle className="h-4 w-4 text-amber-600" />
                          )}
                          <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-semibold uppercase text-slate-600">
                            {item.match_type.replace("_", " ↔ ")}
                          </span>
                          <button
                            type="button"
                            onClick={() => setSelectedDocId(item.source_document_id)}
                            className="text-teal-700 underline-offset-2 hover:underline"
                          >
                            {srcDoc?.original_filename || item.source_document_id.slice(0, 8)}
                          </button>
                          {tgtDoc && (
                            <>
                              <span className="text-slate-400">↔</span>
                              <button
                                type="button"
                                onClick={() => setSelectedDocId(tgtDoc.id)}
                                className="text-teal-700 underline-offset-2 hover:underline"
                              >
                                {tgtDoc.original_filename}
                              </button>
                            </>
                          )}
                          <span className="text-xs text-slate-500">Score: {item.match_score}</span>
                        </div>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                            item.status === "matched"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-amber-100 text-amber-800"
                          }`}
                        >
                          {item.status}
                        </span>
                      </div>
                      {item.discrepancies_json.length > 0 && (
                        <pre className="mt-2 overflow-auto rounded bg-slate-50 p-2.5 text-xs text-slate-700">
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
    </div>
  );
}
