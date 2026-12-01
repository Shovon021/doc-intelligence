"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, Eye, Plus, RefreshCw, Save, Trash2, X } from "lucide-react";
import {
  API_PROXY_BASE,
  DocumentDetail,
  ExtractedRecord,
  getDocumentDetail,
  reprocessDocument,
  saveCorrection,
} from "@/lib/api";

interface Props {
  documentId: string;
  onClose: () => void;
  onUpdated: () => void;
}

interface EditableLineItem {
  description: string;
  quantity: string;
  unit_price: string;
  total: string;
  source_evidence: string | null;
}

export default function DocumentInspector({ documentId, onClose, onUpdated }: Props) {
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [activeRecordIdx, setActiveRecordIdx] = useState(0);
  const [formState, setFormState] = useState<Record<string, string>>({});
  const [lineItems, setLineItems] = useState<EditableLineItem[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [leftView, setLeftView] = useState<"both" | "preview" | "text">("both");
  const [zoomScale, setZoomScale] = useState<number | null>(null); // null = Fit to Box

  const loadDetail = async () => {
    setLoading(true);
    try {
      const data = await getDocumentDetail(documentId);
      setDoc(data);
      const rec = data.records[activeRecordIdx] || data.records[0];
      if (rec) syncForm(rec);
    } finally {
      setLoading(false);
    }
  };

  const syncForm = (rec: ExtractedRecord) => {
    setFormState({
      invoice_number: rec.invoice_number ?? "",
      invoice_date: rec.invoice_date ?? "",
      supplier_name: rec.supplier_name ?? "",
      customer_name: rec.customer_name ?? "",
      subtotal: rec.subtotal ?? "",
      tax: rec.tax ?? "",
      discount: rec.discount ?? "",
      shipping: rec.shipping ?? "",
      rounding: rec.rounding ?? "",
      total: rec.total ?? "",
      currency: rec.currency ?? "",
    });
    setLineItems(
      (rec.line_items_json || []).map((li) => ({
        description: li.description != null ? String(li.description) : "",
        quantity: li.quantity != null ? String(li.quantity) : "",
        unit_price: li.unit_price != null ? String(li.unit_price) : "",
        total: li.total != null ? String(li.total) : "",
        source_evidence: li.source_evidence ?? null,
      })),
    );
  };

  useEffect(() => {
    loadDetail();
  }, [documentId]);

  const currentRecord = doc?.records[activeRecordIdx];

  const handleSave = async (markVerified: boolean) => {
    if (!doc || !currentRecord) return;
    setSaving(true);
    setMessage(null);
    try {
      const payload: Record<string, unknown> = {
        invoice_number: formState.invoice_number || null,
        invoice_date: formState.invoice_date || null,
        supplier_name: formState.supplier_name || null,
        customer_name: formState.customer_name || null,
        subtotal: formState.subtotal || null,
        tax: formState.tax || null,
        discount: formState.discount || null,
        shipping: formState.shipping || null,
        rounding: formState.rounding || null,
        total: formState.total || null,
        currency: formState.currency || null,
        line_items: lineItems.map((li) => ({
          description: li.description.trim() || null,
          quantity: li.quantity.trim() || null,
          unit_price: li.unit_price.trim() || null,
          total: li.total.trim() || null,
          source_evidence: li.source_evidence || null,
        })),
        mark_verified: markVerified,
        actor: "reviewer_ui",
      };
      await saveCorrection(doc.id, currentRecord.id, payload);
      await loadDetail();
      onUpdated();
      setMessage("Saved correction and re-ran validation.");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Failed to save correction");
    } finally {
      setSaving(false);
    }
  };

  const handleReprocess = async () => {
    if (!doc) return;
    await reprocessDocument(doc.id);
    onUpdated();
    await loadDetail();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="flex h-[90vh] w-full max-w-6xl flex-col overflow-hidden rounded-lg border border-neutral-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-neutral-200 bg-neutral-950 px-6 py-3.5 text-white">
          <div>
            <h2 className="text-base font-semibold text-white">
              {doc?.original_filename || "Loading document..."}
            </h2>
            {doc && (
              <p className="text-xs text-neutral-400">
                Type: {doc.file_type.toUpperCase()} • Pages: {doc.processed_pages}/{doc.page_count} • Status:{" "}
                <span className="font-medium text-white">{doc.status}</span>
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            {doc && (
              <button
                onClick={handleReprocess}
                className="inline-flex items-center gap-1.5 rounded-md border border-neutral-700 bg-neutral-900 px-3 py-1.5 text-xs font-medium text-neutral-100 hover:bg-neutral-800"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Reprocess
              </button>
            )}
            <button onClick={onClose} className="rounded-md p-1.5 text-neutral-400 hover:bg-neutral-800 hover:text-white">
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {loading || !doc ? (
          <div className="flex flex-1 items-center justify-center text-sm text-neutral-500">Loading document details...</div>
        ) : (
          <div className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-2">
            {/* Left pane: Original File Preview + Extracted Page Text */}
            <div className="flex flex-col overflow-y-auto border-r border-neutral-200 bg-neutral-50 p-5">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-1.5 text-sm font-semibold text-neutral-800">
                  <Eye className="h-4 w-4 text-neutral-700" />
                  Document View & OCR Text ({doc.pages.length})
                </h3>
                <div className="flex rounded-md border border-neutral-200 bg-white p-0.5 text-[11px]">
                  {(["both", "preview", "text"] as const).map((mode) => (
                    <button
                      key={mode}
                      onClick={() => setLeftView(mode)}
                      className={`rounded px-2 py-0.5 capitalize ${leftView === mode ? "bg-neutral-950 text-white" : "text-neutral-600 hover:bg-neutral-100"
                        }`}
                    >
                      {mode}
                    </button>
                  ))}
                </div>
              </div>

              {leftView !== "text" && (
                <div className="mb-4 shrink-0 overflow-hidden rounded-lg border bg-white">
                  {["jpg", "jpeg", "png", "webp"].includes(doc.file_type.toLowerCase()) ? (
                    <>
                      <div className="flex items-center justify-between border-b bg-slate-50 px-3 py-1.5 text-[11px] text-slate-600">
                        <span>Image Preview</span>
                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() =>
                              setZoomScale((z) => (z === null ? 1.0 : Math.max(0.5, Number((z - 0.25).toFixed(2)))))
                            }
                            className="rounded border bg-white px-2 py-0.5 font-semibold hover:bg-slate-100"
                            title="Zoom Out"
                          >
                            −
                          </button>
                          <span className="min-w-[3.2rem] text-center font-mono text-[11px]">
                            {zoomScale === null ? "Fit" : `${Math.round(zoomScale * 100)}%`}
                          </span>
                          <button
                            onClick={() =>
                              setZoomScale((z) => (z === null ? 1.5 : Math.min(3.5, Number((z + 0.25).toFixed(2)))))
                            }
                            className="rounded border bg-white px-2 py-0.5 font-semibold hover:bg-slate-100"
                            title="Zoom In"
                          >
                            +
                          </button>
                          <button
                            onClick={() => setZoomScale(null)}
                            className="rounded border bg-white px-2 py-0.5 hover:bg-slate-100"
                          >
                            Fit
                          </button>
                        </div>
                      </div>
                      <div
                        className={`overflow-auto bg-slate-100 p-2 ${
                          leftView === "preview" ? "h-[62vh]" : "h-72"
                        }`}
                      >
                        <img
                          src={`${API_PROXY_BASE}/api/documents/${encodeURIComponent(doc.id)}/file`}
                          alt={doc.original_filename}
                          style={zoomScale === null ? undefined : { width: `${zoomScale * 100}%`, maxWidth: "none" }}
                          className={
                            zoomScale === null
                              ? "mx-auto h-full w-full object-contain"
                              : "mx-auto h-auto max-w-none"
                          }
                        />
                      </div>
                    </>
                  ) : doc.file_type.toLowerCase() === "pdf" ? (
                    <iframe
                      src={`${API_PROXY_BASE}/api/documents/${encodeURIComponent(doc.id)}/file`}
                      title={doc.original_filename}
                      className={`w-full border-0 ${leftView === "preview" ? "h-[65vh]" : "h-80"}`}
                    />
                  ) : ["xlsx", "xls", "csv"].includes(doc.file_type.toLowerCase()) && doc.spreadsheet_rows_json ? (
                    <div>
                      <div className="flex items-center justify-between border-b bg-slate-50 px-3 py-1.5 text-[11px] text-slate-600">
                        <span>Spreadsheet Table Preview ({doc.spreadsheet_rows_json.length} rows)</span>
                        <a
                          href={`${API_PROXY_BASE}/api/documents/${encodeURIComponent(doc.id)}/file`}
                          target="_blank"
                          rel="noreferrer"
                          className="font-medium text-teal-700 underline"
                        >
                          Download .{doc.file_type}
                        </a>
                      </div>
                      <div className={`overflow-auto ${leftView === "preview" ? "h-[62vh]" : "h-72"}`}>
                        <table className="w-full text-left text-[11px]">
                          <thead className="sticky top-0 bg-slate-100 text-slate-600">
                            <tr>
                              <th className="px-2 py-1.5">Sheet</th>
                              <th className="px-2 py-1.5">Invoice #</th>
                              <th className="px-2 py-1.5">Date</th>
                              <th className="px-2 py-1.5">Supplier</th>
                              <th className="px-2 py-1.5">Total</th>
                              <th className="px-2 py-1.5">Curr</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y">
                            {doc.spreadsheet_rows_json.map((row, idx) => (
                              <tr key={idx} className="hover:bg-slate-50">
                                <td className="px-2 py-1 text-slate-500">{String(row.sheet_name ?? "-")}</td>
                                <td className="px-2 py-1 font-medium">{String(row.invoice_number ?? "-")}</td>
                                <td className="px-2 py-1">{String(row.invoice_date ?? "-")}</td>
                                <td className="px-2 py-1">{String(row.supplier_name ?? "-")}</td>
                                <td className="px-2 py-1 font-medium">{String(row.total ?? "-")}</td>
                                <td className="px-2 py-1">{String(row.currency ?? "-")}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between p-3 text-xs text-slate-600">
                      <span>Inline preview not supported for `.{doc.file_type}` files.</span>
                      <a
                        href={`${API_PROXY_BASE}/api/documents/${encodeURIComponent(doc.id)}/file`}
                        target="_blank"
                        rel="noreferrer"
                        className="font-medium text-teal-700 underline"
                      >
                        Download / Open File
                      </a>
                    </div>
                  )}
                </div>
              )}

              {doc.error_message && (
                <div className="mb-4 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700">
                  <strong>{doc.error_code}:</strong> {doc.error_message}
                </div>
              )}
              {leftView !== "preview" && (
                <div className="space-y-3">
                  {doc.pages.map((p) => (
                    <div key={p.page_number} className="rounded-lg border bg-white p-3">
                      <div className="mb-1.5 flex items-center justify-between text-xs text-slate-500">
                        <span className="font-medium text-slate-700">Page / Sheet {p.page_number}</span>
                        <span>
                          Method: {p.extraction_method}
                          {p.ocr_confidence !== null ? ` • Conf: ${(p.ocr_confidence * 100).toFixed(0)}%` : ""}
                        </span>
                      </div>
                      <pre className="max-h-56 overflow-auto whitespace-pre-wrap font-mono text-xs text-slate-700">
                        {p.raw_text || "(No text extracted)"}
                      </pre>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Right pane: Structured Records, Validation & History */}
            <div className="flex flex-col overflow-y-auto p-5">
              {doc.records.length > 1 && (
                <div className="mb-4 flex flex-wrap gap-2">
                  {doc.records.map((r, i) => (
                    <button
                      key={r.id}
                      onClick={() => {
                        setActiveRecordIdx(i);
                        syncForm(r);
                      }}
                      className={`rounded-md px-2.5 py-1 text-xs font-medium ${i === activeRecordIdx
                          ? "bg-neutral-950 text-white"
                          : "border border-neutral-300 bg-white text-neutral-700 hover:bg-neutral-50"
                        }`}
                    >
                      Segment #{i + 1} (p.{r.page_start}-{r.page_end})
                    </button>
                  ))}
                </div>
              )}

              {currentRecord ? (
                <>
                  {/* Validation Issues */}
                  <div className="mb-4">
                    {currentRecord.validation_issues.length === 0 ? (
                      <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                        <CheckCircle2 className="h-4 w-4" />
                        All validation & grounding checks passed.
                      </div>
                    ) : (
                      <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
                          <AlertTriangle className="h-4 w-4" />
                          Validation & Grounding Flags ({currentRecord.validation_issues.length})
                        </div>
                        {currentRecord.validation_issues.map((issue) => (
                          <div key={issue.id} className="text-xs text-amber-800">
                            <span className="font-mono font-semibold">[{issue.rule_code}]</span> {issue.message}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Editable Fields */}
                  <div className="grid grid-cols-2 gap-3">
                    {[
                      ["invoice_number", "Invoice Number"],
                      ["invoice_date", "Invoice Date (YYYY-MM-DD)"],
                      ["supplier_name", "Supplier Name"],
                      ["customer_name", "Customer Name"],
                      ["subtotal", "Subtotal"],
                      ["tax", "Tax"],
                      ["discount", "Discount"],
                      ["shipping", "Shipping"],
                      ["rounding", "Rounding"],
                      ["total", "Total"],
                      ["currency", "Currency"],
                    ].map(([key, label]) => (
                      <div key={key}>
                        <label className="mb-1 block text-xs font-medium text-slate-600">{label}</label>
                        <input
                          value={formState[key] ?? ""}
                          onChange={(e) => setFormState((prev) => ({ ...prev, [key]: e.target.value }))}
                          className="w-full rounded-md border border-neutral-300 px-2.5 py-1.5 text-sm focus:border-neutral-900 focus:outline-none"
                        />
                        {currentRecord.source_evidence_json?.[key] && (
                          <p className="mt-0.5 truncate text-[11px] text-slate-400" title={currentRecord.source_evidence_json[key] || ""}>
                            Evidence: &ldquo;{currentRecord.source_evidence_json[key]}&rdquo;
                          </p>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Editable Line Items */}
                  <div className="mt-4">
                    <div className="mb-2 flex items-center justify-between">
                      <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Line Items ({lineItems.length})
                      </h4>
                      <button
                        type="button"
                        onClick={() =>
                          setLineItems((prev) => [
                            ...prev,
                            { description: "", quantity: "", unit_price: "", total: "", source_evidence: "manual_entry" },
                          ])
                        }
                        className="inline-flex items-center gap-1 rounded border border-neutral-300 bg-white px-2 py-0.5 text-[11px] font-medium text-neutral-800 hover:bg-neutral-100"
                      >
                        <Plus className="h-3 w-3" /> Add Item
                      </button>
                    </div>
                    {lineItems.length > 0 ? (
                      <div className="overflow-x-auto rounded-lg border">
                        <table className="w-full text-left text-xs">
                          <thead className="bg-slate-50 text-slate-600">
                            <tr>
                              <th className="px-2 py-2">Description</th>
                              <th className="w-16 px-2 py-2">Qty</th>
                              <th className="w-24 px-2 py-2">Unit Price</th>
                              <th className="w-24 px-2 py-2">Total</th>
                              <th className="w-8 px-1 py-2"></th>
                            </tr>
                          </thead>
                          <tbody className="divide-y">
                            {lineItems.map((li, idx) => (
                              <tr key={idx}>
                                <td className="px-1.5 py-1">
                                  <input
                                    value={li.description}
                                    onChange={(e) =>
                                      setLineItems((prev) =>
                                        prev.map((row, rIdx) => (rIdx === idx ? { ...row, description: e.target.value } : row)),
                                      )
                                    }
                                    placeholder="Item description"
                                    className="w-full rounded border border-slate-200 px-1.5 py-1 text-xs focus:border-teal-500 focus:outline-none"
                                  />
                                </td>
                                <td className="px-1.5 py-1">
                                  <input
                                    value={li.quantity}
                                    onChange={(e) =>
                                      setLineItems((prev) =>
                                        prev.map((row, rIdx) => (rIdx === idx ? { ...row, quantity: e.target.value } : row)),
                                      )
                                    }
                                    placeholder="1"
                                    className="w-full rounded border border-slate-200 px-1.5 py-1 text-xs focus:border-teal-500 focus:outline-none"
                                  />
                                </td>
                                <td className="px-1.5 py-1">
                                  <input
                                    value={li.unit_price}
                                    onChange={(e) =>
                                      setLineItems((prev) =>
                                        prev.map((row, rIdx) => (rIdx === idx ? { ...row, unit_price: e.target.value } : row)),
                                      )
                                    }
                                    placeholder="0.00"
                                    className="w-full rounded border border-slate-200 px-1.5 py-1 text-xs focus:border-teal-500 focus:outline-none"
                                  />
                                </td>
                                <td className="px-1.5 py-1">
                                  <input
                                    value={li.total}
                                    onChange={(e) =>
                                      setLineItems((prev) =>
                                        prev.map((row, rIdx) => (rIdx === idx ? { ...row, total: e.target.value } : row)),
                                      )
                                    }
                                    placeholder="0.00"
                                    className="w-full rounded border border-slate-200 px-1.5 py-1 text-xs font-medium focus:border-teal-500 focus:outline-none"
                                  />
                                </td>
                                <td className="px-1 py-1 text-center">
                                  <button
                                    type="button"
                                    onClick={() => setLineItems((prev) => prev.filter((_, rIdx) => rIdx !== idx))}
                                    className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                                    title="Remove item"
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="rounded-lg border border-dashed px-3 py-2 text-xs text-slate-400">
                        No line items extracted yet. Click &ldquo;Add Item&rdquo; to enter line items manually.
                      </p>
                    )}
                  </div>

                  {message && (
                    <p className="mt-3 text-xs font-medium text-neutral-900">{message}</p>
                  )}

                  <div className="mt-4 flex flex-wrap gap-2">
                    <button
                      disabled={saving}
                      onClick={() => handleSave(false)}
                      className="inline-flex items-center gap-1.5 rounded-md bg-neutral-950 px-4 py-2 text-xs font-semibold text-white hover:bg-neutral-800 disabled:opacity-50"
                    >
                      <Save className="h-3.5 w-3.5" /> Save & Re-Validate
                    </button>
                    <button
                      disabled={saving}
                      onClick={() => handleSave(true)}
                      className="inline-flex items-center gap-1.5 rounded-md border border-neutral-900 bg-white px-4 py-2 text-xs font-semibold text-neutral-950 hover:bg-neutral-100 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Save & Mark Verified
                    </button>
                  </div>
                </>
              ) : (
                <div className="space-y-3">
                  {doc.spreadsheet_rows_json ? (
                    <div className="rounded-md border border-neutral-200 bg-neutral-50 p-4 text-xs text-neutral-700">
                      <p className="font-semibold text-neutral-950">
                        Excel / CSV Master Ledger ({doc.spreadsheet_rows_json.length} rows mapped)
                      </p>
                      <p className="mt-1 text-neutral-600">
                        This workbook is parsed with fuzzy header matching, indexed for keyword/semantic search, and used in{" "}
                        <strong>Cross-Verification (PDF &amp; Excel)</strong> to automatically match and flag discrepancies against uploaded PDF/image invoices.
                      </p>
                    </div>
                  ) : (
                    <div className="rounded-md border border-neutral-200 bg-neutral-50 p-4 text-xs text-neutral-600">
                      No structured invoice segments extracted for this document.
                    </div>
                  )}
                </div>
              )}

              {/* Processing Audit History */}
              <div className="mt-6 border-t pt-4">
                <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  <Clock className="h-3.5 w-3.5" /> Processing & Audit History
                </h4>
                <div className="space-y-1.5">
                  {doc.history.map((h) => (
                    <div key={h.id} className="flex items-center justify-between text-xs text-slate-600">
                      <span>
                        <span className="font-medium text-slate-800">{h.event_type}</span> ({h.actor})
                      </span>
                      <span className="text-[11px] text-slate-400">
                        {new Date(h.created_at).toLocaleString()}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
