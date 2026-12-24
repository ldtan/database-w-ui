import { describe, expect, it } from "vitest";
import {
  barcodeStatus,
  generatedCode,
  gtinCheckDigit,
  normalizeBarcode,
  normalizeBarcodeQuery,
} from "./barcode";

// The same reference codes as backend/tests/test_barcode_column.py, so a drift
// between the two normalisers shows up on whichever side moved.
const EAN = "4006381333931";
const UPC = "036000291452";

describe("gtinCheckDigit", () => {
  it("matches the published check digits", () => {
    expect(gtinCheckDigit("400638133393")).toBe("1");
    expect(gtinCheckDigit("03600029145")).toBe("2");
  });
});

describe("normalizeBarcode — Code 128", () => {
  it("trims and otherwise keeps the code as typed", () => {
    expect(normalizeBarcode("code128", "  STU-0042 ")).toEqual({
      ok: true,
      code: "STU-0042",
    });
    expect(normalizeBarcode("code128", "ab-1")).toMatchObject({ code: "ab-1" });
  });

  it("refuses what the symbology cannot draw", () => {
    expect(normalizeBarcode("code128", "Café").ok).toBe(false);
    expect(normalizeBarcode("code128", "x".repeat(81)).ok).toBe(false);
    expect(normalizeBarcode("code128", "   ").ok).toBe(false);
  });
});

describe("normalizeBarcode — EAN-13 / UPC-A", () => {
  it.each([EAN, "4006-3813-3393-1", "4 006381 333931"])(
    "reads %s as the canonical EAN-13",
    (raw) => {
      expect(normalizeBarcode("ean13", raw)).toEqual({ ok: true, code: EAN });
    },
  );

  it("adds a missing check digit, and says so", () => {
    expect(normalizeBarcode("ean13", "400638133393")).toEqual({
      ok: true,
      code: EAN,
      note: "Check digit 1 will be added.",
    });
  });

  it("reads a UPC-A reported as a 13-digit EAN", () => {
    expect(normalizeBarcode("upca", "0" + UPC)).toEqual({ ok: true, code: UPC });
    expect(normalizeBarcode("upca", "03600029145")).toMatchObject({ code: UPC });
  });

  it("refuses a wrong check digit rather than correcting it", () => {
    const reading = normalizeBarcode("ean13", "4006381333932");
    expect(reading.ok).toBe(false);
    if (!reading.ok) expect(reading.error).toContain("expected 1");
  });

  it.each([
    ["ean13", "40063813339"],
    ["ean13", "40063813339A1"],
    ["ean13", "４００６３８１３３３９３１"],
    ["upca", "1036000291452"],
  ] as const)("refuses %s %s", (format, raw) => {
    expect(normalizeBarcode(format, raw).ok).toBe(false);
  });
});

describe("barcodeStatus", () => {
  it("says nothing about an empty box or a finished code", () => {
    expect(barcodeStatus("ean13", "")).toBeNull();
    expect(barcodeStatus("ean13", EAN)).toBeNull();
    expect(barcodeStatus("code128", "STU-0042")).toBeNull();
  });

  it("treats a code still being typed as a hint, not an error", () => {
    expect(barcodeStatus("ean13", "40063")).toMatchObject({ voice: "hint" });
  });

  it("acknowledges the check digit it is about to add", () => {
    expect(barcodeStatus("ean13", "400638133393")).toEqual({
      voice: "ok",
      message: "Check digit 1 will be added.",
    });
  });

  it("calls out what typing more cannot fix", () => {
    expect(barcodeStatus("ean13", "4006A")).toMatchObject({ voice: "error" });
    expect(barcodeStatus("ean13", "4006381333932")).toMatchObject({ voice: "error" });
    expect(barcodeStatus("code128", "Café")).toMatchObject({ voice: "error" });
  });

  it("warns that a long Code 128 prints wide", () => {
    expect(barcodeStatus("code128", "X".repeat(30))).toMatchObject({ voice: "hint" });
  });
});

describe("generatedCode", () => {
  // The same cases as the backend's `generated_code` smoke tests.
  it("pads Code 128 to the width asked for", () => {
    expect(generatedCode("code128", "STU-", 6, 1)).toBe("STU-000001");
  });

  it("fills an EAN-13 to its length and adds the check digit", () => {
    const code = generatedCode("ean13", "20", 0, 42);
    expect(code).toBe("2000000000428");
    expect(normalizeBarcode("ean13", code)).toEqual({ ok: true, code });
  });
});

describe("normalizeBarcodeQuery", () => {
  it("normalises a complete code in full for an exact match", () => {
    expect(normalizeBarcodeQuery("ean13", "4006-3813-3393", true)).toBe(EAN);
  });

  it("only strips separators from a fragment", () => {
    expect(normalizeBarcodeQuery("ean13", "4006-38", true)).toBe("400638");
    // A partial match never gains a check digit.
    expect(normalizeBarcodeQuery("ean13", "4006-3813-3393", false)).toBe(
      "400638133393",
    );
  });

  it("only trims a Code 128 query", () => {
    expect(normalizeBarcodeQuery("code128", "  STU-0042 ", true)).toBe("STU-0042");
  });
});
