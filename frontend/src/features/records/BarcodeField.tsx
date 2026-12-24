import { useEffect, useState } from "react";

import { InputText } from "primereact/inputtext";

import {
  barcodeFormat,
  barcodeLabel,
  barcodeStatus,
  normalizeBarcode,
} from "../../lib/barcode";
import type { Column } from "../../lib/types";
import { BarcodeImage } from "./BarcodeImage";

/** How long typing has to pause before the preview is redrawn. Drawing is cheap;
 *  this is about not flickering bars at somebody mid-code. */
const PREVIEW_DELAY_MS = 200;

/**
 * A barcode cell: a plain text box, with the barcode drawn underneath as it is typed.
 *
 * **Sent as typed**, like the email and colour fields. The server stores the code
 * in its canonical form (`normalize_barcode`), and rewriting the box mid-word —
 * appending a check digit the moment the twelfth digit lands — would fight whoever
 * is still typing. What the column *will* store is said instead: the preview draws
 * the normalised code, and the status line says "check digit 1 will be added".
 *
 * In a grid cell (`compact`) there is no room for a drawing, so the box stands
 * alone and the status moves to its tooltip, as `PhoneInput`'s does.
 */
export function BarcodeField({
  id,
  column,
  value,
  disabled,
  onChange,
  compact = false,
  creating = false,
}: {
  id: string;
  column: Column;
  value: unknown;
  disabled: boolean;
  onChange: (v: unknown) => void;
  compact?: boolean;
  /** The record is being created, so a generating column fills a blank on save.
   *  Only said when it is true: an *edit* never generates (see `autogen.py`). */
  creating?: boolean;
}) {
  const format = barcodeFormat(column);
  const text = typeof value === "string" ? value : value == null ? "" : String(value);
  const generating = creating && !!column.config.auto_generate;
  const status =
    generating && !text.trim()
      ? ({
          voice: "hint",
          message: "Leave blank and the next code is generated when the record is saved.",
        } as const)
      : barcodeStatus(format, text);

  const [preview, setPreview] = useState(text);
  useEffect(() => {
    if (compact) return;
    const timer = window.setTimeout(() => setPreview(text), PREVIEW_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [text, compact]);
  const drawable = normalizeBarcode(format, preview);

  return (
    <div className="flex flex-col gap-2">
      <InputText
        id={id}
        className="font-mono"
        value={text}
        onChange={(e) => onChange(e.target.value)}
        placeholder={
          generating
            ? "Generated when saved"
            : format === "code128"
              ? "e.g. STU-0042"
              : `${barcodeLabel(format)} digits`
        }
        // A code is often entered by a handheld scanner, which types it and then
        // presses Enter. Spell-check and autocorrect have nothing to offer a code
        // and plenty to break.
        spellCheck={false}
        autoComplete="off"
        autoCapitalize="off"
        disabled={disabled}
        invalid={status?.voice === "error"}
        title={compact && status ? status.message : undefined}
        aria-describedby={!compact && status ? `${id}-status` : undefined}
      />
      {!compact && status && (
        <p
          id={`${id}-status`}
          className={status.voice === "error" ? "field-error" : "field-hint"}
          aria-live="polite"
        >
          {status.voice !== "hint" && (
            <i
              className={`pi ${status.voice === "ok" ? "pi-check-circle" : "pi-exclamation-circle"} text-xs`}
              style={status.voice === "ok" ? { color: "var(--brand)" } : undefined}
              aria-hidden
            />
          )}{" "}
          {status.message}
        </p>
      )}
      {!compact && drawable.ok && (
        <BarcodeImage value={drawable.code} format={format} />
      )}
    </div>
  );
}
