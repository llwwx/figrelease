/**
 * figrelease.js — Zero-dependency browser & Node 24 port of the figrelease core.
 * Shares presets, audit logic, and visual design tokens (docs/style.md) with Python figrelease.
 */

export const VERSION = "1.0.0";

export const PRESETS = {
  version: 1,
  default: "ieee",
  thresholds: { line: 600, mixed: 500, photo: 300 },
  journals: {
    ieee:     { name: "IEEE Transactions",     column: "3.5in",  text: "7.16in", classes: ["IEEEtran"] },
    elsevier: { name: "Elsevier",              column: "90mm",   text: "190mm",  classes: ["elsarticle", "cas-dc", "cas-sc"] },
    springer: { name: "Springer Nature",       column: "84mm",   text: "174mm",  classes: ["sn-jnl", "svjour3", "svjour"] },
    nature:   { name: "Nature",                column: "89mm",   text: "183mm",  classes: ["nature"] },
    acm:      { name: "ACM",                   column: "3.33in", text: "7in",    classes: ["acmart"] },
    aps:      { name: "APS (Physical Review)", column: "86mm",   text: "178mm",  classes: ["revtex4", "revtex4-1", "revtex4-2"] },
  },
};

export const TOKENS = {
  INK: "#1d2433",
  MUTED: "#6b7385",
  RULE: "#d5d9e2",
  PANEL: "#f3f4f7",
  PASS: "#2a8c82",
  WARN: "#d99a2b",
  FAIL: "#b8323a",
  SLOT: "#36507a",
  FONT: "Helvetica, Arial, sans-serif",
};

const RASTER_EXT = new Set(["png", "tif", "tiff", "jpg", "jpeg"]);
const VECTOR_EXT = new Set(["eps", "ps", "pdf", "svg", "svgz"]);
const SOURCE_EXT = new Set([
  "drawio", "dio", "ai", "py", "ipynb", "m", "r", "jl",
  "pptx", "ppt", "vsdx", "odg", "afdesign", "psd", "xcf", "fig", "opj", "pzfx",
]);
const KNOWN_EXT = new Set([...RASTER_EXT, ...VECTOR_EXT, ...SOURCE_EXT, "tex"]);
const DRIFT_CODES = ["drift-aspect", "drift-layout", "drift-text", "drift-colour", "drift-time"];

const UNIT_TO_INCH = {
  in: 1.0,
  cm: 1 / 2.54,
  mm: 1 / 25.4,
  pt: 1 / 72.27,
  bp: 1 / 72.0,
  pc: 12 / 72.27,
  dd: (1238 / 1157) / 72.27,
  cc: 12 * (1238 / 1157) / 72.27,
  px: 1 / 72.0,
  sp: 1 / (65536 * 72.27),
};

const r1 = (x) => Math.floor(x * 10 + 0.5) / 10;
const r3 = (x) => Math.floor(x * 1000 + 0.5) / 1000;

export function parseLength(text, textwidth = null, columnwidth = null, linewidth = null) {
  if (text == null) return null;
  const m = /^\s*([+-]?(?:\d+\.?\d*|\.\d+))?\s*(?:\\(textwidth|columnwidth|linewidth|hsize)|([a-z]{2}))\s*$/.exec(text);
  if (!m) return null;
  const [, coefS, rel, unit] = m;
  const coef = coefS == null || coefS === "" || coefS === "+" || coefS === "-" ? 1.0 : parseFloat(coefS);
  if (rel) {
    const base = { textwidth, columnwidth, linewidth, hsize: linewidth }[rel];
    return base == null ? null : coef * base;
  }
  if (!(unit in UNIT_TO_INCH) || coefS == null) return null;
  return coef * UNIT_TO_INCH[unit];
}

function basename(p) {
  const s = p.replace(/\\/g, "/");
  const i = s.lastIndexOf("/");
  return i >= 0 ? s.slice(i + 1) : s;
}

export function extOf(name) {
  const b = basename(name).toLowerCase();
  const i = b.lastIndexOf(".");
  return i >= 0 ? b.slice(i + 1) : "";
}

const PREFIX_RE = /^(?:fig|figure)[\s_\-.]*0*(\d+)(?:[\s_\-.]*([a-z])(?![a-z0-9]))?/i;
const ANY_RE = /(?:^|[^a-z0-9])(?:fig|figure)[\s_\-.]*0*(\d+)(?:[\s_\-.]*([a-z])(?![a-z0-9]))?(?![0-9])/i;
const SAFE_RE = /^[A-Za-z0-9._-]+$/;

export function figureId(filename) {
  let stem = basename(filename);
  const dot = stem.lastIndexOf(".");
  if (dot >= 0) stem = stem.slice(0, dot);
  if (stem.toLowerCase().endsWith(".drawio")) stem = stem.slice(0, -7);
  const m = PREFIX_RE.exec(stem) || ANY_RE.exec(stem);
  if (!m) return null;
  const num = parseInt(m[1], 10);
  const sub = m[2] ? m[2].toLowerCase() : null;
  return [`fig${num}`, sub];
}

export function unitKey(fid) {
  return fid[0] + (fid[1] || "");
}

export function naturalKey(unit) {
  const m = /^fig(\d+)([a-z]?)$/.exec(unit);
  if (!m) return [1e9, unit];
  return [parseInt(m[1], 10), m[2]];
}

function cmpNatural(a, b) {
  const ka = naturalKey(a), kb = naturalKey(b);
  if (ka[0] !== kb[0]) return ka[0] - kb[0];
  return ka[1] < kb[1] ? -1 : ka[1] > kb[1] ? 1 : 0;
}

export function slotsFor(name, inkscape = false) {
  const ext = extOf(name);
  const slots = [];
  if (SOURCE_EXT.has(ext)) slots.push("source");
  if (VECTOR_EXT.has(ext)) {
    slots.push("vector");
    if (inkscape && (ext === "svg" || ext === "svgz")) slots.push("source");
  }
  if (RASTER_EXT.has(ext)) slots.push("raster");
  return slots;
}

export function safeName(name) {
  return SAFE_RE.test(basename(name));
}

export function canonicalName(rel, slots) {
  const fid = figureId(rel);
  if (!fid) return null;
  const num = fid[0].slice(3);
  const sub = fid[1] || "";
  const ext = extOf(rel).replace("tiff", "tif").replace("jpeg", "jpg");
  if (slots.includes("source") && !slots.includes("vector") && !slots.includes("raster")) {
    return `Fig${num}${sub}_source.${ext}`;
  }
  return `Fig${num}${sub}.${ext}`;
}

export function textTokens(texts) {
  const out = new Set();
  for (const t of texts || []) {
    const nt = String(t).normalize("NFKC");
    for (const m of nt.matchAll(/[A-Za-z][A-Za-z0-9]+/g)) out.add(m[0].toLowerCase());
    for (const m of nt.matchAll(/\(([a-z])\)/g)) out.add(`(${m[1]})`);
  }
  return out;
}

// ---------------------------------------------------------------- dates

const MONTHS = { Jan: 1, Feb: 2, Mar: 3, Apr: 4, May: 5, Jun: 6, Jul: 7, Aug: 8, Sep: 9, Oct: 10, Nov: 11, Dec: 12 };
const pad2 = (n) => String(n).padStart(2, "0");

export function parseDate(s) {
  if (!s) return null;
  s = String(s).trim().replace(/^\(+|\)+$/g, "");
  if (s.startsWith("D:")) {
    const m = /^D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?/.exec(s);
    if (!m) return null;
    const [, y, mo, d, hh, mi, ss, tz, th, tm] = m;
    const base = `${y}-${mo || "01"}-${d || "01"}T${hh || "00"}:${mi || "00"}:${ss || "00"}`;
    if (tz === "Z" || tz === "z") return base + "Z";
    if (tz === "+" || tz === "-") return `${base}${tz}${th || "00"}:${tm || "00"}`;
    return base;
  }
  let m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?/.exec(s);
  if (m) {
    const [, y, mo, d, hh, mi, ss, tz] = m;
    let base = `${y}-${mo}-${d}T${hh}:${mi}:${ss}`;
    if (tz) base += tz === "Z" ? "Z" : `${tz.slice(0, 3)}:${tz.slice(-2)}`;
    return base;
  }
  m = /^\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})\s+(\d{4})/.exec(s);
  if (m && m[1] in MONTHS) {
    const [, mo, d, hh, mi, ss, y] = m;
    return `${y}-${pad2(MONTHS[mo])}-${pad2(parseInt(d, 10))}T${hh}:${mi}:${ss}`;
  }
  return null;
}

function toEpoch(iso) {
  if (!iso) return null;
  const hasTz = /(?:Z|[+-]\d{2}:\d{2})$/.test(iso);
  const ts = Date.parse(hasTz ? iso : iso + "Z");
  if (Number.isNaN(ts)) return null;
  return [ts / 1000, !hasTz];
}

// ---------------------------------------------------------------- TeX parser

function stripTexComments(text) {
  return text.split("\n").map((line) => line.replace(/(?<!\\)%.*$/, "")).join("\n");
}

function splitTexOpts(s) {
  const out = {};
  if (!s) return out;
  let depth = 0, cur = "";
  const parts = [];
  for (const ch of s) {
    if (ch === "{") depth++;
    else if (ch === "}") depth--;
    if (ch === "," && depth === 0) {
      parts.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  parts.push(cur);
  for (const p of parts) {
    const eq = p.indexOf("=");
    if (eq >= 0) {
      out[p.slice(0, eq).trim()] = p.slice(eq + 1).trim().replace(/^\{+|\}+$/g, "").trim();
    } else if (p.trim()) {
      out[p.trim()] = "true";
    }
  }
  return out;
}

function envSpans(text) {
  const spans = [];
  const re = /\\begin\{(figure\*?|subfigure|minipage|wrapfigure)\}/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    const name = m[1];
    const startTag = `\\begin{${name}}`;
    const endTag = `\\end{${name}}`;
    let depth = 1, pos = m.index + m[0].length;
    while (depth > 0 && pos < text.length) {
      const nb = text.indexOf(startTag, pos);
      const ne = text.indexOf(endTag, pos);
      if (ne < 0) { pos = text.length; break; }
      if (nb >= 0 && nb < ne) { depth++; pos = nb + 1; }
      else { depth--; pos = ne + endTag.length; }
    }
    let arg = null;
    if (name === "subfigure" || name === "minipage" || name === "wrapfigure") {
      const am = /^\s*(?:\[[^\]]*\]\s*)*\{([^}]*)\}/.exec(text.slice(m.index + m[0].length));
      if (am) arg = am[1];
    }
    spans.push([name, m.index, pos, arg]);
  }
  return spans;
}

export function parseTexText(raw, preset = null) {
  const text = stripTexComments(raw);
  const info = { docclass: null, preset: null, graphicspath: [], includes: [], labels: [], twocolumn: false };
  const dm = /\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}/.exec(text);
  if (dm) {
    const opts = (dm[1] || "").split(",").map((o) => o.trim());
    info.docclass = dm[2].trim();
    info.twocolumn = opts.includes("twocolumn") || ["IEEEtran", "revtex4-2", "revtex4-1"].includes(info.docclass);
    for (const [key, j] of Object.entries(PRESETS.journals)) {
      if (j.classes.includes(info.docclass)) info.preset = key;
    }
  }
  const usePreset = preset || info.preset || PRESETS.default;
  const j = PRESETS.journals[usePreset];
  const column = parseLength(j.column);
  const textw = parseLength(j.text);
  const gp = /\\graphicspath\s*\{((?:\{[^}]*\})+)\}/.exec(text);
  if (gp) info.graphicspath = [...gp[1].matchAll(/\{([^}]*)\}/g)].map((x) => x[1]);
  const spans = envSpans(text);
  const lineStarts = [0];
  for (let i = 0; i < text.length; i++) if (text[i] === "\n") lineStarts.push(i + 1);
  const lineOf = (pos) => {
    let lo = 0, hi = lineStarts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (lineStarts[mid] <= pos) lo = mid; else hi = mid - 1;
    }
    return lo + 1;
  };
  const incRe = /\\includegraphics\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}/g;
  let im;
  while ((im = incRe.exec(text)) !== null) {
    const pos = im.index;
    const enc = spans.filter((s) => s[1] <= pos && pos < s[2]).sort((a, b) => a[1] - b[1]);
    let env = null, linewidth = column;
    for (const [name, , , arg] of enc) {
      if (name === "figure*") { env = "figure*"; linewidth = textw; }
      else if (name === "figure") { env = "figure"; linewidth = column; }
      else if (arg) {
        const w = parseLength(arg, textw, column, linewidth);
        if (w) linewidth = w;
      }
    }
    const opts = splitTexOpts(im[1]);
    const wexpr = opts.width ?? null;
    const width_in = wexpr ? parseLength(wexpr, textw, column, linewidth) : null;
    const height_in = opts.height ? parseLength(opts.height, textw, column, linewidth) : null;
    info.includes.push({
      path: im[2].trim(), env, line: lineOf(pos),
      width_in, height_in, keepaspect: opts.keepaspectratio === "true", width_expr: wexpr,
    });
  }
  for (const lm of text.matchAll(/\\label\{([^}]*)\}/g)) info.labels.push(lm[1]);
  info.preset = usePreset;
  return info;
}

// ---------------------------------------------------------------- decompression (browser + Node 24)

async function decompress(bytes, format = "deflate") {
  const ds = new DecompressionStream(format);
  const writer = ds.writable.getWriter();
  writer.write(bytes);
  writer.close();
  const chunks = [];
  const reader = ds.readable.getReader();
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    total += value.byteLength;
  }
  const out = new Uint8Array(total);
  let off = 0;
  for (const c of chunks) { out.set(c, off); off += c.byteLength; }
  return out;
}

// ---------------------------------------------------------------- raster (PNG, TIFF, JPEG)

const GRID = 48;
const HUE_GRID = 8;
const INK_TOL = 24;
const DARK_LUMA = 180;
const SAT_MIN = 60;

function hueBin(r, g, b) {
  const mx = r >= g && r >= b ? r : (g >= b ? g : b);
  const mn = r <= g && r <= b ? r : (g <= b ? g : b);
  const d = mx - mn;
  if (d < SAT_MIN) return -1;
  let h;
  if (mx === r) h = (((g - b) / d) % 6 + 6) % 6;
  else if (mx === g) h = (b - r) / d + 2;
  else h = (r - g) / d + 4;
  return Math.floor(h * 60 / 30) % 12;
}

function overWhite(r, g, b, a) {
  if (a === 255) return [r, g, b];
  const inv = 255 - a;
  return [((r * a + 255 * inv) / 255) | 0, ((g * a + 255 * inv) / 255) | 0, ((b * a + 255 * inv) / 255) | 0];
}

function unfilterPng(raw, width, height, bppBits) {
  const bpp = Math.max(1, bppBits >> 3);
  const stride = (width * bppBits + 7) >> 3;
  const rows = new Array(height);
  let prev = new Uint8Array(stride);
  let pos = 0;
  for (let y = 0; y < height; y++) {
    const ft = raw[pos];
    const line = raw.slice(pos + 1, pos + 1 + stride);
    pos += 1 + stride;
    if (ft === 1) {
      for (let i = bpp; i < stride; i++) line[i] = (line[i] + line[i - bpp]) & 255;
    } else if (ft === 2) {
      for (let i = 0; i < stride; i++) line[i] = (line[i] + prev[i]) & 255;
    } else if (ft === 3) {
      for (let i = 0; i < stride; i++) {
        const l = i >= bpp ? line[i - bpp] : 0;
        line[i] = (line[i] + ((l + prev[i]) >> 1)) & 255;
      }
    } else if (ft === 4) {
      for (let i = 0; i < stride; i++) {
        const a = i >= bpp ? line[i - bpp] : 0;
        const b = prev[i];
        const c = i >= bpp ? prev[i - bpp] : 0;
        const p = a + b - c;
        const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
        line[i] = (line[i] + (pa <= pb && pa <= pc ? a : pb <= pc ? b : c)) & 255;
      }
    } else if (ft !== 0) {
      throw new Error(`bad PNG filter ${ft}`);
    }
    rows[y] = line;
    prev = line;
  }
  return rows;
}

function pngRgbAt(line, x, ct, bd, palette, trns) {
  if (bd === 8) {
    if (ct === 6) return overWhite(line[4 * x], line[4 * x + 1], line[4 * x + 2], line[4 * x + 3]);
    if (ct === 2) return [line[3 * x], line[3 * x + 1], line[3 * x + 2]];
    if (ct === 0) { const v = line[x]; return [v, v, v]; }
    if (ct === 4) return overWhite(line[2 * x], line[2 * x], line[2 * x], line[2 * x + 1]);
    if (ct === 3) {
      const idx = line[x];
      const p = palette[idx] || [0, 0, 0];
      const a = idx < trns.length ? trns[idx] : 255;
      return overWhite(p[0], p[1], p[2], a);
    }
  }
  return [255, 255, 255];
}

function cornerBg(cs) {
  let best = cs[0], bestScore = -1;
  for (const c of cs) {
    let cnt = 0;
    for (const o of cs) if (o[0] === c[0] && o[1] === c[1] && o[2] === c[2]) cnt++;
    const key = cnt * 1e9 + c[0] * 65536 + c[1] * 256 + c[2];
    if (key > bestScore) { bestScore = key; best = c; }
  }
  return best;
}

function extractFeaturesFromPngRows(rows, width, height, ct, bd, palette, trns) {
  const bg = cornerBg([
    pngRgbAt(rows[0], 0, ct, bd, palette, trns),
    pngRgbAt(rows[0], width - 1, ct, bd, palette, trns),
    pngRgbAt(rows[height - 1], 0, ct, bd, palette, trns),
    pngRgbAt(rows[height - 1], width - 1, ct, bd, palette, trns),
  ]);
  const [br, bg_, bb] = bg;
  const grid = Array.from({ length: GRID }, () => new Uint8Array(GRID));
  const dark = Array.from({ length: GRID }, () => new Uint8Array(GRID));
  const hues = new Int32Array(12);
  const colours = new Set();
  let ink = 0;
  const fast6 = bd === 8 && ct === 6;
  const fast2 = bd === 8 && ct === 2;
  for (let y = 0; y < height; y++) {
    const line = rows[y];
    const gy = (y * GRID / height) | 0;
    for (let x = 0; x < width; x++) {
      let r, g, b;
      if (fast6) {
        const o = x * 4, a = line[o + 3];
        if (a === 255) { r = line[o]; g = line[o + 1]; b = line[o + 2]; }
        else { const inv = 255 - a; r = ((line[o] * a + 255 * inv) / 255) | 0; g = ((line[o + 1] * a + 255 * inv) / 255) | 0; b = ((line[o + 2] * a + 255 * inv) / 255) | 0; }
      } else if (fast2) {
        const o = x * 3; r = line[o]; g = line[o + 1]; b = line[o + 2];
      } else {
        [r, g, b] = pngRgbAt(line, x, ct, bd, palette, trns);
      }
      if (r === br && g === bg_ && b === bb) continue;
      if (Math.abs(r - br) > INK_TOL || Math.abs(g - bg_) > INK_TOL || Math.abs(b - bb) > INK_TOL) {
        ink++;
        const gx = (x * GRID / width) | 0;
        grid[gy][gx] = 1;
        if (0.299 * r + 0.587 * g + 0.114 * b < DARK_LUMA) dark[gy][gx] = 1;
        colours.add(((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4));
        const hb = hueBin(r, g, b);
        if (hb >= 0) hues[hb]++;
      }
    }
  }
  return {
    bg,
    grid: grid.map((r) => Array.from(r).join("")),
    dark_grid: dark.map((r) => Array.from(r).join("")),
    hues: Array.from(hues, (v) => (ink ? v / ink : 0)),
    colours: colours.size,
    coverage: ink / (width * height),
  };
}

const tdLatin1 = new TextDecoder("latin1");
const tdUtf8 = new TextDecoder("utf-8");

export async function parsePngBytes(bytes, name = "<bytes>", decode = true) {
  const info = { format: "png", width: null, height: null, bit_depth: null, channels: null, alpha: false, nominal_dpi: null, text: {}, time: null, features: null, error: null };
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (bytes.length < 8 || sig.some((v, i) => bytes[i] !== v)) {
    info.error = "not a PNG file";
    return info;
  }
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let pos = 8, interlace = 0, colorType = 0;
  const idats = [];
  let palette = [], trns = new Uint8Array(0);
  while (pos + 8 <= bytes.length) {
    const length = dv.getUint32(pos, false);
    const ctype = tdLatin1.decode(bytes.subarray(pos + 4, pos + 8));
    const body = bytes.subarray(pos + 8, pos + 8 + length);
    pos += 12 + length;
    if (ctype === "IHDR") {
      const bdv = new DataView(body.buffer, body.byteOffset, body.byteLength);
      info.width = bdv.getUint32(0, false);
      info.height = bdv.getUint32(4, false);
      info.bit_depth = body[8];
      colorType = body[9];
      interlace = body[12];
      info.channels = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 }[colorType] ?? null;
      info.alpha = colorType === 4 || colorType === 6;
    } else if (ctype === "PLTE") {
      palette = [];
      for (let i = 0; i + 2 < body.length; i += 3) palette.push([body[i], body[i + 1], body[i + 2]]);
    } else if (ctype === "tRNS") {
      trns = body;
      info.alpha = true;
    } else if (ctype === "pHYs" && body.length >= 9) {
      const bdv = new DataView(body.buffer, body.byteOffset, body.byteLength);
      if (body[8] === 1) info.nominal_dpi = bdv.getUint32(0, false) * 0.0254;
    } else if (ctype === "tEXt") {
      const z = body.indexOf(0);
      if (z >= 0) info.text[tdLatin1.decode(body.subarray(0, z))] = tdLatin1.decode(body.subarray(z + 1));
    } else if (ctype === "tIME" && body.length >= 7) {
      const bdv = new DataView(body.buffer, body.byteOffset, body.byteLength);
      info.time = `${String(bdv.getUint16(0, false)).padStart(4, "0")}-${pad2(body[2])}-${pad2(body[3])}T${pad2(body[4])}:${pad2(body[5])}:${pad2(body[6])}Z`;
    } else if (ctype === "IDAT") {
      idats.push(body);
    } else if (ctype === "IEND") {
      break;
    }
  }
  if (info.width == null) { info.error = "PNG without IHDR"; return info; }
  if (decode && interlace === 0 && info.bit_depth === 8) {
    try {
      const total = idats.reduce((s, c) => s + c.length, 0);
      const joined = new Uint8Array(total);
      let off = 0;
      for (const c of idats) { joined.set(c, off); off += c.length; }
      const raw = await decompress(joined, "deflate");
      const rows = unfilterPng(raw, info.width, info.height, info.bit_depth * info.channels);
      info.features = extractFeaturesFromPngRows(rows, info.width, info.height, colorType, info.bit_depth, palette, trns);
    } catch (e) {
      info.error = `PNG decode failed: ${e.message}`;
    }
  }
  return info;
}

export function parseTiffBytes(bytes) {
  const info = { format: "tiff", width: null, height: null, bit_depth: null, channels: null, alpha: false, nominal_dpi: null, text: {}, time: null, features: null, error: null };
  if (bytes.length < 8) { info.error = "not a TIFF file"; return info; }
  const magic2 = tdLatin1.decode(bytes.subarray(0, 2));
  if (magic2 !== "II" && magic2 !== "MM") { info.error = "not a TIFF file"; return info; }
  const le = magic2 === "II";
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (dv.getUint16(2, le) !== 42) { info.error = "unsupported TIFF variant"; return info; }
  const ifd = dv.getUint32(4, le);
  const count = dv.getUint16(ifd, le);
  const sizes = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8 };
  const tags = {};
  for (let k = 0; k < count; k++) {
    const off = ifd + 2 + 12 * k;
    const tag = dv.getUint16(off, le);
    const typ = dv.getUint16(off + 2, le);
    const n = dv.getUint32(off + 4, le);
    const total = (sizes[typ] || 1) * n;
    const voff = total <= 4 ? off + 8 : dv.getUint32(off + 8, le);
    if (typ === 2) {
      tags[tag] = tdLatin1.decode(bytes.subarray(voff, voff + total)).replace(/\0+$/, "");
    } else if (typ === 5) {
      const vals = [];
      for (let i = 0; i < n; i++) {
        const num = dv.getUint32(voff + 8 * i, le);
        const den = dv.getUint32(voff + 8 * i + 4, le);
        vals.push(den ? num / den : 0);
      }
      tags[tag] = vals;
    } else if (typ === 3) {
      tags[tag] = Array.from({ length: n }, (_, i) => dv.getUint16(voff + 2 * i, le));
    } else if (typ === 4) {
      tags[tag] = Array.from({ length: n }, (_, i) => dv.getUint32(voff + 4 * i, le));
    }
  }
  info.width = tags[256]?.[0] ?? null;
  info.height = tags[257]?.[0] ?? null;
  info.bit_depth = tags[258]?.[0] ?? 1;
  info.channels = tags[277]?.[0] ?? 1;
  info.alpha = Boolean(tags[338]?.length);
  const unit = tags[296]?.[0] ?? 2;
  const xres = tags[282]?.[0] ?? null;
  if (xres) info.nominal_dpi = unit === 3 ? xres * 2.54 : xres;
  if (tags[306]) {
    const parts = tags[306].trim().split(" ");
    if (parts.length === 2) info.time = `${parts[0].replace(/:/g, "-")}T${parts[1]}`;
  }
  if (info.width == null || info.height == null) info.error = "TIFF without dimensions";
  return info;
}

export function parseJpegBytes(bytes) {
  const info = { format: "jpeg", width: null, height: null, bit_depth: null, channels: null, alpha: false, nominal_dpi: null, text: {}, time: null, features: null, error: null };
  if (bytes.length < 4 || bytes[0] !== 0xff || bytes[1] !== 0xd8) { info.error = "not a JPEG file"; return info; }
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let pos = 2;
  while (pos + 4 <= bytes.length) {
    if (bytes[pos] !== 0xff) { pos++; continue; }
    const marker = bytes[pos + 1];
    if (marker === 0xd8 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) { pos += 2; continue; }
    const len = dv.getUint16(pos + 2, false);
    const seg = bytes.subarray(pos + 4, pos + 2 + len);
    if (marker === 0xe0 && seg.length >= 12 && tdLatin1.decode(seg.subarray(0, 5)) === "JFIF\0") {
      const xd = dv.getUint16(pos + 12, false);
      if (seg[7] === 1) info.nominal_dpi = xd;
      else if (seg[7] === 2) info.nominal_dpi = xd * 2.54;
    } else if (marker === 0xc0 || marker === 0xc1 || marker === 0xc2) {
      info.bit_depth = seg[0];
      info.height = dv.getUint16(pos + 5, false);
      info.width = dv.getUint16(pos + 7, false);
      info.channels = seg[5];
      break;
    }
    pos += 2 + len;
  }
  if (info.width == null) info.error = "JPEG without frame header";
  return info;
}

// ---------------------------------------------------------------- vectors (EPS, PDF, SVG)

const GLYPH_MAP = {
  space: " ", hyphen: "-", minus: "-", period: ".", comma: ",", colon: ":", semicolon: ";",
  parenleft: "(", parenright: ")", slash: "/", fi: "fi", fl: "fl", ff: "ff", ffi: "ffi", ffl: "ffl",
  zero: "0", one: "1", two: "2", three: "3", four: "4", five: "5", six: "6", seven: "7", eight: "8", nine: "9",
};

function glyphChar(name) {
  if (name.length === 1) return name;
  if (name in GLYPH_MAP) return GLYPH_MAP[name];
  if (name.startsWith("uni") && name.length === 7) {
    const code = parseInt(name.slice(3), 16);
    if (!Number.isNaN(code)) return String.fromCharCode(code).normalize("NFKC");
  }
  return "";
}

export function parseEpsBytes(bytes) {
  const info = { format: "eps", box: null, time: null, texts: [], texts_reliable: true, images: [], hues: new Set(), marks: 0, glyphs: 0, fonts_missing: [], inkscape: false, error: null };
  let data = bytes;
  if (data.length >= 12 && data[0] === 0xc5 && data[1] === 0xd0 && data[2] === 0xd3 && data[3] === 0xc6) {
    const dv = new DataView(data.buffer, data.byteOffset, data.byteLength);
    const off = dv.getUint32(4, true), len = dv.getUint32(8, true);
    data = data.subarray(off, off + len);
  }
  const head = tdLatin1.decode(data.subarray(0, Math.min(data.length, 65536)));
  if (!head.startsWith("%!")) { info.error = "not a PostScript file"; return info; }
  const text = tdLatin1.decode(data);
  const hm = /^%%HiResBoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)/m.exec(text)
    || /^%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)/m.exec(text);
  if (!hm) { info.error = "missing %%BoundingBox"; return info; }
  info.box = hm.slice(1, 5).map(Number);
  const dm = /^%%CreationDate:\s*(.*)$/m.exec(text);
  if (dm) info.time = parseDate(dm[1]);
  // Detect embedded colorimage without catastrophic regex backtracking on MB hex payloads
  let searchPos = 0;
  const imgRanges = [];
  while (true) {
    const ci = text.indexOf("colorimage", searchPos);
    if (ci < 0) break;
    const pre = text.slice(Math.max(0, ci - 220), ci);
    const m = /(\d+)\s+(\d+)\s+8\s*\[\s*[-\d.\s]+\]\s*\{[^}]*\}(?:\s*bind)?\s+(?:true|false)\s+(\d+)\s*$/.exec(pre);
    if (m) {
      const iw = +m[1], ih = +m[2], ncomp = +m[3];
      const hexStart = ci + 10;
      let hexEnd = text.indexOf("grestore", hexStart);
      if (hexEnd < 0) hexEnd = Math.min(text.length, hexStart + iw * ih * ncomp * 2 + Math.ceil((iw * ih * ncomp * 2) / 60) * 2 + 64);
      imgRanges.push([hexStart, hexEnd]);
      // Sample RGB hues from inline hex image (fast O(4000) stride)
      if (ncomp === 3) {
        const hexBody = text.slice(hexStart, hexEnd).replace(/[^0-9a-fA-F]/g, "");
        const npix = Math.min(iw * ih, Math.floor(hexBody.length / 6));
        const step = Math.max(1, Math.floor(npix / 4000));
        const hcnt = new Int32Array(12);
        let sampled = 0;
        for (let p = 0; p < npix; p += step) {
          const o = p * 6;
          const r = parseInt(hexBody.slice(o, o + 2), 16);
          const g = parseInt(hexBody.slice(o + 2, o + 4), 16);
          const b = parseInt(hexBody.slice(o + 4, o + 6), 16);
          const hb = hueBin(r, g, b);
          if (hb >= 0) hcnt[hb]++;
          sampled++;
        }
        for (let h = 0; h < 12; h++) if (sampled && hcnt[h] / sampled >= 0.02) info.hues.add(h);
      }
      info.images.push({ w: iw, h: ih, box: [...info.box], features: ncomp === 3 ? { sampled: true } : null });
      searchPos = hexEnd;
    } else {
      searchPos = ci + 10;
    }
  }
  // Strip large inline image payloads before scanning drawing/text commands
  let scanText = text;
  if (imgRanges.length) {
    let out = "", last = 0;
    for (const [a, b] of imgRanges) { out += text.slice(last, a); last = b; }
    scanText = out + text.slice(last);
  }
  // Extract hues from setrgbcolor
  for (const m of scanText.matchAll(/([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+setrgbcolor\b/g)) {
    const hb = hueBin(Math.round(+m[1] * 255), Math.round(+m[2] * 255), Math.round(+m[3] * 255));
    if (hb >= 0) info.hues.add(hb);
  }
  // Extract words from glyphshow runs (merging ligature blocks sharing translate)
  const gMatches = [...scanText.matchAll(/\/([A-Za-z0-9_]+)\s+glyphshow\b/g)];
  if (gMatches.length) {
    info.glyphs = gMatches.length;
    const blocks = scanText.split(/\bgsave\b/);
    let lastTrans = null, buf = "";
    for (const blk of blocks) {
      const gs = [...blk.matchAll(/\/([A-Za-z0-9_]+)\s+glyphshow\b/g)];
      if (!gs.length) continue;
      const tr = /([-\d.]+)\s+([-\d.]+)\s+translate\b/.exec(blk);
      const tkey = tr ? `${tr[1]},${tr[2]}` : null;
      const word = gs.map((g) => glyphChar(g[1])).join("");
      if (tkey && tkey === lastTrans) buf += word;
      else {
        if (buf.trim()) info.texts.push(buf.trim());
        buf = word;
        lastTrans = tkey;
      }
    }
    if (buf.trim()) info.texts.push(buf.trim());
  }
  for (const m of scanText.matchAll(/\(([^()]*)\)\s+show\b/g)) {
    info.glyphs += m[1].length;
    if (m[1].trim()) info.texts.push(m[1].trim());
  }
  const strokes = (scanText.match(/\b(?:stroke|fill|eofill|rectfill|rectstroke)\b/g) || []).length;
  info.marks = Math.max(0, strokes - 1);
  return info;
}

export async function parsePdfBytes(bytes, isAi = false) {
  const info = { format: isAi ? "ai" : "pdf", box: null, time: null, texts: [], texts_reliable: true, images: [], hues: new Set(), marks: 0, glyphs: 0, fonts_missing: [], inkscape: false, error: null };
  const text = tdLatin1.decode(bytes);
  if (!text.startsWith("%PDF")) {
    if (text.startsWith("%!")) return parseEpsBytes(bytes);
    info.error = "not a PDF file";
    return info;
  }
  const bm = /\/(?:CropBox|MediaBox)\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]/.exec(text);
  if (!bm) { info.error = "PDF page without MediaBox"; return info; }
  const b = bm.slice(1, 5).map(Number);
  info.box = [Math.min(b[0], b[2]), Math.min(b[1], b[3]), Math.max(b[0], b[2]), Math.max(b[1], b[3])];
  const dm = /\/(?:ModDate|CreationDate)\s*\(([^)]+)\)/.exec(text);
  if (dm) info.time = parseDate(dm[1]);
  // Scan streams for content (hues, text, paths) and Image XObjects
  const objRe = /(\d+)\s+\d+\s+obj\b([\s\S]*?)endobj\b/g;
  let om;
  const imgObjs = [];
  const streams = [];
  while ((om = objRe.exec(text)) !== null) {
    const body = om[2];
    if (/\/Subtype\s*\/Image\b/.test(body)) {
      const wm = /\/Width\s+(\d+)/.exec(body), hm = /\/Height\s+(\d+)/.exec(body);
      if (wm && hm) imgObjs.push({ w: +wm[1], h: +hm[1] });
    }
    const sm = /stream\r?\n/.exec(body);
    const em = /endstream/.exec(body);
    if (sm && em && !/\/Subtype\s*\/Image\b/.test(body) && /\/FlateDecode\b/.test(body)) {
      const startOff = om.index + om[0].indexOf(body) + sm.index + sm[0].length;
      const endOff = om.index + om[0].indexOf(body) + em.index;
      let sBytes = bytes.subarray(startOff, endOff);
      while (sBytes.length && (sBytes[sBytes.length - 1] === 10 || sBytes[sBytes.length - 1] === 13)) {
        sBytes = sBytes.subarray(0, sBytes.length - 1);
      }
      try {
        const dec = await decompress(sBytes, "deflate");
        streams.push(tdLatin1.decode(dec));
      } catch { /* skip non-standard stream */ }
    }
  }
  for (const s of streams) {
    for (const m of s.matchAll(/([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+(?:rg|RG)\b/g)) {
      const hb = hueBin(Math.round(+m[1] * 255), Math.round(+m[2] * 255), Math.round(+m[3] * 255));
      if (hb >= 0) info.hues.add(hb);
    }
    info.marks += (s.match(/\b(?:S|s|f|F|f\*|B|B\*|b|b\*)\b/g) || []).length;
    for (const bt of s.matchAll(/BT\b([\s\S]*?)ET\b/g)) {
      const parts = [];
      for (const sm of bt[1].matchAll(/\(([^()]*)\)/g)) {
        parts.push(sm[1]);
        info.glyphs += sm[1].length;
      }
      const joined = parts.join("").trim();
      if (joined) info.texts.push(joined);
    }
  }
  for (const im of imgObjs) info.images.push({ w: im.w, h: im.h, box: [...info.box], features: null });
  return info;
}

export async function parseSvgBytes(bytes) {
  let raw = bytes;
  if (raw.length >= 2 && raw[0] === 0x1f && raw[1] === 0x8b) raw = await decompress(raw, "gzip");
  const text = tdUtf8.decode(raw);
  const info = { format: "svg", box: null, time: null, texts: [], texts_reliable: true, images: [], hues: new Set(), marks: 0, glyphs: 0, fonts_missing: [], inkscape: false, error: null };
  if (!text.includes("<svg")) { info.error = "not an SVG file"; return info; }
  const svgTag = /<svg\b([^>]*)>/i.exec(text)?.[1] || "";
  const vb = /viewBox\s*=\s*["']([^"']+)["']/i.exec(svgTag);
  if (vb) {
    const v = vb[1].match(/[-+]?(?:\d+\.?\d*|\.\d+)/g)?.map(Number) || [];
    if (v.length === 4 && v[2] > 0 && v[3] > 0) info.box = [v[0], v[1], v[0] + v[2], v[1] + v[3]];
  }
  if (!info.box) { info.error = "SVG without viewBox or size"; return info; }
  info.inkscape = text.slice(0, 4000).includes("inkscape") || text.slice(0, 4000).includes("sodipodi");
  const dm = /<(?:\w+:)?date>([^<]+)<\/(?:\w+:)?date>/i.exec(text);
  if (dm) info.time = parseDate(dm[1]);
  for (const cm of text.matchAll(/<!--([\s\S]*?)-->/g)) {
    const c = cm[1].trim();
    if (c && !c.includes("http") && !/^(?:created with|generator)/i.test(c)) info.texts.push(c);
  }
  for (const tm of text.matchAll(/<text\b[^>]*>([\s\S]*?)<\/text>/gi)) {
    const s = tm[1].replace(/<[^>]+>/g, "").trim();
    if (s) { info.texts.push(s); info.glyphs += s.length; }
  }
  for (const cm of text.matchAll(/#([0-9a-fA-F]{6})\b/g)) {
    const h = cm[1];
    const hb = hueBin(parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16));
    if (hb >= 0) info.hues.add(hb);
  }
  info.marks = (text.match(/<(?:path|rect|circle|ellipse|line|polyline|polygon)\b/gi) || []).length;
  return info;
}

// ---------------------------------------------------------------- sources (.drawio, .py, .ipynb)

function unescapeXml(s) {
  return s
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCharCode(parseInt(d, 10)))
    .replace(/&(lt|gt|amp|quot|apos|nbsp);/g, (m) => ({ "&lt;": "<", "&gt;": ">", "&amp;": "&", "&quot;": '"', "&apos;": "'", "&nbsp;": " " }[m]));
}

export async function parseSourceBytes(bytes, ext) {
  const text = tdUtf8.decode(bytes);
  const info = { format: ext, texts: [], time: null, labels_exact: false, error: null };
  if (ext === "drawio" || ext === "dio") {
    info.labels_exact = true;
    const mm = /<mxfile\b[^>]*\bmodified="([^"]+)"/.exec(text);
    if (mm) info.time = parseDate(mm[1]);
    const bodies = [text];
    for (const dm of text.matchAll(/<diagram\b[^>]*>([\s\S]*?)<\/diagram>/g)) {
      const inner = dm[1].trim();
      if (inner && !inner.includes("<")) {
        try {
          const bin = Uint8Array.from(atob(inner), (c) => c.charCodeAt(0));
          const dec = await decompress(bin, "deflate-raw");
          bodies.push(decodeURIComponent(tdUtf8.decode(dec)));
        } catch { /* ignore */ }
      }
    }
    for (const body of bodies) {
      for (const cm of body.matchAll(/<(?:mxCell|object|UserObject)\b([^>]*)>/g)) {
        const vm = /\b(?:value|label)="([^"]*)"/.exec(cm[1]);
        if (vm && vm[1]) {
          const s = unescapeXml(vm[1]).replace(/<br\s*\/?>/gi, " ").replace(/<[^>]+>/g, "").replace(/\xa0/g, " ").trim();
          if (s) info.texts.push(s);
        }
      }
    }
    return info;
  }
  let code = text;
  if (ext === "ipynb") {
    try {
      const nb = JSON.parse(text);
      code = (nb.cells || []).filter((c) => c.cell_type === "code").map((c) => (c.source || []).join("")).join("\n");
    } catch { info.error = "unreadable notebook"; return info; }
  }
  for (const sm of code.matchAll(/(["'])((?:(?!\1)[^\\\n]|\\.)*)\1/g)) {
    if (sm[2]) info.texts.push(sm[2]);
  }
  return info;
}

// ---------------------------------------------------------------- audit engine

function classify(feats) {
  if (!feats) return "line";
  if (feats.coverage >= 0.5 && feats.colours >= 96) return "photo";
  if (feats.coverage >= 0.15 && feats.colours >= 64) return "mixed";
  return "line";
}

function dilHues(s) {
  const out = new Set();
  for (const h of s) for (const d of [-1, 0, 1]) out.add((h + d + 12) % 12);
  return out;
}

function finding(unit, code, level, files, message, data = {}) {
  return { unit, code, level, files: [...files].sort(), message, data };
}

/**
 * Audit an array of `{ rel: string, bytes: Uint8Array, mtime?: number }` entries.
 * Optional `opts`: `{ texRel, texText, preset, column, width, strict }`.
 */
export async function auditFiles(fileList, opts = {}) {
  let texRel = opts.texRel || null;
  let texText = opts.texText || null;
  if (texText == null) {
    const texs = fileList.filter((f) => extOf(f.rel) === "tex");
    if (texs.length === 1) {
      texRel = texs[0].rel;
      texText = tdUtf8.decode(texs[0].bytes);
    }
  }
  const tinfo = texText != null ? parseTexText(texText, opts.preset || null) : null;
  const preset = opts.preset || tinfo?.preset || PRESETS.default;
  const journal = PRESETS.journals[preset];
  const colIn = parseLength(journal.column);
  const textIn = parseLength(journal.text);
  const thresholds = PRESETS.thresholds;
  let defaultWidth = colIn, widthFrom = "preset:column";
  if (opts.width) {
    defaultWidth = parseLength(opts.width);
    if (!Number.isFinite(defaultWidth) || defaultWidth <= 0) throw new Error("print width must be a finite positive length");
    widthFrom = "cli";
  }
  else if (opts.column === "double") { defaultWidth = textIn; widthFrom = "preset:text"; }

  const findings = [];
  const units = new Map();
  const entries = [];

  for (const f of fileList) {
    const rel = f.rel.replace(/\\/g, "/");
    const ext = extOf(rel);
    if (!KNOWN_EXT.has(ext) || ext === "tex") continue;
    let info = null, error = null;
    try {
      if (ext === "png") info = await parsePngBytes(f.bytes, rel, true);
      else if (ext === "tif" || ext === "tiff") info = parseTiffBytes(f.bytes);
      else if (ext === "jpg" || ext === "jpeg") info = parseJpegBytes(f.bytes);
      else if (ext === "eps" || ext === "ps") info = parseEpsBytes(f.bytes);
      else if (ext === "pdf" || ext === "ai") info = await parsePdfBytes(f.bytes, ext === "ai");
      else if (ext === "svg" || ext === "svgz") info = await parseSvgBytes(f.bytes);
      else if (SOURCE_EXT.has(ext)) info = await parseSourceBytes(f.bytes, ext);
    } catch (e) {
      error = `${e.name}: ${e.message}`;
    }
    const slots = ext === "ai" ? ["source"] : slotsFor(rel, Boolean(info?.inkscape));
    const fid = figureId(rel);
    if (!safeName(rel)) {
      findings.push(finding(fid ? unitKey(fid) : "-", "bad-filename", "FAIL", [rel], "file name contains spaces or characters outside [A-Za-z0-9._-]"));
    }
    if (!fid) {
      findings.push(finding("-", "unmapped-file", "WARN", [rel], "file does not map to a figure number"));
      continue;
    }
    const unit = unitKey(fid);
    const entry = { rel, ext, info, error, slots, unit, mtime: f.mtime ?? 0, pseudo: false };
    entries.push(entry);
    if (!units.has(unit)) units.set(unit, []);
    units.get(unit).push(entry);
    const err = error || info?.error;
    if (err && !(RASTER_EXT.has(ext) && info?.width)) {
      findings.push(finding(unit, "unreadable", "FAIL", [rel], `cannot parse: ${err}`));
    }
  }

  if (!units.size) findings.push(finding("-", "no-figures", "FAIL", [], "no files map to a numbered figure bundle"));

  // Collisions
  for (const [u, ents] of units) {
    const byExt = new Map();
    for (const e of ents) {
      const k = e.ext.replace("tiff", "tif").replace("jpeg", "jpg");
      if (!byExt.has(k)) byExt.set(k, []);
      byExt.get(k).push(e.rel);
    }
    for (const [ext, rels] of byExt) {
      if (rels.length > 1) findings.push(finding(u, "id-collision", "FAIL", rels, `${rels.length} .${ext} files map to ${u}`));
    }
  }

  const unitAspect = (u) => {
    const ents = [...(units.get(u) || [])].sort((a, b) => (a.rel < b.rel ? -1 : 1));
    for (const e of ents) if (RASTER_EXT.has(e.ext) && e.info?.width && e.info?.height) return e.info.width / e.info.height;
    for (const e of ents) if (VECTOR_EXT.has(e.ext) && e.info?.box) { const b = e.info.box; return (b[2] - b[0]) / (b[3] - b[1]); }
    return null;
  };

  // Manuscript closure
  const unitWidth = new Map(), unitWidthFrom = new Map(), referenced = new Set();
  if (tinfo) {
    const relMap = new Map(entries.map((e) => [e.rel.toLowerCase(), e]));
    const envOf = new Map();
    for (const inc of tinfo.includes) {
      let target = null;
      const cands = [inc.path, ...tinfo.graphicspath.map((gp) => `${gp.replace(/\/+$/, "")}/${inc.path}`)];
      for (const rawC of cands) {
        const c = rawC.replace(/^\.\//, "").toLowerCase();
        for (const ext of ["", ".pdf", ".eps", ".png", ".tif", ".svg", ".jpg"]) {
          if (relMap.has(c + ext)) { target = relMap.get(c + ext).unit; break; }
          const base = basename(c + ext);
          for (const [r, e] of relMap) if (basename(r) === base) { target = e.unit; break; }
          if (target) break;
        }
        if (target) break;
      }
      if (!target) {
        const fid = figureId(inc.path);
        if (fid && units.has(unitKey(fid))) target = unitKey(fid);
      }
      if (!target) {
        const fid = figureId(inc.path);
        findings.push(finding(fid ? unitKey(fid) : "-", "tex-missing-file", "FAIL", [inc.path], `line ${inc.line} includes ${inc.path} but no matching file is in the bundle`));
        continue;
      }
      referenced.add(target);
      if (!envOf.has(target)) envOf.set(target, []);
      envOf.get(target).push(inc);
      let w = inc.width_in;
      if (w == null && inc.height_in != null) {
        const asp = unitAspect(target);
        if (asp) w = inc.height_in * asp;
      }
      if (w == null) w = inc.env === "figure*" ? textIn : colIn;
      if (w > (unitWidth.get(target) || 0)) {
        unitWidth.set(target, w);
        unitWidthFrom.set(target, `tex:${inc.line}`);
      }
      if (inc.width_in && inc.height_in && !inc.keepaspect) {
        const asp = unitAspect(target);
        if (asp) {
          const want = inc.width_in / inc.height_in;
          if (Math.abs(want / asp - 1) > 0.01) {
            findings.push(finding(target, "tex-distortion", "FAIL", [inc.path],
              `line ${inc.line} forces width/height ratio ${want.toFixed(3)} but the figure is ${asp.toFixed(3)}`,
              { forced: r3(want), actual: r3(asp) }));
          }
        }
      }
    }
    for (const [u, incs] of envOf) {
      if (incs.length > 1 && new Set(incs.map((i) => i.line)).size > 1) {
        findings.push(finding(u, "tex-duplicate", "WARN", [...new Set(incs.map((i) => i.path))], `${u} is included ${incs.length} times`));
      }
    }
    for (const [u, ents] of units) {
      const parent = u.replace(/[a-z]+$/, "");
      const kids = [...units.keys()].filter((k) => k !== u && k.replace(/[a-z]+$/, "") === u);
      if (referenced.has(u) || referenced.has(parent) || kids.some((k) => referenced.has(k))) continue;
      findings.push(finding(u, "orphan-figure", "WARN", ents.map((e) => e.rel), `${u} is not referenced by the manuscript`));
    }
  }

  // Slots
  for (const [u, ents] of units) {
    const slots = new Set(ents.flatMap((e) => e.slots));
    const parent = u.replace(/[a-z]+$/, "");
    const kids = [...units.keys()].filter((k) => k !== u && k.replace(/[a-z]+$/, "") === u);
    if (parent !== u && (units.get(parent) || []).some((e) => e.slots.includes("source"))) slots.add("source");
    if (kids.length && slots.size === 1 && slots.has("source")) continue;
    if (!slots.has("raster")) findings.push(finding(u, "missing-raster", "FAIL", ents.map((e) => e.rel), `${u} has no PNG/TIFF export`));
    if (!slots.has("vector")) findings.push(finding(u, "missing-vector", "FAIL", ents.map((e) => e.rel), `${u} has no EPS/PDF/SVG export`));
    if (!slots.has("source")) findings.push(finding(u, "missing-source", "WARN", ents.map((e) => e.rel), `${u} has no editable source`));
  }

  // Resolution & vector integrity
  const dpiRows = new Map();
  for (const e of entries) {
    const u = e.unit, info = e.info, wIn = unitWidth.get(u) ?? defaultWidth;
    if (RASTER_EXT.has(e.ext) && info?.width) {
      const kind = classify(info.features);
      const thr = thresholds[kind];
      const eff = info.width / wIn;
      if (!dpiRows.has(u)) dpiRows.set(u, []);
      dpiRows.get(u).push({ file: e.rel, px: info.width, eff: r1(eff), nominal: info.nominal_dpi ? r1(info.nominal_dpi) : null, kind, threshold: thr });
      if (eff < thr) {
        const nom = info.nominal_dpi ? ` (header claims ${r1(info.nominal_dpi)} dpi)` : "";
        findings.push(finding(u, "low-dpi", "FAIL", [e.rel], `${info.width} px over ${wIn.toFixed(2)} in = ${r1(eff).toFixed(1)} dpi < ${thr} (${kind})${nom}`,
          { eff: r1(eff), threshold: thr, width_in: r3(wIn) }));
      }
      if (e.ext === "jpg" || e.ext === "jpeg") {
        findings.push(finding(u, "lossy-raster", "WARN", [e.rel], "JPEG compression blurs line art; export PNG or TIFF"));
      }
    }
    if ((VECTOR_EXT.has(e.ext) || e.ext === "ai") && info?.box && e.ext !== "ai") {
      if (info.images.length === 1 && info.marks <= 2 && info.glyphs === 0) {
        e.pseudo = true;
        const im = info.images[0];
        const eff = im.w / wIn;
        const thr = thresholds.line;
        findings.push(finding(u, "pseudo-vector", eff < thr ? "FAIL" : "WARN", [e.rel],
          `.${e.ext} wraps a single ${im.w}x${im.h} bitmap (${r1(eff).toFixed(1)} dpi at ${wIn.toFixed(2)} in)`,
          { eff: r1(eff), threshold: thr }));
      }
    }
  }

  // Drift (aspect, text, colour, embedded time)
  for (const [u, ents] of units) {
    const rasters = ents.filter((e) => RASTER_EXT.has(e.ext) && e.info?.width).sort((a, b) => (a.rel < b.rel ? -1 : 1));
    const vectors = ents.filter((e) => (VECTOR_EXT.has(e.ext) || e.ext === "ai") && e.info?.box).sort((a, b) => (a.rel < b.rel ? -1 : 1));
    const sources = ents.filter((e) => SOURCE_EXT.has(e.ext) && e.ext !== "ai" && e.info).sort((a, b) => (a.rel < b.rel ? -1 : 1));
    const aspects = [
      ...rasters.map((e) => [e.rel, e.info.width / e.info.height]),
      ...vectors.map((e) => [e.rel, (e.info.box[2] - e.info.box[0]) / (e.info.box[3] - e.info.box[1])]),
    ];
    if (aspects.length >= 2) {
      const ref = aspects[0];
      const bad = aspects.slice(1).filter((a) => Math.abs(a[1] / ref[1] - 1) > 0.005);
      if (bad.length) {
        findings.push(finding(u, "drift-aspect", "FAIL", [ref[0], ...bad.map((b) => b[0])],
          "aspect ratio differs: " + [ref, ...bad].map(([n, a]) => `${n} ${a.toFixed(4)}`).join(", ")));
      }
    }
    const vecTokens = vectors.filter((e) => e.info.texts_reliable && e.info.texts.length).map((e) => [e.rel, textTokens(e.info.texts)]);
    for (let i = 0; i + 1 < vecTokens.length; i++) {
      const [na, ta] = vecTokens[i], [nb, tb] = vecTokens[i + 1];
      const diff = [...new Set([...ta].filter((x) => !tb.has(x)).concat([...tb].filter((x) => !ta.has(x))))].sort();
      if (diff.length) findings.push(finding(u, "drift-text", "FAIL", [na, nb], `text differs between exports: ${diff.slice(0, 8).join(", ")}`, { tokens: diff }));
    }
    for (const s of sources) {
      const st = textTokens(s.info.texts);
      if (!st.size) continue;
      for (const [name, vt] of vecTokens) {
        const diff = s.info.labels_exact
          ? [...new Set([...st].filter((x) => !vt.has(x)).concat([...vt].filter((x) => !st.has(x))))].sort()
          : [...vt].filter((t) => !st.has(t) && !t.startsWith("(")).sort();
        if (diff.length) findings.push(finding(u, "drift-text", "FAIL", [s.rel, name], `labels in ${s.rel} and ${name} disagree: ${diff.slice(0, 8).join(", ")}`, { tokens: diff }));
      }
    }
    // Global hues
    const cviews = [];
    for (const e of rasters) if (e.info.features) {
      const hs = new Set(), ha = new Set();
      e.info.features.hues.forEach((f, i) => { if (f >= 0.02) hs.add(i); if (f >= 0.001) ha.add(i); });
      cviews.push([e.rel, hs, ha]);
    }
    for (const e of vectors) if (!e.pseudo && (e.info.marks || e.info.images.length) && e.info.images.every((im) => im.features)) {
      cviews.push([e.rel, e.info.hues, e.info.hues]);
    }
    if (cviews.length >= 2) {
      const ref = cviews[0];
      for (const other of cviews.slice(1)) {
        const dOther = dilHues(other[2]), dRef = dilHues(ref[2]);
        const extra = [...ref[1]].some((h) => !dOther.has(h));
        const missing = [...other[1]].some((h) => !dRef.has(h));
        if (extra || missing) {
          findings.push(finding(u, "drift-colour", "FAIL", [ref[0], other[0]], `hue sets differ: ${ref[0]} vs ${other[0]}`));
        }
      }
    }
    // Embedded timestamps only
    const exportsT = [];
    for (const e of [...rasters, ...vectors]) {
      const t = toEpoch(e.info.time);
      if (t) exportsT.push([e.rel, t]);
    }
    if (exportsT.length >= 2) {
      exportsT.sort((a, b) => a[1][0] - b[1][0]);
      const lo = exportsT[0], hi = exportsT[exportsT.length - 1];
      const slack = lo[1][1] || hi[1][1] ? 14 * 3600 : 0;
      if (hi[1][0] - lo[1][0] > 3600 + slack) {
        findings.push(finding(u, "drift-time", "WARN", [lo[0], hi[0]], `${hi[0]} was exported ${((hi[1][0] - lo[1][0]) / 3600).toFixed(1)} h after ${lo[0]}`));
      }
    }
    if (exportsT.length) {
      const newest = Math.max(...exportsT.map(([, t]) => t[0]));
      const naive = exportsT.some(([, t]) => t[1]);
      for (const s of sources) {
        const t = toEpoch(s.info.time);
        if (!t) continue;
        const slack = naive || t[1] ? 14 * 3600 : 0;
        if (t[0] > newest + 600 + slack) {
          findings.push(finding(u, "drift-time", "WARN", [s.rel], `${s.rel} was edited ${((t[0] - newest) / 3600).toFixed(1)} h after the newest export`));
        }
      }
    }
  }

  findings.sort((a, b) => cmpNatural(a.unit, b.unit) || (a.code < b.code ? -1 : a.code > b.code ? 1 : 0));
  const unitRows = [...units.keys()].sort(cmpNatural).map((u) => {
    const ents = units.get(u);
    const lv = findings.filter((f) => f.unit === u).map((f) => f.level);
    const status = lv.includes("FAIL") ? "FAIL" : lv.includes("WARN") ? "WARN" : "PASS";
    return {
      unit: u,
      files: {
        source: ents.filter((e) => e.slots.includes("source")).map((e) => e.rel).sort(),
        vector: ents.filter((e) => e.slots.includes("vector")).map((e) => e.rel).sort(),
        raster: ents.filter((e) => e.slots.includes("raster")).map((e) => e.rel).sort(),
      },
      width_in: r3(unitWidth.get(u) ?? defaultWidth),
      width_from: unitWidthFrom.get(u) ?? widthFrom,
      dpi: (dpiRows.get(u) || []).sort((a, b) => (a.file < b.file ? -1 : 1)),
      status,
    };
  });
  const nFail = findings.filter((f) => f.level === "FAIL").length;
  const nWarn = findings.filter((f) => f.level === "WARN").length;
  return {
    tool: "figrelease",
    version: VERSION,
    preset,
    column_in: r3(colIn),
    text_in: r3(textIn),
    tex: texRel ? basename(texRel) : null,
    strict: Boolean(opts.strict),
    units: unitRows,
    findings,
    summary: { FAIL: nFail, WARN: nWarn, units: unitRows.length, files: entries.length, pass: nFail === 0 && (!opts.strict || nWarn === 0) },
  };
}

// ---------------------------------------------------------------- SVG dashboard renderer

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function checklist(report) {
  const literal = (value) => {
    const text = value.replace(/[\r\n]+/g, " ");
    const size = (text.match(/`+/g) || []).reduce((n, s) => Math.max(n, s.length), 0);
    const fence = "`".repeat(size + 1);
    return fence + " " + text + " " + fence;
  };
  const groups = { Blocking: [], Advisory: [] };
  for (const item of report.findings) {
    const section = item.level === "FAIL" || report.strict ? "Blocking" : "Advisory";
    const files = item.files.map(literal).join(", ");
    const label = literal(item.unit === "-" ? "bundle" : item.unit);
    const line = `- [ ] **${item.level}** ${label} · ${literal(item.code)} · ${literal(item.message)}`;
    groups[section].push(files ? line + " — " + files : line);
  }
  const lines = ["# Figure review", "", "Result · " + (report.summary.pass ? "PASS" : "FAIL")];
  for (const [title, rows] of Object.entries(groups)) {
    lines.push("", `## ${title} (${rows.length})`, "", ...(rows.length ? rows : ["None."]));
  }
  return lines.join("\n") + "\n";
}

export function dashboardSvg(report) {
  const { INK, MUTED, RULE, PANEL, PASS, WARN, FAIL, SLOT, FONT } = TOKENS;
  const units = report.units;
  const rowH = 30, top = 92, width = 880, height = top + rowH * Math.max(1, units.length) + 64;
  const col = { unit: 24, slots: 120, dpi: 300, drift: 590, status: 800 };
  const sc = { PASS, WARN, FAIL };
  const s = report.summary;
  const out = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${FONT}">`,
    `<rect width="${width}" height="${height}" fill="#ffffff"/>`,
    `<text x="24" y="32" font-size="17" font-weight="700" fill="${INK}">Figure bundle acceptance</text>`,
    `<text x="24" y="52" font-size="11" fill="${MUTED}">figrelease ${esc(report.version)} · preset ${esc(report.preset)} · column ${report.column_in.toFixed(2)} in · text ${report.text_in.toFixed(2)} in${report.tex ? " · " + esc(report.tex) : ""}</text>`,
    `<text x="${width - 24}" y="32" font-size="13" font-weight="700" fill="${s.pass ? PASS : FAIL}" text-anchor="end">${s.pass ? "PASS" : "FAIL"}</text>`,
    `<text x="${width - 24}" y="52" font-size="11" fill="${MUTED}" text-anchor="end">${s.units} figures · ${s.FAIL} FAIL · ${s.WARN} WARN</text>`,
  ];
  for (const [k, label] of [["unit", "Figure"], ["slots", "Source · Vector · Raster"], ["dpi", "Effective DPI at print width"], ["drift", "Cross-format drift"], ["status", "Status"]]) {
    out.push(`<text x="${col[k]}" y="${top - 14}" font-size="10" font-weight="700" fill="${MUTED}">${label}</text>`);
  }
  out.push(`<line x1="24" y1="${top - 8}" x2="${width - 24}" y2="${top - 8}" stroke="${RULE}" stroke-width="1"/>`);
  units.forEach((u, i) => {
    const y = top + i * rowH, cy = y + rowH / 2;
    if (i % 2 === 0) out.push(`<rect x="16" y="${y}" width="${width - 32}" height="${rowH}" fill="${PANEL}"/>`);
    out.push(`<text x="${col.unit}" y="${(cy + 4).toFixed(1)}" font-size="12" font-weight="700" fill="${INK}">${esc(u.unit)}</text>`);
    ["source", "vector", "raster"].forEach((slot, k) => {
      const x = col.slots + k * 56, have = u.files[slot].length > 0;
      out.push(`<rect x="${x}" y="${(cy - 8).toFixed(1)}" width="48" height="16" rx="3" fill="${have ? SLOT : "#ffffff"}" stroke="${have ? SLOT : FAIL}"/>`);
      out.push(`<text x="${x + 24}" y="${(cy + 3).toFixed(1)}" font-size="9" text-anchor="middle" fill="${have ? "#ffffff" : FAIL}">${slot.slice(0, 3).toUpperCase()}</text>`);
    });
    const barX = col.dpi, barW = 250;
    out.push(`<line x1="${barX}" y1="${cy.toFixed(1)}" x2="${barX + barW}" y2="${cy.toFixed(1)}" stroke="${RULE}" stroke-width="4" stroke-linecap="round"/>`);
    if (u.dpi.length) {
      const d = u.dpi.reduce((a, b) => (a.eff / a.threshold <= b.eff / b.threshold ? a : b));
      const scale = barW / (d.threshold * 2);
      const tx = barX + d.threshold * scale, ex = barX + Math.min(d.eff, d.threshold * 2) * scale;
      const colr = d.eff >= d.threshold ? PASS : FAIL;
      out.push(`<line x1="${barX}" y1="${cy.toFixed(1)}" x2="${ex.toFixed(1)}" y2="${cy.toFixed(1)}" stroke="${colr}" stroke-width="4" stroke-linecap="round"/>`);
      out.push(`<line x1="${tx.toFixed(1)}" y1="${(cy - 7).toFixed(1)}" x2="${tx.toFixed(1)}" y2="${(cy + 7).toFixed(1)}" stroke="${INK}" stroke-width="1.2"/>`);
      out.push(`<text x="${(barX + barW + 6).toFixed(1)}" y="${(cy + 3).toFixed(1)}" font-size="9" fill="${colr}">${Math.round(d.eff)} / ${d.threshold} dpi (${d.kind})</text>`);
    }
    const codes = new Map(report.findings.filter((f) => f.unit === u.unit).map((f) => [f.code, f.level]));
    DRIFT_CODES.forEach((code, k) => {
      const x = col.drift + 24 + k * 38, lvl = codes.get(code);
      out.push(`<circle cx="${x}" cy="${cy.toFixed(1)}" r="6" fill="${lvl ? sc[lvl] : "#ffffff"}" stroke="${lvl ? sc[lvl] : RULE}" stroke-width="1"/>`);
    });
    out.push(`<rect x="${col.status}" y="${(cy - 9).toFixed(1)}" width="54" height="18" rx="9" fill="${sc[u.status]}"/>`);
    out.push(`<text x="${col.status + 27}" y="${(cy + 3.5).toFixed(1)}" font-size="10" font-weight="700" text-anchor="middle" fill="#ffffff">${u.status}</text>`);
  });
  DRIFT_CODES.forEach((code, k) => {
    out.push(`<text x="${col.drift + 24 + k * 38}" y="${top - 22}" font-size="8.5" text-anchor="middle" fill="${MUTED}">${code.split("-")[1]}</text>`);
  });
  out.push(`<text x="24" y="${top + rowH * Math.max(1, units.length) + 22}" font-size="9.5" fill="${MUTED}">Bar: effective DPI = pixel width / print width; tick = threshold for the detected figure class. Dots: aspect, layout, text, colour, time drift signals.</text>`);
  out.push("</svg>\n");
  return out.join("\n");
}
