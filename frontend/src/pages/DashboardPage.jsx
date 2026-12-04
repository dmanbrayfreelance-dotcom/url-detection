import React, { useState, useEffect } from "react";
import { getAnalyticsOverview, getAuditLogs, getModelBenchmarks } from "../api/trackphishApi";

const BrandLogo = ({ brand }) => {
  const b = (brand || "").toLowerCase();
  if (b.includes("google")) {
    return (
      <div className="w-5 h-5 rounded-full bg-white shadow-xs flex items-center justify-center p-0.5 border border-gray-100">
        <span className="text-[10px] font-black text-blue-600">G</span>
      </div>
    );
  }
  if (b.includes("amazon")) {
    return (
      <div className="w-5 h-5 rounded-full bg-white shadow-xs flex items-center justify-center text-[11px] font-black text-black border border-gray-100">
        a
      </div>
    );
  }
  if (b.includes("paypal")) {
    return (
      <div className="w-5 h-5 rounded-full bg-blue-50 flex items-center justify-center text-[10px] font-black text-[#003087]">
        P
      </div>
    );
  }
  return (
    <div className="w-5 h-5 rounded-full bg-gray-100 flex items-center justify-center text-[10px] font-bold text-gray-700">
      {brand ? brand[0].toUpperCase() : "U"}
    </div>
  );
};

export default function DashboardPage({ onNavigate, onQuickScan }) {
  const [analytics, setAnalytics] = useState(null);
  const [benchmarks, setBenchmarks] = useState(null);
  const [recentScans, setRecentScans] = useState([]);
  const [filterStatus, setFilterStatus] = useState("all");
  const [loadError, setLoadError] = useState(null);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    setLoadError(null);
    try {
      const [a, logs, bench] = await Promise.all([
        getAnalyticsOverview(),
        getAuditLogs(10, 0),
        getModelBenchmarks().catch(() => null),
      ]);
      setAnalytics(a);
      setRecentScans(logs);
      setBenchmarks(bench);
    } catch (e) {
      console.warn("Failed to load dashboard data:", e);
      setLoadError(e.message || "Backend API unreachable");
    }
  };

  const filteredScans = recentScans.filter((s) => {
    if (filterStatus === "phishing") return s.verdict === "phishing" || s.is_phishing;
    if (filterStatus === "legitimate") return s.verdict === "legitimate" && !s.is_phishing;
    return true;
  });

  const evalData = benchmarks?.evaluation;
  const distillData = benchmarks?.distillation_benchmark;
  const v2Data = benchmarks?.standalone_student_v2;
  const v2Test = v2Data?.splits?.test?.v2_standalone_int8_val_th;
  const v2Ext = v2Data?.splits?.external_benchmark?.v2_standalone_int8_val_th;
  const v2Fresh = v2Data?.splits?.fresh_external_benchmark?.v2_standalone_int8_val_th;
  const v2Lat = v2Data?.e2e_cpu_latency_int8;
  const ourEnh = evalData?.models?.trackphish_teacher_enhanced;
  const ourGuard = evalData?.models?.trackphish_teacher_enhanced_with_guards;
  const ourStudentFp32 = distillData?.variants?.student_onnx_fp32;
  const ourStudentInt8 = distillData?.variants?.student_onnx_int8;
  const ourTeacherBench = distillData?.variants?.teacher_pytorch;
  const ourBaseline = evalData?.models?.baseline_tfidf_lr;
  const ieeePaper = evalData?.ieee_paper_reported;

  const dbStatus = analytics?.db_status;
  const vectorMap = {};
  (analytics?.top_attack_vectors || []).forEach((v) => {
    vectorMap[v.vector] = v.count;
  });

  const pct = (val) => (typeof val === "number" ? `${(val * 100).toFixed(2)}%` : "—");

  return (
    <div className="space-y-6">
      {/* Visible Storage Fallback / Connection Banner (Task 8.3) */}
      {loadError ? (
        <div className="p-4 rounded-2xl bg-red-50 border border-red-200 text-xs text-red-800 flex items-center justify-between gap-3">
          <span>
            <strong>Backend Unreachable:</strong> {loadError}. Start the FastAPI server (`uvicorn backend.main:app`) to view live metrics.
          </span>
          <button
            onClick={loadData}
            className="px-3 py-1 rounded-full bg-red-600 text-white font-bold hover:bg-red-700 shrink-0"
          >
            Retry
          </button>
        </div>
      ) : dbStatus?.using_in_memory_fallback ? (
        <div className="p-3.5 rounded-2xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2">
          <span>
            <strong>Temporary In-Memory Storage Active:</strong> {dbStatus.storage_warning || "MongoDB Atlas unreachable; scan logs, batch jobs, and feedback are buffered in memory until Atlas connectivity is restored."}
          </span>
          <span className="font-mono text-[11px] bg-amber-100 px-2.5 py-0.5 rounded-full font-bold border border-amber-300">
            Backend: {dbStatus.backend}
          </span>
        </div>
      ) : dbStatus?.is_connected ? (
        <div className="p-3 rounded-2xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 flex items-center justify-between gap-2">
          <span>
            <strong>MongoDB Atlas Connected:</strong> Persisting query-redacted logs to `{dbStatus.database_name}`.
          </span>
          <span className="font-mono text-[11px] bg-emerald-100 px-2.5 py-0.5 rounded-full font-bold">
            {dbStatus.buffered_scans ?? 0} total logged scans
          </span>
        </div>
      ) : null}

      {/* 1. TOP ROW: Our Measured System Benchmarks from metrics.json & distillation_benchmark.json (Fixes BUG-7) */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-6 pb-2">
        <div className="shrink-0">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-emerald-600 animate-pulse" />
            <span className="text-[10px] font-black tracking-wider uppercase text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
              Ours (Measured on Held-Out Split)
            </span>
          </div>
          <h2 className="text-xl font-extrabold text-gray-900 tracking-tight mt-1">
            System Evaluation &amp; Live Telemetry
          </h2>
          <p className="text-xs text-gray-400 mt-0.5">
            Loaded live from `metrics.json`, `standalone_student_v2_report.json`, and `/analytics`.
          </p>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3.5 flex-1 max-w-4xl">
          {/* Card 1: Our Stratified PhiUSIIL Dataset */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-gray-100 flex items-center justify-center text-gray-700 text-sm">
              📊
            </div>
            <div>
              <span className="text-lg font-black text-gray-900 block tracking-tight">
                {evalData ? `${evalData.test_samples.toLocaleString()} test` : "—"}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                30K PhiUSIIL Subset
              </span>
              <span className="text-[9px] text-gray-400 block mt-0.5 font-mono">
                {evalData ? `${evalData.test_legit} legit / ${evalData.test_phish} phish` : "24K/3K/3K"}
              </span>
            </div>
          </div>

          {/* Card 2: Enhanced Teacher + Guards */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-blue-50 text-blue-600 flex items-center justify-center text-sm">
              🧠
            </div>
            <div>
              <span className="text-lg font-black text-gray-900 block tracking-tight">
                {pct(ourEnh?.accuracy)}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                Enhanced Teacher Acc
              </span>
              <span className="text-[9px] text-blue-600 font-semibold block mt-0.5 font-mono">
                F1 {pct(ourGuard?.f1_score ?? ourEnh?.f1_score)} (w/ Guards)
              </span>
            </div>
          </div>

          {/* Card 3: Deployed Standalone Student V2 INT8 (Internal + External) */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-emerald-50 text-emerald-600 flex items-center justify-center text-sm">
              ⚡
            </div>
            <div>
              <span className="text-lg font-black text-emerald-700 block tracking-tight">
                {pct(v2Ext?.accuracy ?? v2Test?.accuracy)}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                Student V2 INT8 (Ext Acc)
              </span>
              <span className="text-[9px] text-emerald-600 font-semibold block mt-0.5 font-mono">
                Test {pct(v2Test?.accuracy)} · Fresh {pct(v2Fresh?.accuracy)}
              </span>
            </div>
          </div>

          {/* Card 4: Measured V2 INT8 End-to-End CPU Latency & Size */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-black text-white flex items-center justify-center text-sm">
              ⏱️
            </div>
            <div>
              <span className="text-lg font-black text-gray-900 block tracking-tight">
                {v2Lat ? `${v2Lat.avg_ms.toFixed(2)} ms` : "—"}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                V2 INT8 E2E CPU Latency
              </span>
              <span className="text-[9px] text-gray-500 font-mono block mt-0.5">
                p95 {v2Lat ? `${v2Lat.p95_ms.toFixed(2)}ms` : "—"} · {v2Data ? `${(v2Data.sizes_bytes.onnx_int8 / 1024).toFixed(1)} KB` : "41.5 KB"} @0.49
              </span>
            </div>
          </div>

          {/* Card 5: TF-IDF + LR Baseline Comparison */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-gray-100 flex items-center justify-center text-gray-700 text-sm">
              📐
            </div>
            <div>
              <span className="text-lg font-black text-gray-900 block tracking-tight">
                {pct(ourBaseline?.accuracy)}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                TF-IDF+LR Baseline
              </span>
              <span className="text-[9px] text-gray-400 block mt-0.5 font-mono">
                AUC {ourBaseline ? ourBaseline.roc_auc.toFixed(4) : "—"}
              </span>
            </div>
          </div>

          {/* Card 6: Live Runtime Scan Counter */}
          <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[24px] p-4 flex flex-col items-center justify-between text-center min-h-[145px] shadow-sm">
            <div className="w-9 h-9 rounded-full bg-purple-50 text-purple-600 flex items-center justify-center text-sm">
              🛡️
            </div>
            <div>
              <span className="text-lg font-black text-purple-700 block tracking-tight">
                {analytics?.total_scans ?? 0}
              </span>
              <span className="text-[10px] text-gray-400 font-medium block leading-tight mt-0.5">
                Live Scans Logged
              </span>
              <span className="text-[9px] text-gray-400 block mt-0.5 font-mono">
                {analytics?.phishing_detected ?? 0} phish ({analytics?.phishing_rate ?? 0}%)
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* 1B. Separate Clearly Labelled Reference Card: IEEE Paper (Reported) */}
      <div className="bg-blue-50/50 border border-blue-200/80 rounded-[24px] p-4 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-black uppercase tracking-wider px-2.5 py-0.5 rounded-full bg-blue-600 text-white">
              IEEE Paper (Reported)
            </span>
            <span className="text-xs font-bold text-gray-900">
              {ieeePaper?.source || "Kondaiah et al., IEEE TIFS 2025 (121,966 URLs, 80/20 split)"}
            </span>
          </div>
          <p className="text-[11px] text-gray-600 mt-1">
            Literature figures reported by the authors on PhishTank/OpenPhish/Alexa/Common Crawl. Not an apples-to-apples comparison with our 30K UCI PhiUSIIL benchmark above.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-4 text-xs font-mono shrink-0">
          <div className="bg-white px-3 py-1.5 rounded-xl border border-blue-100">
            <span className="text-[10px] text-gray-400 block font-sans">Reported Acc</span>
            <strong className="text-blue-700">{ieeePaper ? `${(ieeePaper.accuracy * 100).toFixed(2)}%` : "95.41%"}</strong>
            <span className="text-[10px] text-gray-400 ml-1">({ieeePaper ? `${(ieeePaper.benchmark_d1_accuracy * 100).toFixed(2)}%` : "98.55%"} D1)</span>
          </div>
          <div className="bg-white px-3 py-1.5 rounded-xl border border-blue-100">
            <span className="text-[10px] text-gray-400 block font-sans">Reported Recall / F1</span>
            <strong className="text-gray-900">
              {ieeePaper ? `${(ieeePaper.recall * 100).toFixed(2)}%` : "94.88%"} / {ieeePaper ? `${(ieeePaper.f1_score * 100).toFixed(2)}%` : "93.10%"}
            </strong>
          </div>
          <div className="bg-white px-3 py-1.5 rounded-xl border border-blue-100">
            <span className="text-[10px] text-gray-400 block font-sans">Reported FPR</span>
            <strong className="text-gray-900">{ieeePaper ? `${(ieeePaper.false_positive_rate * 100).toFixed(2)}%` : "1.44%"}</strong>
          </div>
        </div>
      </div>

      {/* 2. MIDDLE ROW: Active Security Guards (live vector counts) + Live Top Targeted Brands */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-8 bg-[#fcfdfd] border border-gray-100/90 rounded-[28px] p-6 shadow-sm flex flex-col justify-between space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-gray-100">
            <div>
              <h3 className="font-extrabold text-base text-gray-900 tracking-tight flex items-center gap-2">
                <span>🛡️</span>
                <span>Zero-Live-Visit Defense Modules (Live Counts)</span>
              </h3>
              <p className="text-[11px] text-gray-400 mt-0.5">
                Real attack-vector detections recorded in the current session database.
              </p>
            </div>
            <div className="flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-[11px] font-bold self-start sm:self-auto">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              <span>Unified Decision Engine Active</span>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div className="bg-white rounded-[22px] p-4 border border-gray-100 shadow-xs flex flex-col justify-between">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-gray-900">IDN &amp; Homoglyph Guard</span>
                <span className="text-[10px] font-mono font-bold text-purple-700 bg-purple-50 px-2 py-0.5 rounded-full border border-purple-100">
                  {vectorMap["Homoglyph / Punycode"] ?? 0} Detected
                </span>
              </div>
              <p className="text-[11px] text-gray-500 mt-2 leading-relaxed">
                Hostname Punycode (`xn--`) decoder and script-mixing guard separating pure Arabic/CJK IDNs from confusable Latin attacks.
              </p>
            </div>

            <div className="bg-white rounded-[22px] p-4 border border-gray-100 shadow-xs flex flex-col justify-between">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-gray-900">Free-Host &amp; Short-URL Shield</span>
                <span className="text-[10px] font-mono font-bold text-blue-700 bg-blue-50 px-2 py-0.5 rounded-full border border-blue-100">
                  {(vectorMap["Free Hosting Abuse"] ?? 0) + (vectorMap["URL Shorteners"] ?? 0)} Flagged
                </span>
              </div>
              <p className="text-[11px] text-gray-500 mt-2 leading-relaxed">
                Isolates cloud/site builders (`docs.google.com`, `sites.google.com`, `github.io`) plus SSRF-protected HEAD shortener expansion.
              </p>
            </div>

            <div className="bg-white rounded-[22px] p-4 border border-gray-100 shadow-xs flex flex-col justify-between">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-gray-900">Lexical &amp; Entropy Guard</span>
                <span className="text-[10px] font-mono font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded-full border border-amber-100">
                  {(vectorMap["Raw IP Host"] ?? 0) + (vectorMap["@ Redirection"] ?? 0)} Flagged
                </span>
              </div>
              <p className="text-[11px] text-gray-500 mt-2 leading-relaxed">
                Token-boundary brand spoofing check, domain Shannon entropy, `@` userinfo credential redirection, and literal IP host flags.
              </p>
            </div>

            <div className="bg-white rounded-[22px] p-4 border border-gray-100 shadow-xs flex flex-col justify-between">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-gray-900">Standalone V2 INT8 Edge Runtime</span>
                <span className="text-[10px] font-mono font-bold text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded-full border border-emerald-100">
                  {v2Lat ? `${v2Lat.avg_ms.toFixed(2)} ms E2E CPU` : "V2 INT8 Ready"}
                </span>
              </div>
              <p className="text-[11px] text-gray-500 mt-2 leading-relaxed">
                Deployed V2 INT8 ONNX (`42,469 B` @ `0.49`, ext AUC `{v2Ext ? v2Ext.roc_auc.toFixed(4) : "0.9620"}`, ext FPR `{pct(v2Ext?.false_positive_rate)}`). Feature-student INT8 model-only forward: {ourStudentInt8 ? `${ourStudentInt8.model_only_latency.avg_ms.toFixed(2)} ms` : "—"}.
              </p>
            </div>
          </div>

          <div className="bg-white rounded-[20px] p-3.5 border border-gray-100 flex flex-wrap items-center justify-between gap-3 text-xs">
            <span className="text-[11px] text-gray-600 font-medium">
              Live Mode Latencies: Teacher avg {analytics?.latency_by_mode?.teacher_attention_avg_ms ?? 0} ms · Student avg {analytics?.latency_by_mode?.onnx_student_avg_ms ?? 0} ms · Feedback count: {analytics?.feedback_count ?? 0}
            </span>
            <button
              onClick={() => onNavigate("scanner")}
              className="text-xs font-bold text-black hover:underline flex items-center gap-1"
            >
              <span>Launch Single URL Scan</span>
              <span>→</span>
            </button>
          </div>
        </div>

        {/* Live Top Targeted Brands from /analytics */}
        <div className="lg:col-span-4 bg-[#fcfdfd] border border-gray-100/90 rounded-[28px] p-6 shadow-sm flex flex-col justify-between">
          <div className="flex items-center justify-between pb-3">
            <h3 className="font-extrabold text-base text-gray-900">Observed Targeted Brands</h3>
            <span className="text-[10px] font-mono text-gray-400">Live DB</span>
          </div>

          <div className="space-y-3 my-2">
            {(analytics?.top_targeted_brands || []).length === 0 ? (
              <div className="p-4 rounded-2xl bg-gray-50 border border-gray-100 text-xs text-gray-500 text-center">
                No targeted brand spoofs logged in the current session yet.
              </div>
            ) : (
              analytics.top_targeted_brands.map((item, idx) => (
                <div key={idx} className="flex items-center justify-between">
                  <div className="flex items-center gap-3">
                    <BrandLogo brand={item.brand} />
                    <span className="text-xs font-bold text-gray-900 capitalize">{item.brand}</span>
                  </div>
                  <span className="text-[10px] font-mono font-semibold text-gray-700 bg-gray-100 px-3 py-1 rounded-full border border-gray-200">
                    {item.count} hits
                  </span>
                </div>
              ))
            )}
          </div>

          <button
            onClick={() => onNavigate("scanner")}
            className="w-full mt-3 py-2 rounded-full border border-gray-200 text-xs font-bold text-gray-700 hover:bg-black hover:text-white transition-all text-center"
          >
            Launch URL Inspector →
          </button>
        </div>
      </div>

      {/* 3. BOTTOM ROW: Live Recent Scans */}
      <div className="bg-[#fcfdfd] border border-gray-100/90 rounded-[28px] p-6 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <h3 className="font-extrabold text-base text-gray-900">Recent Scans (Live Audit Feed)</h3>
          <div className="flex items-center gap-2.5">
            <select
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              className="bg-white border border-gray-200 text-xs font-semibold rounded-full px-4 py-2 text-gray-700 focus:outline-none cursor-pointer"
            >
              <option value="all">Status: All</option>
              <option value="phishing">Status: Phishing</option>
              <option value="legitimate">Status: Clean</option>
            </select>
            <button
              onClick={() => onNavigate("audit")}
              className="bg-black hover:bg-gray-800 text-white text-xs font-bold rounded-full px-4 py-2 transition-colors"
            >
              View All Logs →
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="text-gray-400 border-b border-gray-100 text-[11px] font-semibold">
                <th className="py-3 px-3">Target URL (Query-Redacted in Storage)</th>
                <th className="py-3 px-3">Verdict Source</th>
                <th className="py-3 px-3">Mode</th>
                <th className="py-3 px-3">Status</th>
                <th className="py-3 px-3">Latency</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50 text-gray-800">
              {filteredScans.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-gray-400">
                    No live scans recorded yet. Run a scan in URL Inspector or Batch Scanner to see live logs here.
                  </td>
                </tr>
              ) : (
                filteredScans.map((s, i) => {
                  const isPhish = s.verdict === "phishing" || s.is_phishing;
                  return (
                    <tr key={i} className="hover:bg-gray-50/70 transition-colors">
                      <td className="py-3 px-3 font-semibold text-gray-900 max-w-xs truncate font-mono" title={s.url}>
                        {s.url}
                      </td>
                      <td className="py-3 px-3 text-gray-600 font-mono text-[11px]">
                        {s.verdict_source || "model"}
                      </td>
                      <td className="py-3 px-3 text-gray-500 font-medium">
                        {s.model_mode === "onnx_student" ? "ONNX INT8" : "Teacher"}
                      </td>
                      <td className="py-3 px-3">
                        <span
                          className={`px-3 py-1 rounded-full text-[10px] font-bold ${
                            isPhish
                              ? "bg-red-50 text-red-600 border border-red-100"
                              : "bg-emerald-50 text-emerald-600 border border-emerald-100"
                          }`}
                        >
                          {isPhish ? "Phishing" : "Legitimate"} ({(s.phishing_probability * 100).toFixed(1)}%)
                        </span>
                      </td>
                      <td className="py-3 px-3 text-gray-500 font-mono">
                        {s.latency_ms || s.inference_latency_ms} ms
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
