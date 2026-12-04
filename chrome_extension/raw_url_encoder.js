/**
 * TrackPhish Browser-Local Canonical Raw URL Encoder (Phase 10 V2).
 * Matches ml_pipeline/models/raw_student_v2.py :: encode_canonical_url_chars(max_len=160)
 * identically while preserving original rawUrl for security guards.
 */

export const MAX_CHAR_LEN = 160;
export const CHAR_VOCAB_SIZE = 128;

export function canonicalizeUrlForCnn(rawUrl) {
  const cleaned = String(rawUrl || "").trim().toLowerCase();
  if (!cleaned) return "";
  let out = cleaned.replace(/^https?:\/\/(?:www\.)?/i, "");
  if (out === cleaned) {
    out = cleaned.replace(/^www\./i, "");
  }
  return out.replace(/\/+$/, "");
}

export function encodeRawUrlChars(rawUrl, maxLen = MAX_CHAR_LEN) {
  const canon = canonicalizeUrlForCnn(rawUrl);
  const ids = new BigInt64Array(maxLen);
  if (!canon) {
    return ids;
  }

  const encoder = new TextEncoder();
  const rawBytes = encoder.encode(canon).subarray(0, maxLen);
  for (let i = 0; i < rawBytes.length; i++) {
    const b = rawBytes[i];
    if (b >= 32 && b <= 126) {
      ids[i] = BigInt(b - 30);
    } else {
      ids[i] = BigInt(97 + (b % 31));
    }
  }
  return ids;
}
