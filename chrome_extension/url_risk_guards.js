/**
 * TrackPhish Browser-Local Security Guards & 6-dim Aux Feature Extractor (Phase 6).
 * Matches ml_pipeline/preprocessing/{lexical_entropy,homoglyph_guard,free_host_analyzer}.py
 * and ml_pipeline/inference/decision.py for zero-backend offline MV3 ONNX inference.
 */

const TARGET_BRANDS = {
  paypal: ["paypal.com", "paypal-communication.com"],
  google: ["google.com", "google.co.uk", "google.co.in", "google.ca", "gmail.com", "youtube.com"],
  microsoft: ["microsoft.com", "microsoftonline.com", "live.com", "office.com", "office365.com", "outlook.com", "azure.com"],
  apple: ["apple.com", "icloud.com"],
  amazon: ["amazon.com", "amazon.co.uk", "amazon.de", "amazon.in", "amazon.co.jp", "aws.amazon.com"],
  netflix: ["netflix.com"],
  chase: ["chase.com", "jpmorganchase.com"],
  bankofamerica: ["bankofamerica.com", "bofa.com"],
  wellsfargo: ["wellsfargo.com"],
  binance: ["binance.com", "binance.us"],
  coinbase: ["coinbase.com"],
  facebook: ["facebook.com", "fb.com", "meta.com"],
  instagram: ["instagram.com"],
  steam: ["steampowered.com", "steamcommunity.com"],
  dhl: ["dhl.com", "dhl-usa.com", "dhl.de"],
  fedex: ["fedex.com"],
  usps: ["usps.com"],
  ups: ["ups.com"],
  adobe: ["adobe.com"],
  linkedin: ["linkedin.com"],
  twitter: ["twitter.com", "x.com"],
  dropbox: ["dropbox.com"],
  yahoo: ["yahoo.com", "yahoo.co.jp"],
};

const ALL_LEGIT_DOMAINS = Object.values(TARGET_BRANDS).flat();

const KNOWN_FREE_HOSTS = [
  "sites.google.com", "docs.google.com", "drive.google.com", "script.google.com",
  "storage.googleapis.com", "forms.office.com", "wixsite.com", "wordpress.com",
  "weebly.com", "github.io", "gitlab.io", "netlify.app", "firebaseapp.com",
  "web.app", "pages.dev", "vercel.app", "webflow.io", "glitch.me", "surge.sh",
  "pantheonsite.io", "blogspot.com", "appspot.com", "render.com", "fly.dev",
  "000webhostapp.com", "myshopify.com", "mystrikingly.com", "carrd.co",
  "bravesites.com", "jimdofree.com",
];

const KNOWN_SHORTENERS = [
  "bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "ow.ly", "rebrand.ly",
  "rb.gy", "shorturl.at", "goo.gl", "buff.ly", "bl.ink", "t.ly", "soo.gd",
  "s.id", "trib.al", "lnkd.in",
];

const SUSPICIOUS_TLDS = new Set([
  "xyz", "top", "cc", "tk", "ml", "ga", "cf", "gq", "work", "click", "buzz",
  "icu", "monster", "rest", "cam", "fit", "sbs", "cfd", "live-security", "support",
]);

const HOMOGLYPH_MAP = {
  "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c",
  "\u0443": "y", "\u0445": "x", "\u0456": "i", "\u0458": "j", "\u0455": "s",
  "\u0501": "d", "\u051b": "q", "\u051d": "w", "\u0475": "v", "\u04bb": "h",
  "\u04cf": "l", "\u043d": "n", "\u0432": "b", "\u043c": "m", "\u0442": "t",
  "\u0410": "A", "\u0412": "B", "\u0421": "C", "\u0415": "E", "\u041d": "H",
  "\u0406": "I", "\u0408": "J", "\u041a": "K", "\u041c": "M", "\u041e": "O",
  "\u0420": "P", "\u0422": "T", "\u0425": "X", "\u0423": "Y",
  "\u03b1": "a", "\u03b5": "e", "\u03b9": "i", "\u03ba": "k", "\u03bf": "o",
  "\u03c1": "p", "\u03bd": "v", "\u03c7": "x", "\u03c5": "u",
  "\u00e0": "a", "\u00e1": "a", "\u00e2": "a", "\u00e3": "a", "\u00e4": "a", "\u00e5": "a",
  "\u00e8": "e", "\u00e9": "e", "\u00ea": "e", "\u00eb": "e",
  "\u00ec": "i", "\u00ed": "i", "\u00ee": "i", "\u00ef": "i",
  "\u00f2": "o", "\u00f3": "o", "\u00f4": "o", "\u00f5": "o", "\u00f6": "o", "\u00f8": "o",
  "\u00f9": "u", "\u00fa": "u", "\u00fb": "u", "\u00fc": "u",
  "\u00fd": "y", "\u00ff": "y", "\u00e7": "c", "\u00f1": "n", "\u0142": "l",
};

function decodePunycodeLabel(input) {
  if (!input.toLowerCase().startsWith("xn--")) return input;
  const enc = input.slice(4).toLowerCase();
  const delim = enc.lastIndexOf("-");
  const out = delim > 0 ? Array.from(enc.slice(0, delim), (c) => c.charCodeAt(0)) : [];
  let n = 128, bias = 72, i = 0;
  let pos = delim > 0 ? delim + 1 : 0;
  while (pos < enc.length) {
    const oldi = i;
    let w = 1, k = 36;
    while (true) {
      if (pos >= enc.length) return input;
      const cp = enc.charCodeAt(pos++);
      const digit = cp >= 97 && cp <= 122 ? cp - 97 : cp >= 48 && cp <= 57 ? cp - 22 : 36;
      if (digit >= 36) return input;
      i += digit * w;
      const t = k <= bias ? 1 : k >= bias + 26 ? 26 : k - bias;
      if (digit < t) break;
      w *= 36 - t;
      k += 36;
    }
    const len = out.length + 1;
    let delta = oldi === 0 ? Math.floor(i / 700) : Math.floor((i - oldi) / 2);
    delta += Math.floor(delta / len);
    let biasK = 0;
    while (delta > 455) { delta = Math.floor(delta / 35); biasK += 36; }
    bias = biasK + Math.floor((36 * delta) / (delta + 38));
    n += Math.floor(i / len);
    i %= len;
    out.splice(i++, 0, n);
  }
  return String.fromCodePoint(...out);
}

const PHISH_KEYWORDS = [
  "login", "signin", "verify", "verification", "secure", "account",
  "update", "banking", "wallet", "recover", "security", "confirm",
  "password", "credential", "suspend", "alert", "portal",
];

export function calculateEntropy(text) {
  if (!text) return 0.0;
  const freq = {};
  for (const c of text) freq[c] = (freq[c] || 0) + 1;
  let entropy = 0.0;
  const n = text.length;
  for (const count of Object.values(freq)) {
    const p = count / n;
    entropy -= p * Math.log2(p);
  }
  return Math.round(entropy * 10000) / 10000;
}

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function matchBrandToken(brand, textLower) {
  const esc = escapeRegExp(brand);
  const re = brand.length <= 5
    ? new RegExp(`(?<![a-z0-9])${esc}(?![a-z0-9])`)
    : new RegExp(`(?<![a-z0-9])${esc}`);
  return re.test(textLower);
}

export function analyzeUrlGuards(rawUrl) {
  const url = String(rawUrl || "").trim();
  let parsedUrl;
  try {
    parsedUrl = new URL(url.includes("://") ? url : `http://${url}`);
  } catch {
    parsedUrl = { hostname: "", pathname: "", search: "", href: url };
  }

  const cleanHost = (parsedUrl.hostname || "").toLowerCase();
  const path = parsedUrl.pathname || "";
  const query = parsedUrl.search || "";
  const urlLower = url.toLowerCase();

  // 1. Lexical & Entropy features
  const domainEntropy = calculateEntropy(cleanHost);
  const isIpHost = /^(\d{1,3}\.){3}\d{1,3}$/.test(cleanHost) || /^0x[0-9a-fA-F]+$|^\d{8,11}$/.test(cleanHost);
  const hasAtSymbol = url.includes("@");
  const labels = cleanHost ? cleanHost.split(".") : [];
  const numSubdomains = labels.length >= 2 ? Math.max(0, labels.length - 2) : 0;
  const tld = labels.length > 0 ? labels[labels.length - 1] : "";
  const isSuspiciousTld = SUSPICIOUS_TLDS.has(tld);
  const hasBase64Blob = /[A-Za-z0-9+/]{16,}={0,2}/.test(`${path}${query}`);

  const spoofedBrands = [];
  let isBrandSpoof = false;
  for (const [brand, legitDomains] of Object.entries(TARGET_BRANDS)) {
    if (matchBrandToken(brand, urlLower)) {
      const isLegit = legitDomains.some((legit) => cleanHost === legit || cleanHost.endsWith("." + legit));
      if (!isLegit) {
        spoofedBrands.push(brand);
        isBrandSpoof = true;
      }
    }
  }

  const foundKeywords = PHISH_KEYWORDS.filter((kw) => urlLower.includes(kw));
  let lexicalRisk = 0.0;
  if (isIpHost) lexicalRisk += 0.45;
  if (hasAtSymbol) lexicalRisk += 0.50;
  if (isBrandSpoof) lexicalRisk += 0.50;
  if (isSuspiciousTld) lexicalRisk += 0.25;
  if (numSubdomains >= 3) lexicalRisk += 0.20;
  if (domainEntropy > 4.2) lexicalRisk += 0.20;
  if (hasBase64Blob) lexicalRisk += 0.15;
  if (foundKeywords.length >= 2 && !ALL_LEGIT_DOMAINS.some((legit) => cleanHost.includes(legit))) {
    lexicalRisk += 0.30;
  }
  lexicalRisk = Math.min(1.0, Math.round(lexicalRisk * 10000) / 10000);

  // 2. Homoglyph / IDN guard (distinguish mixed-script/brand spoofs from legitimate single-script IDNs)
  const hasPunycode = cleanHost.includes("xn--");
  const decodedHost = cleanHost
    .split(".")
    .map((lbl) => (lbl.toLowerCase().startsWith("xn--") ? decodePunycodeLabel(lbl) : lbl))
    .join(".");

  let confusableCount = 0;
  let totalChars = 0;
  let normHost = "";
  const scriptsFound = new Set();

  for (const ch of decodedHost) {
    if (ch === "." || ch === "-" || ch === "_" || ch === ":") {
      normHost += ch;
      continue;
    }
    const code = ch.codePointAt(0);
    if ((code >= 65 && code <= 90) || (code >= 97 && code <= 122) || (code >= 0x00C0 && code <= 0x024F)) {
      scriptsFound.add("Latin");
    } else if (code >= 0x0400 && code <= 0x04FF) {
      scriptsFound.add("Cyrillic");
    } else if (code >= 0x0370 && code <= 0x03FF) {
      scriptsFound.add("Greek");
    } else if (code >= 0x0600 && code <= 0x06FF) {
      scriptsFound.add("Arabic");
    } else if ((code >= 0x3040 && code <= 0x30FF) || (code >= 0x4E00 && code <= 0x9FFF)) {
      scriptsFound.add("EastAsian");
    }
    if (HOMOGLYPH_MAP[ch]) {
      confusableCount += 1;
      normHost += HOMOGLYPH_MAP[ch];
    } else {
      normHost += ch;
    }
    totalChars += 1;
  }

  const hasMixedScript = scriptsFound.has("Latin") &&
    ["Cyrillic", "Greek", "Arabic", "EastAsian"].some((s) => scriptsFound.has(s));

  let detectedTargetBrand = null;
  const normHostLower = normHost.toLowerCase();
  const decodedHostLower = decodedHost.toLowerCase();
  for (const [brand, legitDomains] of Object.entries(TARGET_BRANDS)) {
    if (normHostLower.includes(brand) && !decodedHostLower.includes(brand)) {
      detectedTargetBrand = brand;
      break;
    } else if (normHostLower.includes(brand)) {
      const isLegitBrand = legitDomains.some((lg) => normHostLower === lg || normHostLower.endsWith("." + lg));
      if (!isLegitBrand && (confusableCount > 0 || hasMixedScript)) {
        detectedTargetBrand = brand;
        break;
      }
    }
  }

  const isHomoglyphAttack = Boolean(hasMixedScript || detectedTargetBrand !== null);
  let homoglyphRisk = 0.0;
  if (hasPunycode) homoglyphRisk += isHomoglyphAttack ? 0.35 : 0.10;
  if (hasMixedScript) homoglyphRisk += 0.50;
  if (isHomoglyphAttack && confusableCount > 0) {
    homoglyphRisk += Math.min(0.45, (confusableCount / Math.max(1, totalChars)) * 0.9);
  }
  if (detectedTargetBrand !== null) homoglyphRisk = Math.max(homoglyphRisk, 0.92);
  homoglyphRisk = Math.min(1.0, Math.round(homoglyphRisk * 10000) / 10000);

  // 3. Free Hosting & Shortener guard
  const matchedFreeHost = KNOWN_FREE_HOSTS.find((fh) => cleanHost === fh || cleanHost.endsWith("." + fh)) || null;
  const isFreeHosting = Boolean(matchedFreeHost);
  const matchedShortener = KNOWN_SHORTENERS.find((sh) => cleanHost === sh || cleanHost.endsWith("." + sh)) || null;
  const isShortener = Boolean(matchedShortener);

  const userText = `${cleanHost} ${path.toLowerCase()} ${query.toLowerCase()}`;
  const sensitiveInFreeHost = isFreeHosting
    ? ["login", "signin", "verify", "secure", "account", "update", "banking", "wallet", "recover", "support", "auth", "credential", "password"].filter(
        (kw) => new RegExp(`(?<![a-z0-9])${kw}(?![a-z0-9])`).test(userText)
      )
    : [];
  let freeHostRisk = 0.0;
  if (isFreeHosting) {
    if (spoofedBrands.length > 0) freeHostRisk = 0.92;
    else if (sensitiveInFreeHost.length > 0) freeHostRisk = 0.85;
    else freeHostRisk = 0.35;
  }
  if (isShortener) {
    freeHostRisk = Math.max(freeHostRisk, spoofedBrands.length > 0 ? 0.65 : 0.40);
  }

  // Exact 6-dim aux vector matching Python StandaloneRawStudent1DCNN training
  const auxFeatures = new Float32Array([
    lexicalRisk,
    homoglyphRisk,
    freeHostRisk,
    isBrandSpoof ? 1.0 : 0.0,
    isIpHost ? 1.0 : 0.0,
    domainEntropy / 8.0,
  ]);

  const threatIndicators = [];
  if (isBrandSpoof) threatIndicators.push(`Brand spoofing detected (${spoofedBrands.join(", ")})`);
  if (isIpHost) threatIndicators.push(`Raw IP host detected (${cleanHost})`);
  if (hasAtSymbol) threatIndicators.push("Credential '@' redirection character in URL");
  if (isHomoglyphAttack) threatIndicators.push("IDN / Punycode or mixed-script homoglyph signature");
  if (isFreeHosting && freeHostRisk >= 0.85) threatIndicators.push(`Suspicious auth/brand path on free host (${matchedFreeHost})`);
  if (isShortener) threatIndicators.push(`URL shortener hides final target (${matchedShortener})`);
  if (isSuspiciousTld) threatIndicators.push(`High-abuse TLD (.${tld})`);
  if (foundKeywords.length >= 2) threatIndicators.push(`Credential keywords in URL (${foundKeywords.slice(0, 3).join(", ")})`);

  // Token pills for browser-local display
  const rawTokens = url.toLowerCase().split(/([#%&+\-./:;=?@_~])/).filter((t) => t && !/^[#%&+\-./:;=?@_~]+$/.test(t));
  const tokens = rawTokens.slice(0, 24).map((t) => {
    const flagged =
      spoofedBrands.includes(t) ||
      PHISH_KEYWORDS.includes(t) ||
      (matchedFreeHost && t.includes(matchedFreeHost.split(".")[0])) ||
      hasPunycode && t.startsWith("xn--");
    return { token: t, rule_flagged: flagged };
  });

  return {
    cleanHost,
    auxFeatures,
    lexicalRisk,
    homoglyphRisk,
    freeHostRisk,
    isBrandSpoof,
    spoofedBrands,
    isIpHost,
    hasAtSymbol,
    isHomoglyphAttack,
    isFreeHosting,
    matchedFreeHost,
    threatIndicators,
    tokens,
  };
}

export function makeUrlDecision(modelProb, guards, threshold = 0.5) {
  const rawProb = Math.min(1.0, Math.max(0.0, Number(modelProb) || 0));
  const modelIsPhish = rawProb >= threshold;
  let finalProb = rawProb;
  let verdictSource = "model";
  let overrideReason = null;

  const isKnownLegit = ALL_LEGIT_DOMAINS.some(
    (legit) => guards.cleanHost === legit || guards.cleanHost === `www.${legit}`
  );

  let guardProb = null;
  let guardReason = null;
  if (guards.isHomoglyphAttack) {
    guardProb = Math.max(rawProb, 0.92);
    guardReason = "IDN homoglyph / mixed-script attack detected";
  } else if (guards.isFreeHosting && guards.freeHostRisk >= 0.85) {
    guardProb = Math.max(rawProb, 0.90);
    guardReason = `Abuse on free-hosting platform (${guards.matchedFreeHost})`;
  } else if (guards.isBrandSpoof) {
    guardProb = Math.max(rawProb, 0.88);
    guardReason = `Brand spoofing detected (${guards.spoofedBrands.join(", ")})`;
  } else if (guards.isIpHost) {
    guardProb = Math.max(rawProb, 0.86);
    guardReason = "Raw IP address used as hostname";
  } else if (guards.hasAtSymbol) {
    guardProb = Math.max(rawProb, 0.85);
    guardReason = "Credential '@' redirection delimiter in URL";
  }

  if (guardProb !== null) {
    finalProb = Math.min(1.0, guardProb);
    if (!modelIsPhish) {
      verdictSource = "guard_override";
      overrideReason = guardReason;
    }
  } else if (isKnownLegit && !guards.isFreeHosting && !guards.hasAtSymbol && !guards.isIpHost) {
    if (modelIsPhish) {
      finalProb = Math.min(rawProb, 0.15);
      verdictSource = "guard_override";
      overrideReason = `Verified authoritative brand host (${guards.cleanHost})`;
    }
  }

  const isPhishing = finalProb >= threshold;
  return {
    model_probability: Number(rawProb.toFixed(4)),
    phishing_probability: Number(finalProb.toFixed(4)),
    is_phishing: isPhishing,
    verdict: isPhishing ? "phishing" : "legitimate",
    verdict_source: verdictSource,
    override_reason: overrideReason,
  };
}
