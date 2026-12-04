import React, { useState } from "react";

const getTokenWeight = (t) => Number(t?.weight ?? t?.attention_weight ?? 0);

export default function TokenHeatmapView({ scanData }) {
  const [selectedToken, setSelectedToken] = useState(null);
  const [threshold, setThreshold] = useState(0.0);
  const [viewMode, setViewMode] = useState("badges"); // "badges" or "continuous"
  const [showRuleOverlay, setShowRuleOverlay] = useState(true);
  const [showArchModal, setShowArchModal] = useState(false);

  if (!scanData || !scanData.tokens || scanData.tokens.length === 0) {
    return (
      <div className="p-8 text-center bg-[#fcfdfd] rounded-[28px] border border-gray-100 text-gray-400">
        No token attention data available. Run an inspection to inspect the token heatmap.
      </div>
    );
  }

  const {
    tokens,
    inference_mode,
    model_latency_ms,
    latency_ms,
    inference_latency_ms,
    verdict_source,
    override_reason,
    model_version,
  } = scanData;

  const maxRawWeight = Math.max(...tokens.map(getTokenWeight), 1e-6);
  const maxWeightToken = tokens.reduce(
    (max, t) => (getTokenWeight(t) > getTokenWeight(max) ? t : max),
    tokens[0]
  );
  const ruleFlaggedCount = tokens.filter((t) => Boolean(t.rule_flagged)).length;

  // Color tier strictly reflects trained model attention share (never overwritten by rules)
  const getNormalizedShare = (t) => getTokenWeight(t) / maxRawWeight;

  const getBadgeStyle = (t) => {
    const share = getNormalizedShare(t);
    if (share >= 0.75) return "bg-red-50 text-red-700 border-red-200 shadow-xs";
    if (share >= 0.5) return "bg-orange-50 text-orange-700 border-orange-200";
    if (share >= 0.25) return "bg-amber-50 text-amber-700 border-amber-200";
    return "bg-gray-100 text-gray-700 border-gray-200";
  };

  const getHeatColor = (t) => {
    const share = getNormalizedShare(t);
    if (share >= 0.75) return "rgba(239, 68, 68, 0.25)";
    if (share >= 0.5) return "rgba(249, 115, 22, 0.2)";
    if (share >= 0.25) return "rgba(234, 179, 8, 0.15)";
    return "rgba(243, 244, 246, 0.8)";
  };

  const totalMs = latency_ms ?? inference_latency_ms ?? 0;

  return (
    <div className="bg-[#fcfdfd] rounded-[28px] border border-gray-100/90 p-6 shadow-sm space-y-5">
      {/* Header & Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-gray-100">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="w-2.5 h-2.5 rounded-full bg-black animate-pulse" />
            <h3 className="text-base font-extrabold text-gray-900 tracking-tight">
              {inference_mode === "onnx_student"
                ? "Student V2 Token & Guard Salience"
                : "Token-Level Attention Heatmap"}
            </h3>
            <span className="text-[10px] font-bold bg-gray-100 text-gray-700 px-2.5 py-0.5 rounded-full border border-gray-200">
              {inference_mode === "onnx_student"
                ? `v${model_version || "2.0.0"} · Standalone V2 Guard Salience (th 0.49)`
                : `v${model_version || "2.0.0"} · Trained Attention`}
            </span>
            {verdict_source && (
              <span
                className={`text-[10px] font-bold px-2.5 py-0.5 rounded-full border ${
                  verdict_source === "guard_override"
                    ? "bg-purple-50 text-purple-700 border-purple-200"
                    : "bg-emerald-50 text-emerald-700 border-emerald-200"
                }`}
              >
                {verdict_source === "guard_override" ? "Verdict: Guard Override" : "Verdict: Neural Model"}
              </span>
            )}
          </div>
          <p className="text-xs text-gray-400 mt-0.5">
            {inference_mode === "onnx_student"
              ? "Standalone Student V2 classifies from scheme/www.-canonicalized characters + 6 guard risk features (no Transformer attention weights); switch to Teacher Attention for α_t weights."
              : "Heatmap colors show raw Trained Fusion Attention weights (α_t); security guard hits are rendered separately as a toggleable overlay."}
          </p>
        </div>

        {/* View Switcher & Guard Overlay Toggle */}
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => setShowRuleOverlay(!showRuleOverlay)}
            className={`px-3 py-1.5 rounded-full text-xs font-bold border transition-all flex items-center gap-1.5 ${
              showRuleOverlay
                ? "bg-purple-600 text-white border-purple-600 shadow-xs"
                : "bg-white text-gray-600 border-gray-200 hover:bg-gray-50"
            }`}
          >
            <span>🛡️ Guard Overlay ({ruleFlaggedCount})</span>
          </button>

          <div className="flex items-center gap-2 bg-gray-100 px-3.5 py-1.5 rounded-full border border-gray-200">
            <span className="text-[11px] font-semibold text-gray-500">Min Weight ≥</span>
            <input
              type="range"
              min="0"
              max="0.5"
              step="0.05"
              value={threshold}
              onChange={(e) => setThreshold(parseFloat(e.target.value))}
              className="w-16 accent-black cursor-pointer h-1.5 bg-gray-300 rounded-lg"
            />
            <span className="text-[11px] font-mono font-bold text-gray-900 w-9">{(threshold * 100).toFixed(0)}%</span>
          </div>

          <div className="inline-flex rounded-full bg-gray-100 p-1 border border-gray-200">
            <button
              onClick={() => setViewMode("badges")}
              className={`px-3 py-1 text-xs font-bold rounded-full transition-all ${
                viewMode === "badges"
                  ? "bg-black text-white shadow-xs"
                  : "text-gray-500 hover:text-gray-900"
              }`}
            >
              Token Badges
            </button>
            <button
              onClick={() => setViewMode("continuous")}
              className={`px-3 py-1 text-xs font-bold rounded-full transition-all ${
                viewMode === "continuous"
                  ? "bg-black text-white shadow-xs"
                  : "text-gray-500 hover:text-gray-900"
              }`}
            >
              Inline Raw URL
            </button>
          </div>
        </div>
      </div>

      {verdict_source === "guard_override" && override_reason && (
        <div className="px-4 py-2.5 rounded-2xl bg-purple-50 border border-purple-200 text-xs text-purple-900 flex items-center justify-between gap-2">
          <span>
            <strong>Security Guard Override Active:</strong> {override_reason}
          </span>
          <span className="font-mono text-[11px] text-purple-700 shrink-0">
            Raw Model Prob: {((scanData.model_probability ?? scanData.phishing_probability) * 100).toFixed(1)}%
          </span>
        </div>
      )}

      {/* Main Heatmap Canvas */}
      {viewMode === "badges" ? (
        <div className="bg-white p-5 rounded-[22px] border border-gray-100 min-h-[140px] flex flex-wrap items-center gap-2 shadow-xs">
          {tokens.map((t, idx) => {
            const w = getTokenWeight(t);
            const isFaded = w < threshold;
            const isSelected = selectedToken && selectedToken.index === t.index;
            const hasRuleOverlay = showRuleOverlay && Boolean(t.rule_flagged);
            return (
              <button
                key={idx}
                onClick={() => setSelectedToken(t)}
                className={`group relative inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full font-mono text-xs border transition-all duration-150 ${getBadgeStyle(
                  t
                )} ${
                  isFaded ? "opacity-35 hover:opacity-80 scale-95" : "scale-100 hover:scale-105"
                } ${
                  hasRuleOverlay ? "ring-2 ring-purple-500 ring-offset-1" : ""
                } ${isSelected ? "ring-2 ring-black ring-offset-2 ring-offset-white" : ""}`}
                title={
                  hasRuleOverlay
                    ? `Model Weight: ${(w * 100).toFixed(1)}% | Guard Overlay: ${(t.rule_reasons || []).join("; ")}`
                    : `${inference_mode === "onnx_student" ? "Student V2 Guard Salience" : "Trained Model Attention Weight"}: ${(w * 100).toFixed(1)}%`
                }
              >
                <span className="font-semibold">{t.token}</span>
                <span className="text-[10px] opacity-75 font-mono">
                  {(w * 100).toFixed(1)}%
                </span>
                {hasRuleOverlay && (
                  <span
                    className="text-[9px] font-sans font-black px-1.5 py-0.2 rounded-full bg-purple-600 text-white"
                    title="Separate Rule Guard Overlay"
                  >
                    RULE
                  </span>
                )}
              </button>
            );
          })}
        </div>
      ) : (
        <div className="bg-white p-5 rounded-[22px] border border-gray-100 min-h-[140px] font-mono text-sm leading-relaxed break-all select-all shadow-xs text-gray-800">
          {tokens.map((t, idx) => {
            const w = getTokenWeight(t);
            const isSelected = selectedToken && selectedToken.index === t.index;
            const hasRuleOverlay = showRuleOverlay && Boolean(t.rule_flagged);
            return (
              <span
                key={idx}
                onClick={() => setSelectedToken(t)}
                style={{ backgroundColor: getHeatColor(t) }}
                className={`cursor-pointer px-1 py-0.5 rounded transition-colors ${
                  hasRuleOverlay ? "border-b-2 border-dashed border-purple-600" : ""
                } ${isSelected ? "ring-2 ring-black" : "hover:brightness-95"}`}
                title={`Token: ${t.token} | ${inference_mode === "onnx_student" ? "Student Guard Salience" : "Model Attention"}: ${(w * 100).toFixed(1)}%${
                  hasRuleOverlay ? " | Guard Rule Flagged" : ""
                }`}
              >
                {t.token}
              </span>
            );
          })}
        </div>
      )}

      {/* Heatmap Legend */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-gray-500 pt-2 border-t border-gray-100">
        <div className="flex flex-wrap items-center gap-4">
          <span className="text-gray-400 font-semibold">
            {inference_mode === "onnx_student" ? "Student V2 Token Salience:" : "Trained Model Attention Share:"}
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span className="w-2.5 h-2.5 rounded-full bg-red-500" />
            <span className="text-red-700">Peak (≥75% max)</span>
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span className="w-2.5 h-2.5 rounded-full bg-orange-500" />
            <span className="text-orange-700">High (50-75%)</span>
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span className="w-2.5 h-2.5 rounded-full bg-amber-500" />
            <span className="text-amber-700">Moderate (25-50%)</span>
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium">
            <span className="px-1.5 py-0.2 rounded-full bg-purple-600 text-white text-[9px] font-black">RULE</span>
            <span className="text-purple-700">Separate Rule Guard Overlay</span>
          </span>
        </div>

        <div className="text-xs text-gray-500 font-medium">
          Peak model token:{" "}
          <span className="font-mono text-red-700 font-bold bg-red-50 px-2 py-0.5 rounded-full border border-red-200">
            {maxWeightToken?.token} ({(getTokenWeight(maxWeightToken) * 100).toFixed(1)}%)
          </span>
        </div>
      </div>

      {/* Side-by-Side Model Mode Comparison (Teacher Attention vs ONNX Student) */}
      <div className="bg-white rounded-[22px] p-4 border border-gray-100 shadow-xs space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2.5 border-b border-gray-100">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xs font-black text-gray-900 uppercase tracking-wide">
              ⚡ Inference Mode & Measured Latency Breakdown
            </span>
            {model_latency_ms !== undefined && model_latency_ms !== null && (
              <span className="text-[10px] bg-gray-100 text-gray-800 px-2.5 py-0.5 rounded-full font-mono font-bold border border-gray-200">
                Model: {model_latency_ms} ms / E2E Total: {totalMs} ms
              </span>
            )}
          </div>
          <button
            onClick={() => setShowArchModal(!showArchModal)}
            className="text-xs font-bold text-gray-600 hover:text-black flex items-center gap-1 self-start sm:self-auto cursor-pointer"
          >
            <span>{showArchModal ? "Hide Layer Specs ▲" : "View Full Layer Specs ▼"}</span>
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {/* Mode 1: Teacher Model */}
          <div
            className={`p-3.5 rounded-xl border transition-all ${
              inference_mode === "teacher_attention"
                ? "bg-black text-white border-black shadow-sm"
                : "bg-gray-50 text-gray-800 border-gray-200"
            }`}
          >
            <div className="flex items-center justify-between pb-1.5 border-b border-white/20">
              <span className="font-extrabold flex items-center gap-1.5">
                <span>🧠</span>
                <span>Teacher Model (Full Attention)</span>
              </span>
              {inference_mode === "teacher_attention" && (
                <span className="text-[9px] bg-emerald-500 text-white font-black px-2 py-0.5 rounded-full">
                  CURRENT SCAN
                </span>
              )}
            </div>
            <div className="mt-2 space-y-1 text-[11px] opacity-90">
              <p>• <strong>Multi-Embedding:</strong> Word2Vec + FastText + GloVe (300d) + BERT/RoBERTa/GPT-2/XLM-R PCA (176d) = 476d + Aux(6)</p>
              <p>• <strong>Attention:</strong> Scaled Dot-Product Fusion Attention Q, K, V (raw α_t)</p>
              <p>• <strong>Measured CPU Benchmark:</strong> 4.43 ms model forward (2.08 MB, ~3.60 s E2E HF) | 99.97% Acc / 99.95% F1 (test.csv)</p>
            </div>
          </div>

          {/* Mode 2: Student ONNX Model */}
          <div
            className={`p-3.5 rounded-xl border transition-all ${
              inference_mode === "onnx_student"
                ? "bg-black text-white border-black shadow-sm"
                : "bg-gray-50 text-gray-800 border-gray-200"
            }`}
          >
            <div className="flex items-center justify-between pb-1.5 border-b border-white/20">
              <span className="font-extrabold flex items-center gap-1.5">
                <span>⚡</span>
                <span>Standalone Student V2 (ONNX INT8, Deployed)</span>
              </span>
              {inference_mode === "onnx_student" && (
                <span className="text-[9px] bg-emerald-500 text-white font-black px-2 py-0.5 rounded-full">
                  CURRENT SCAN
                </span>
              )}
            </div>
            <div className="mt-2 space-y-1 text-[11px] opacity-90">
              <p>• <strong>Distillation:</strong> Paper Teacher logits + hostname-disjoint ext dev data, scheme/www. canonicalization (th 0.49)</p>
              <p>• <strong>Quantization:</strong> Dynamic QUInt8 (`standalone_student_v2_int8.onnx`, 42,469 B / 35.1K params)</p>
              <p>• <strong>Measured Benchmarks:</strong> 0.96 ms E2E CPU (0.59 ms WASM) | 90.40% test · 89.54% ext · 79.14% fresh Acc</p>
            </div>
          </div>
        </div>

        {/* Expandable Layer-by-Layer Architectural Pipeline Specs */}
        {showArchModal && (
          <div className="mt-2 p-4 bg-gray-50 rounded-xl border border-gray-200 text-xs text-gray-700 space-y-2">
            <span className="font-bold text-gray-900 block">🔬 Neural Pipeline Flow (TrackPhish Enhanced v2.0.0):</span>
            <div className="font-mono text-[11px] bg-white p-3 rounded-lg border border-gray-200 space-y-1 overflow-x-auto">
              <div>[Input URL] ➔ Validation (≤2048 chars, http/https) + Delimiter-Preserving Tokenization</div>
              <div>[Static Space] ➔ Word2Vec (100d) + FastText Subwords (100d) + Co-occurrence GloVe (100d)</div>
              <div>[Transformer Space] ➔ BERT (43d) + RoBERTa (43d) + GPT-2 (42d) + XLM-R (44d) via train-only PCA (176d)</div>
              <div>[Concatenation] ➔ Fused Tensor E [128 × 476-dim] + 6-dim Aux Risk Vector</div>
              <div>[Fusion Attention] ➔ Masked Scaled Dot-Product Softmax((Q · K^T) / √d_k) · V (Model Token Weights α_t)</div>
              <div>[Security Guard Overlay] ➔ Homoglyph IDN, Free-Host Path &amp; Lexical Entropy via unified make_url_decision()</div>
              <div>[Deployed Edge Student V2] ➔ Canonicalized Char-CNN + Aux(6) exported to ONNX INT8 (`42,469 B`, `0.96 ms` CPU)</div>
            </div>
          </div>
        )}
      </div>

      {/* Selected Token Inspector Card */}
      {selectedToken && (
        <div className="p-5 rounded-[22px] bg-white border border-gray-200 shadow-sm animate-in fade-in duration-200">
          <div className="flex items-center justify-between pb-3 border-b border-gray-100">
            <div className="flex items-center gap-2">
              <span className="text-[10px] uppercase tracking-wider text-gray-400 font-extrabold">
                Inspected Token
              </span>
              <span className="font-mono text-xs font-bold text-gray-900 bg-gray-100 px-2.5 py-0.5 rounded-full border border-gray-200">
                "{selectedToken.token}"
              </span>
            </div>
            <button
              onClick={() => setSelectedToken(null)}
              className="text-gray-400 hover:text-gray-800 text-xs px-2.5 py-1 bg-gray-100 hover:bg-gray-200 rounded-full font-semibold transition-colors"
            >
              ✕ Close
            </button>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-3 text-xs">
            <div>
              <span className="text-gray-400 block text-[11px]">Category</span>
              <span className="font-bold text-gray-800 capitalize">{selectedToken.category}</span>
            </div>
            <div>
              <span className="text-gray-400 block text-[11px]">
                {inference_mode === "onnx_student" ? "Student Guard Salience" : "Trained Attention Weight"}
              </span>
              <span className="font-mono font-bold text-gray-900">
                {getTokenWeight(selectedToken).toFixed(4)} ({(getTokenWeight(selectedToken) * 100).toFixed(1)}%)
              </span>
            </div>
            <div>
              <span className="text-gray-400 block text-[11px]">Char Span</span>
              <span className="font-mono text-gray-700">
                [{selectedToken.start} : {selectedToken.end}]
              </span>
            </div>
            <div>
              <span className="text-gray-400 block text-[11px]">Guard Rule Overlay</span>
              <span className={`font-bold ${selectedToken.rule_flagged ? "text-purple-700" : "text-gray-500"}`}>
                {selectedToken.rule_flagged ? `Flagged (${selectedToken.rule_severity || "high"})` : "None"}
              </span>
            </div>
          </div>

          <div className="mt-3 pt-3 border-t border-gray-100 space-y-2">
            <div>
              <span className="text-[10px] text-gray-400 block mb-1 font-semibold uppercase">
                Trained Model Attention Note:
              </span>
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-gray-100 text-gray-800 border border-gray-200 text-xs font-medium">
                <span className="w-1.5 h-1.5 rounded-full bg-black" />
                Raw Softmax Attention α_t = {getTokenWeight(selectedToken).toFixed(4)} (Heatmap tier: {selectedToken.heat_tier})
              </span>
            </div>

            {selectedToken.rule_flagged && (selectedToken.rule_reasons || []).length > 0 && (
              <div>
                <span className="text-[10px] text-purple-600 block mb-1 font-semibold uppercase">
                  Separate Rule-Highlighted Overlay:
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {selectedToken.rule_reasons.map((r, i) => (
                    <span
                      key={i}
                      className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-purple-50 text-purple-800 border border-purple-200 text-xs font-medium"
                    >
                      <span className="w-1.5 h-1.5 rounded-full bg-purple-600" />
                      {r}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
