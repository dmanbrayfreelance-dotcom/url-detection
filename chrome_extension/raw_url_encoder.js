/**
 * TrackPhish Browser-Local Raw URL Encoder (Phase 4 / Phase 6 prep).
 * Matches ml_pipeline/models/raw_student.py :: encode_raw_url_chars(max_len=160)
 * identically so standalone_student_int8.onnx runs offline inside MV3 Chrome.
 */

export const MAX_CHAR_LEN = 160;
export const CHAR_VOCAB_SIZE = 128;

export function encodeRawUrlChars(rawUrl, maxLen = MAX_CHAR_LEN) {
  const cleaned = String(rawUrl || "").trim().toLowerCase();
  const ids = new BigInt64Array(maxLen);
  if (!cleaned) {
    return ids;
  }

  const encoder = new TextEncoder();
  const rawBytes = encoder.encode(cleaned).subarray(0, maxLen);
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
