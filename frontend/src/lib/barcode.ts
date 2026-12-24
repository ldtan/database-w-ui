/** Barcode cells: what a code reads as, and how to draw it.
 *
 *  `normalizeBarcode` mirrors `normalize_barcode` in
 *  backend/src/tables/columns/validation.py, and exists for the *preview*, not
 *  for enforcement: the form shows "check digit 1 will be added" or "needs 12 or
 *  13 digits" while somebody is still typing, and the server — which runs the
 *  same rules on every write — has the last word on what is stored. The two must
 *  agree, which is what `barcode.test.ts` pins with the codes the backend tests use.
 *
 *  **The encoder is imported dynamically**, as `qrcode` is in `lib/qr.ts`: a
 *  barcode is drawn by a form field and a record dialog that most sessions never
 *  open on a barcode column, and JsBarcode has no business in the entry chunk.
 */
import type { Column } from "./types";

export type BarcodeFormat = "code128" | "ean13" | "upca";

export const BARCODE_FORMATS: { value: BarcodeFormat; label: string; hint: string }[] = [
  {
    value: "code128",
    label: "Code 128",
    hint: "Any letters, digits and symbols — IDs, badges, asset tags.",
  },
  {
    value: "ean13",
    label: "EAN-13",
    hint: "13-digit retail product codes. The check digit is added if left off.",
  },
  {
    value: "upca",
    label: "UPC-A",
    hint: "12-digit North American product codes. The check digit is added if left off.",
  },
];

const LABELS: Record<BarcodeFormat, string> = {
  code128: "Code 128",
  ean13: "EAN-13",
  upca: "UPC-A",
};

/** Mirrors `BARCODE_MAX_LENGTH`. */
export const BARCODE_MAX_LENGTH = 80;

/** Past this many characters a Code 128 symbol is wider than most labels, and its
 *  bars get thin enough that a phone camera struggles at a badge's size. Advice,
 *  not a limit — the counterpart of `DENSE_VERSION_FROM` for a QR code. */
export const WIDE_FROM = 24;

const GTIN_LENGTHS: Record<"ean13" | "upca", number> = { ean13: 13, upca: 12 };
const SEPARATORS_RE = /[\s-]/g;
const DIGITS_RE = /^[0-9]+$/;
const PRINTABLE_ASCII_RE = /^[\x20-\x7e]*$/;

export function barcodeFormat(column: Column): BarcodeFormat {
  const fmt = column.config.barcode_format;
  return fmt === "ean13" || fmt === "upca" ? fmt : "code128";
}

export function barcodeLabel(format: BarcodeFormat): string {
  return LABELS[format];
}

/** The GS1 check digit for the digits before it — EAN-13 and UPC-A alike. */
export function gtinCheckDigit(body: string): string {
  let total = 0;
  for (let i = 0; i < body.length; i++) {
    const digit = Number(body[body.length - 1 - i]);
    total += digit * (i % 2 === 0 ? 3 : 1);
  }
  return String((10 - (total % 10)) % 10);
}

/** What a typed value would be stored as, or why it cannot be.
 *
 *  `note` is set when the stored form differs from what was typed in a way worth
 *  saying out loud — a check digit the column is about to add — so the form can
 *  show it before the save rather than surprise anyone after it. */
export type BarcodeReading =
  | { ok: true; code: string; note?: string }
  | { ok: false; error: string };

export function normalizeBarcode(format: BarcodeFormat, raw: string): BarcodeReading {
  if (format === "code128") {
    const code = raw.trim();
    if (!code) return { ok: false, error: "Enter a code." };
    if (!PRINTABLE_ASCII_RE.test(code)) {
      const bad = [...code].find((ch) => !PRINTABLE_ASCII_RE.test(ch));
      return {
        ok: false,
        error: `Code 128 can only hold letters, digits and ASCII symbols, not “${bad}”.`,
      };
    }
    if (code.length > BARCODE_MAX_LENGTH) {
      return {
        ok: false,
        error: `A barcode can be at most ${BARCODE_MAX_LENGTH} characters.`,
      };
    }
    return { ok: true, code };
  }

  const total = GTIN_LENGTHS[format];
  const label = LABELS[format];
  let digits = raw.replace(SEPARATORS_RE, "");
  if (!digits) return { ok: false, error: "Enter a code." };
  if (format === "upca" && digits.length === 13 && digits.startsWith("0")) {
    digits = digits.slice(1);
  }
  if (!DIGITS_RE.test(digits)) {
    return { ok: false, error: `${label} is digits only.` };
  }
  if (digits.length === total - 1) {
    const check = gtinCheckDigit(digits);
    return {
      ok: true,
      code: digits + check,
      note: `Check digit ${check} will be added.`,
    };
  }
  if (digits.length !== total) {
    return {
      ok: false,
      error: `${label} has ${total - 1} digits, or ${total} with its check digit.`,
    };
  }
  const expected = gtinCheckDigit(digits.slice(0, -1));
  if (digits[digits.length - 1] !== expected) {
    return {
      ok: false,
      error: `Wrong check digit — expected ${expected}. A digit was probably mistyped.`,
    };
  }
  return { ok: true, code: digits };
}

/** The line under a barcode field, in one of three voices.
 *
 *  The same three `PhoneInput` uses, for the same reason: a code still being typed
 *  ("8 digits so far") is a *hint*, and must not look like an error — a half-typed
 *  EAN in a red ring is how a validating field becomes annoying. An error is
 *  something typing more cannot fix: a letter in an EAN, a wrong check digit. */
export type BarcodeStatus =
  | { voice: "hint" | "error" | "ok"; message: string }
  | null;

export function barcodeStatus(format: BarcodeFormat, text: string): BarcodeStatus {
  if (!text.trim()) return null;
  const reading = normalizeBarcode(format, text);
  if (reading.ok) {
    if (reading.note) return { voice: "ok", message: reading.note };
    if (format === "code128" && reading.code.length > WIDE_FROM) {
      return {
        voice: "hint",
        message:
          "Long codes print wide — past about 24 characters a small label may not scan.",
      };
    }
    return null;
  }
  if (format !== "code128") {
    const digits = text.replace(SEPARATORS_RE, "");
    const total = GTIN_LENGTHS[format];
    if (DIGITS_RE.test(digits) && digits.length < total - 1) {
      return {
        voice: "hint",
        message: `${digits.length} digit${digits.length === 1 ? "" : "s"} so far — ${LABELS[format]} needs ${total - 1}, or ${total} with the check digit.`,
      };
    }
  }
  return { voice: "error", message: reading.error };
}

/** A filter's value, tidied the way the column stores codes.
 *
 *  Applied on blur, never per keystroke — like a phone filter, rewriting the box
 *  mid-code would move the cursor out from under whoever is typing. For an exact
 *  match (`is`, `is not`) a complete code is normalised in full, so
 *  `4006-3813-3393` finds the stored `4006381333931`. For a partial match only the
 *  separators go: adding a check digit to a fragment would turn "contains these
 *  twelve digits" into a question about thirteen. */
export function normalizeBarcodeQuery(
  format: BarcodeFormat,
  text: string,
  exact: boolean,
): string {
  if (exact) {
    const reading = normalizeBarcode(format, text);
    if (reading.ok) return reading.code;
  }
  return format === "code128" ? text.trim() : text.replace(SEPARATORS_RE, "");
}

/** A drawn barcode as a PNG, for somebody who needs a picture rather than a vector.
 *
 *  Rendered at a multiple of the SVG's own size with smoothing off, so every bar
 *  stays a crisp whole number of pixels: a blurred bar edge is exactly what makes a
 *  barcode stop scanning once it is printed small. */
export async function barcodePng(svg: string, scale = 4): Promise<Blob> {
  const img = new Image();
  await new Promise<void>((resolve, reject) => {
    img.onload = () => resolve();
    img.onerror = () => reject(new Error("Could not render the barcode."));
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  });
  const canvas = document.createElement("canvas");
  canvas.width = img.naturalWidth * scale;
  canvas.height = img.naturalHeight * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Could not render the barcode.");
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Could not render the barcode."))),
      "image/png",
    ),
  );
}

/** Mirrors `DEFAULT_GENERATE_DIGITS`. */
export const DEFAULT_GENERATE_DIGITS = 6;

/** The code a generating column hands out as sequence number `n` — mirrors
 *  `generated_code`, for the column dialog's "codes will look like" line. */
export function generatedCode(
  format: BarcodeFormat,
  prefix: string,
  digits: number,
  n: number,
): string {
  const width =
    format === "code128" ? digits : GTIN_LENGTHS[format] - 1 - prefix.length;
  const body = `${prefix}${String(n).padStart(Math.max(width, 1), "0")}`;
  return format === "code128" ? body : body + gtinCheckDigit(body);
}

/** JsBarcode's name for each format. */
const JS_FORMATS: Record<BarcodeFormat, string> = {
  code128: "CODE128",
  ean13: "EAN13",
  upca: "UPC",
};

export interface EncodedBarcode {
  /** SVG markup, for inline display and for download at any size. */
  svg: string;
  /** The same drawing as a `data:image/svg+xml` URL, for an `<img>`. */
  dataUrl: string;
}

/** Draw a code, or explain why it cannot be drawn.
 *
 *  Normalised first, so a preview draws what will be *stored* — the check digit
 *  included — rather than what happens to be in the box. Drawn on white with the
 *  code printed under the bars: a scanner needs the light bars light in every
 *  theme, and a person needs the digits when the scanner fails. */
export async function encodeBarcode(
  value: string,
  format: BarcodeFormat,
): Promise<EncodedBarcode> {
  const reading = normalizeBarcode(format, value);
  if (!reading.ok) throw new Error(reading.error);

  const { default: JsBarcode } = await import("jsbarcode");
  const svgNode = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  let valid = true;
  try {
    JsBarcode(svgNode, reading.code, {
      format: JS_FORMATS[format],
      background: "#ffffff",
      lineColor: "#000000",
      margin: 10,
      height: 60,
      fontSize: 16,
      valid: (ok: boolean) => {
        valid = ok;
      },
    });
  } catch {
    valid = false;
  }
  if (!valid) {
    // Normalisation should have caught everything JsBarcode refuses; this is the
    // backstop for a disagreement between the two, worded for the person reading it.
    throw new Error(`This code cannot be drawn as ${LABELS[format]}.`);
  }
  svgNode.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  const svg = new XMLSerializer().serializeToString(svgNode);
  return {
    svg,
    dataUrl: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`,
  };
}
