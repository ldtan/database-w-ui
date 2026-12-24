import { useEffect, useState } from "react";

import { encodeBarcode, type BarcodeFormat } from "../../lib/barcode";

/**
 * A barcode, drawn from its code.
 *
 * The drawing is async because the encoder is loaded on first use (see
 * `lib/barcode.ts`), so the previous drawing stays up while the next one is made:
 * typing a code would otherwise blink the preview on every keystroke. A value
 * that cannot be drawn says why, in place of the image — the same words the form
 * field's status line uses, since both come from `normalizeBarcode`.
 *
 * Drawn on white in every theme (`.barcode-image`): a scanner reading off a screen
 * needs the light bars light, and in dark mode the surface behind them is not.
 */
export function BarcodeImage({
  value,
  format,
  className = "",
}: {
  value: string;
  format: BarcodeFormat;
  className?: string;
}) {
  const [drawn, setDrawn] = useState<{ url: string } | { error: string } | null>(
    null,
  );

  useEffect(() => {
    let live = true;
    encodeBarcode(value, format).then(
      ({ dataUrl }) => live && setDrawn({ url: dataUrl }),
      (err: unknown) =>
        live &&
        setDrawn({
          error: err instanceof Error ? err.message : "This code cannot be drawn.",
        }),
    );
    return () => {
      live = false;
    };
  }, [value, format]);

  if (drawn && "error" in drawn) {
    return <span className="field-hint">{drawn.error}</span>;
  }
  if (!drawn) {
    // Holds the image's height while the encoder loads, so the dialog does not
    // jump when the drawing lands.
    return <span className={`barcode-image barcode-pending ${className}`} aria-hidden />;
  }
  return (
    <img
      className={`barcode-image ${className}`}
      src={drawn.url}
      alt={`Barcode for ${value}`}
    />
  );
}
