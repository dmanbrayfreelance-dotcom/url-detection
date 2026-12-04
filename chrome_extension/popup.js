/**
 * TrackPhish Chrome Extension Popup Controller.
 * Supports true offline browser-local INT8 ONNX inference (`onnxruntime-web`)
 * and optional TrackPhish FastAPI backend inspection (`teacher_attention` / `onnx_student`).
 */
import { scanUrlLocally } from "./local_onnx_engine.js";

const DEFAULT_API_URL = "http://127.0.0.1:8000/api/v1/scan";

document.addEventListener("DOMContentLoaded", () => {
  const targetUrlInput = document.getElementById("targetUrl");
  const endpointSelect = document.getElementById("endpointSelect");
  const modeSelect = document.getElementById("modeSelect");
  const scanBtn = document.getElementById("scanBtn");
  const scanCurrentTabBtn = document.getElementById("scanCurrentTabBtn");
  const resultCard = document.getElementById("resultCard");
  const verdictBadge = document.getElementById("verdictBadge");
  const probText = document.getElementById("probText");
  const latencyText = document.getElementById("latencyText");
  const modelLatencyText = document.getElementById("modelLatencyText");
  const modeText = document.getElementById("modeText");
  const sourceText = document.getElementById("sourceText");
  const indicatorsList = document.getElementById("indicatorsList");
  const tokensContainer = document.getElementById("tokensContainer");

  // Restore saved endpoint & inference mode
  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
    chrome.storage.local.get(["trackphishEndpoint", "trackphishMode"], (res) => {
      if (res.trackphishEndpoint && endpointSelect) endpointSelect.value = res.trackphishEndpoint;
      if (res.trackphishMode && modeSelect) modeSelect.value = res.trackphishMode;
    });
  }

  if (endpointSelect) {
    endpointSelect.addEventListener("change", () => {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.set({ trackphishEndpoint: endpointSelect.value });
      }
    });
  }
  if (modeSelect) {
    modeSelect.addEventListener("change", () => {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.set({ trackphishMode: modeSelect.value });
      }
    });
  }

  // Auto-populate active tab URL (uses activeTab permission on popup open)
  if (typeof chrome !== "undefined" && chrome.tabs && chrome.tabs.query) {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (tabs && tabs[0] && tabs[0].url) {
        targetUrlInput.value = tabs[0].url;
      }
    });
  }

  scanCurrentTabBtn.addEventListener("click", () => {
    if (typeof chrome !== "undefined" && chrome.tabs && chrome.tabs.query) {
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
        if (tabs && tabs[0] && tabs[0].url) {
          targetUrlInput.value = tabs[0].url;
          executeScan(tabs[0].url);
        }
      });
    }
  });

  scanBtn.addEventListener("click", () => {
    const url = targetUrlInput.value.trim();
    if (url) {
      executeScan(url);
    }
  });

  async function executeScan(url) {
    const endpoint = endpointSelect ? endpointSelect.value : DEFAULT_API_URL;
    const mode = modeSelect ? modeSelect.value : "browser_local_onnx";

    scanBtn.disabled = true;
    scanBtn.innerText = "Scanning...";
    resultCard.style.display = "block";
    verdictBadge.className = "verdict-badge";
    verdictBadge.innerText = "ANALYZING...";
    verdictBadge.style.background = "#334155";
    verdictBadge.style.color = "#e2e8f0";
    probText.innerText = "...";
    probText.style.color = "#cbd5e1";
    latencyText.innerText = "-- ms";
    if (modelLatencyText) modelLatencyText.innerText = "-- ms";
    modeText.innerText = "--";
    if (sourceText) sourceText.innerText = "--";
    indicatorsList.innerHTML = "";
    indicatorsList.style.color = "#fca5a5";
    tokensContainer.innerHTML = "";

    try {
      let data;
      if (mode === "browser_local_onnx") {
        data = await scanUrlLocally(url);
      } else {
        const response = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: url, inference_mode: mode })
        });

        if (!response.ok) {
          const errBody = await response.json().catch(() => ({}));
          throw new Error(errBody.detail || `HTTP ${response.status}`);
        }

        data = await response.json();
      }
      renderResults(data);

      // Update extension badge from genuine ONNX/teacher prediction
      if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ action: "UPDATE_BADGE", isPhishing: data.is_phishing });
      }
    } catch (err) {
      renderBackendError(err);
      if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ action: "CLEAR_BADGE" });
      }
    } finally {
      scanBtn.disabled = false;
      scanBtn.innerText = "Scan URL";
    }
  }

  function renderBackendError(err) {
    verdictBadge.className = "verdict-badge badge-phish";
    verdictBadge.style.background = "rgba(245, 158, 11, 0.2)";
    verdictBadge.style.color = "#fbbf24";
    verdictBadge.style.borderColor = "#f59e0b";
    verdictBadge.innerText = "BACKEND UNREACHABLE";
    probText.innerText = "--";
    probText.style.color = "#fbbf24";
    indicatorsList.style.color = "#fcd34d";
    indicatorsList.innerText = `Backend unreachable — cannot scan (${err?.message || "Connection refused"}).`;
    tokensContainer.innerHTML = "";
  }

  function renderResults(data) {
    const isPhish = Boolean(data.is_phishing);
    verdictBadge.className = `verdict-badge ${isPhish ? "badge-phish" : "badge-safe"}`;
    verdictBadge.style.background = "";
    verdictBadge.style.color = "";
    verdictBadge.style.borderColor = "";
    verdictBadge.innerText = isPhish ? "PHISHING DETECTED" : "CLEAN / SAFE";
    probText.innerText = `${(Number(data.phishing_probability || 0) * 100).toFixed(1)}%`;
    probText.style.color = isPhish ? "#f87171" : "#34d399";
    latencyText.innerText = `${data.latency_ms ?? data.inference_latency_ms ?? "--"} ms`;
    if (modelLatencyText) {
      modelLatencyText.innerText = `${data.model_latency_ms ?? "--"} ms`;
    }
    const actualMode = data.model_mode || data.inference_mode;
    modeText.innerText =
      actualMode === "browser_local_onnx_int8"
        ? "Local INT8 ONNX"
        : actualMode === "onnx_student"
        ? "Backend ONNX"
        : "Teacher";
    if (sourceText) {
      sourceText.innerText = data.verdict_source === "guard_override" ? "Guard Override" : "Model";
    }

    if (data.threat_indicators && data.threat_indicators.length > 0) {
      indicatorsList.style.color = "#fca5a5";
      indicatorsList.innerText = data.threat_indicators.slice(0, 3).map((x) => `• ${x}`).join("\n");
    } else {
      indicatorsList.style.color = "#34d399";
      indicatorsList.innerText = "No suspicious heuristic or guard flags triggered.";
    }

    tokensContainer.innerHTML = "";
    (data.tokens || []).slice(0, 15).forEach((t) => {
      const w = Number(t.weight ?? t.attention_weight ?? 0);
      const chip = document.createElement("span");
      chip.className = `token-chip ${t.rule_flagged || w >= 0.5 ? "token-critical" : ""}`;
      chip.innerText = `${t.token} (${(w * 100).toFixed(1)}%)${t.rule_flagged ? " [RULE]" : ""}`;
      tokensContainer.appendChild(chip);
    });
  }
});
