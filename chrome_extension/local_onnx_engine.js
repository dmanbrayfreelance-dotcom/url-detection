/**
 * TrackPhish Browser-Local ONNX Runtime Web Engine (Phase 6).
 * Executes standalone_student_int8.onnx completely offline inside Chrome MV3
 * with zero network or backend calls required.
 */
import * as ort from "./vendor/ort.wasm.min.mjs";
import { encodeRawUrlChars, MAX_CHAR_LEN } from "./raw_url_encoder.js";
import { analyzeUrlGuards, makeUrlDecision } from "./url_risk_guards.js";

let _sessionPromise = null;

function resolveExtensionUrl(relPath) {
  if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.getURL) {
    return chrome.runtime.getURL(relPath);
  }
  return new URL(relPath, import.meta.url).href;
}

export async function getLocalOnnxSession() {
  if (!_sessionPromise) {
    _sessionPromise = (async () => {
      ort.env.wasm.wasmPaths = resolveExtensionUrl("./vendor/");
      ort.env.wasm.numThreads = 1; // Single-threaded WASM avoids Cross-Origin-Isolation requirement in MV3
      const modelUrl = resolveExtensionUrl("./models/standalone_student_v2_int8.onnx");
      let modelSource = modelUrl;
      if (modelUrl.startsWith("file://")) {
        const { readFileSync } = await import("node:fs");
        modelSource = new Uint8Array(readFileSync(new URL(modelUrl)));
      }
      return await ort.InferenceSession.create(modelSource, {
        executionProviders: ["wasm"],
      });
    })();
  }
  return _sessionPromise;
}

export async function scanUrlLocally(rawUrl) {
  const t0 = performance.now();
  const session = await getLocalOnnxSession();

  const charIds = encodeRawUrlChars(rawUrl, MAX_CHAR_LEN);
  const guards = analyzeUrlGuards(rawUrl);

  const charTensor = new ort.Tensor("int64", charIds, [1, MAX_CHAR_LEN]);
  const auxTensor = new ort.Tensor("float32", guards.auxFeatures, [1, 6]);

  const tModel0 = performance.now();
  const outputs = await session.run({
    char_ids: charTensor,
    aux_features: auxTensor,
  });
  const modelLatencyMs = Number((performance.now() - tModel0).toFixed(2));

  const logit = Number(outputs.logits.data[0]);
  const clipped = Math.max(-60, Math.min(60, logit));
  const rawProb = 1.0 / (1.0 + Math.exp(-clipped));

  const decision = makeUrlDecision(rawProb, guards, 0.49);
  const totalLatencyMs = Number((performance.now() - t0).toFixed(2));

  return {
    url: rawUrl,
    is_phishing: decision.is_phishing,
    verdict: decision.verdict,
    model_probability: decision.model_probability,
    phishing_probability: decision.phishing_probability,
    verdict_source: decision.verdict_source,
    override_reason: decision.override_reason,
    model_mode: "browser_local_onnx_int8",
    latency_ms: totalLatencyMs,
    model_latency_ms: modelLatencyMs,
    threat_indicators: guards.threatIndicators,
    tokens: guards.tokens.map((t) => ({
      token: t.token,
      weight: t.rule_flagged ? 0.85 : 0.15,
      rule_flagged: t.rule_flagged,
    })),
  };
}
