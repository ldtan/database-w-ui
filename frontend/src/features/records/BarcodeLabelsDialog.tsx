/** Barcode labels for records: one to look at or download, or a sheet to print.
 *
 *  The barcode counterpart of `QrCodeDialog`, and deliberately simpler in one place:
 *  **there is no server round trip.** A QR code's payload has to be built by the
 *  server, because resolving a reference cell to what the importer reads needs the
 *  database and the caller's permissions. A barcode is just the cell's own value —
 *  already canonical, already on screen — so the client draws it from the records it
 *  holds.
 *
 *  It differs from the QR sheet on purpose in another: **a record that cannot be
 *  drawn is skipped and listed, not fatal.** Every QR code on a sheet carries the same
 *  fields, so one that does not fit means the field choice is wrong for the table, and
 *  failing the batch is right. Barcodes have no field choice — a record either has a
 *  code or it does not yet — so one blank badge number is no reason to withhold the
 *  other thirty-nine labels, and the list says exactly which ones are missing.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "primereact/button";
import { Dropdown } from "primereact/dropdown";
import { Message } from "primereact/message";
import { ProgressSpinner } from "primereact/progressspinner";

import { AppDialog } from "../../components/AppDialog";
import {
  barcodeFormat,
  barcodeLabel,
  barcodePng,
  encodeBarcode,
  type EncodedBarcode,
} from "../../lib/barcode";
import { downloadBlob, downloadFile } from "../../lib/download";
import { printNode } from "../../lib/print";
import type { Column, TableRead, TableRecord } from "../../lib/types";

/** Printed label widths, in millimetres of the barcode itself — paper, not pixels, as
 *  with the QR sizes. The narrow end is about the smallest a phone camera reads a
 *  short Code 128 at; the wide end suits a long code or a shelf label. */
const WIDTHS = [
  { label: "Narrow — 40 mm", value: 40 },
  { label: "Medium — 50 mm", value: 50 },
  { label: "Wide — 70 mm", value: 70 },
];

/** Cell types whose value is a uuid or an object rather than words, and so make no
 *  caption: a label reading "01a2a9cb-ed17…" helps nobody find the right badge. */
const UNCAPTIONABLE = new Set(["lookup", "user", "group", "location", "checkbox"]);

interface Label {
  record: TableRecord;
  code: string;
  drawn: EncodedBarcode;
}
interface Skipped {
  record: TableRecord;
  reason: string;
}

export function BarcodeLabelsDialog({
  lst,
  columns,
  items,
  visible,
  onHide,
}: {
  lst: TableRead | undefined;
  /** Every column of the table, not only the view's visible ones: which barcode a
   *  label carries is a property of the table, not of whichever view is open. */
  columns: Column[];
  /** One record, or the selection. The sheet layout kicks in past one. */
  items: TableRecord[];
  visible: boolean;
  onHide: () => void;
}) {
  const barcodeColumns = useMemo(
    () => columns.filter((c) => c.type === "barcode"),
    [columns],
  );
  const [columnUuid, setColumnUuid] = useState<string | null>(null);
  const column =
    barcodeColumns.find((c) => c.uuid === columnUuid) ?? barcodeColumns[0] ?? null;
  const [width, setWidth] = useState(50);
  const printRef = useRef<HTMLDivElement>(null);
  const many = items.length > 1;

  // The caption is the record's name — its primary column — so somebody handing out
  // labels can tell them apart. The code itself is already printed under the bars.
  const captionColumn = useMemo(() => {
    const primary = columns.find((c) => c.uuid === lst?.primary_column?.uuid);
    if (!primary || primary.uuid === column?.uuid) return null;
    return UNCAPTIONABLE.has(primary.type) ? null : primary;
  }, [columns, lst, column]);

  function caption(record: TableRecord): string | null {
    if (!captionColumn) return null;
    const value = record.data?.[captionColumn.uuid];
    if (value === null || value === undefined || value === "") return null;
    return Array.isArray(value) ? value.join(", ") : String(value);
  }

  const [labels, setLabels] = useState<Label[]>([]);
  const [skipped, setSkipped] = useState<Skipped[]>([]);
  const [drawing, setDrawing] = useState(true);

  useEffect(() => {
    if (!visible || !column) return;
    let cancelled = false;
    setDrawing(true);
    (async () => {
      const format = barcodeFormat(column);
      const nextLabels: Label[] = [];
      const nextSkipped: Skipped[] = [];
      for (const record of items) {
        const value = record.data?.[column.uuid];
        if (value === null || value === undefined || value === "") {
          nextSkipped.push({ record, reason: "no code yet" });
          continue;
        }
        const code = String(value);
        try {
          nextLabels.push({ record, code, drawn: await encodeBarcode(code, format) });
        } catch (err) {
          nextSkipped.push({
            record,
            reason: err instanceof Error ? err.message : "cannot be drawn",
          });
        }
      }
      if (cancelled) return;
      setLabels(nextLabels);
      setSkipped(nextSkipped);
      setDrawing(false);
    })();
    return () => {
      cancelled = true;
    };
  }, [visible, column, items]);

  /** A label's name as a filename: arbitrary text is not a safe one. */
  function fileName(label: Label, extension: string): string {
    const base = (caption(label.record) ?? label.code)
      .replace(/[/\\?%*:|"<>]/g, "-")
      .trim()
      .slice(0, 80);
    return `${base || "barcode"}.${extension}`;
  }

  const first = labels[0];

  return (
    <AppDialog
      header={many ? `Barcode labels — ${items.length} records` : "Barcode label"}
      visible={visible}
      onHide={onHide}
      style={{ width: many ? 760 : 520 }}
      footer={
        <>
          <Button label="Close" text onClick={onHide} />
          {!many && first && (
            <>
              <Button
                label="PNG"
                icon="pi pi-download"
                text
                onClick={async () =>
                  downloadBlob(fileName(first, "png"), await barcodePng(first.drawn.svg))
                }
              />
              <Button
                label="SVG"
                icon="pi pi-download"
                text
                onClick={() =>
                  downloadFile(fileName(first, "svg"), first.drawn.svg, "image/svg+xml")
                }
              />
            </>
          )}
          <Button
            label="Print"
            icon="pi pi-print"
            disabled={labels.length === 0}
            onClick={() => printRef.current && printNode(printRef.current)}
          />
        </>
      }
    >
      {!column && (
        <Message severity="info" text="This table has no barcode column." />
      )}

      {column && drawing && (
        <div className="flex justify-center p-4">
          <ProgressSpinner style={{ width: 36, height: 36 }} />
        </div>
      )}

      {/* The printable subtree; everything else is hidden while printing (see
          `lib/print.ts`). The width rides along as a custom property, because the
          screen and the paper want different sizes from the same number. */}
      {!drawing && labels.length > 0 && (
        <div
          ref={printRef}
          className={many ? "barcode-sheet" : "barcode-single"}
          data-qr-print
          style={{ "--barcode-width": `${width}mm` } as React.CSSProperties}
        >
          {labels.map((label) => {
            const name = caption(label.record);
            return (
              <figure key={label.record.uuid} className="barcode-cell">
                <img
                  src={label.drawn.dataUrl}
                  alt={`Barcode ${label.code}${name ? ` for ${name}` : ""}`}
                />
                {name && <figcaption className="qr-caption">{name}</figcaption>}
              </figure>
            );
          })}
        </div>
      )}

      {!drawing && skipped.length > 0 && (
        <Message
          severity="warn"
          content={
            <div className="flex flex-col gap-1">
              <span className="font-semibold">
                {skipped.length === items.length
                  ? "None of these records can be printed:"
                  : `${skipped.length} record${skipped.length === 1 ? " is" : "s are"} left off:`}
              </span>
              <ul className="m-0 pl-4">
                {skipped.slice(0, 5).map(({ record, reason }) => (
                  <li key={record.uuid}>
                    {caption(record) ?? record.uuid.slice(0, 8)} — {reason}
                  </li>
                ))}
                {skipped.length > 5 && <li>and {skipped.length - 5} more</li>}
              </ul>
            </div>
          }
        />
      )}

      {/* Nothing below here prints: the stylesheet keeps only [data-qr-print]. */}
      <div className="qr-controls">
        {barcodeColumns.length > 1 && (
          <Dropdown
            value={column?.uuid ?? null}
            options={barcodeColumns.map((c) => ({
              label: c.display_name,
              value: c.uuid,
            }))}
            onChange={(e) => setColumnUuid(e.value)}
            aria-label="Barcode column"
          />
        )}
        <Dropdown
          value={width}
          options={WIDTHS}
          onChange={(e) => setWidth(e.value)}
          aria-label="Printed width"
        />
        {column && (
          <span className="text-sm text-muted">{barcodeLabel(barcodeFormat(column))}</span>
        )}
      </div>
    </AppDialog>
  );
}
