/**
 * The inputs a record's fields are edited with, and the block that lays them out.
 *
 * These live apart from `RecordFormDialog` for the same reason `recordValues.ts`
 * does: more than one surface now edits a record's fields — the Add/Edit dialog,
 * and the values a QR scanning session fixes for every scan — and the two agreeing
 * about what a `datetime` column's editor is, or about what a changed parent lookup
 * does to the lookups nested under it, has to come from shared code rather than
 * from two copies kept in step by hand.
 *
 * Nothing here decides *which* fields to show. That is `resolveFields`' job, from
 * the table's form; a caller passes the result in.
 */
import { useState } from "react";

import { Checkbox } from "primereact/checkbox";
import { ColorPicker } from "primereact/colorpicker";
import { Dropdown } from "primereact/dropdown";
import { Editor } from "primereact/editor";
import { InputNumber } from "primereact/inputnumber";
import { InputText } from "primereact/inputtext";
import { InputTextarea } from "primereact/inputtextarea";
import { Rating } from "primereact/rating";

import { colorSwatches, isColor, normalizeColor } from "../../lib/color";
import {
  durationFormat,
  durationPlaceholder,
  formatDuration,
  parseDuration,
} from "../../lib/duration";
import { ratingScale, ratingValue } from "../../lib/rating";
import type { Column } from "../../lib/types";
import { LocationField } from "../locations/LocationField";
import { LookupField } from "../lookups/LookupControls";
import { PrincipalField } from "../principals/PrincipalControls";
import { ReferencePicker } from "../references/ReferencePicker";
import { BarcodeField } from "./BarcodeField";
import { PhoneInput } from "./PhoneInput";
import { TemporalInput } from "./TemporalInput";
import { clearedNested, textMode, type ResolvedField } from "./recordValues";

/**
 * The rich text toolbar, spelled out rather than left to Quill's default.
 *
 * Quill's default offers colours, fonts, sizes, images and embeds. Every one of
 * those is either a tag the sanitiser drops on the way in — so the button would
 * appear to work and then silently lose the formatting — or, for images, a way
 * to paste a megabyte of base64 into a JSONB cell. This is exactly the set that
 * survives ALLOWED_TAGS in columns/richtext.py, and the two must be kept in step.
 */
const RICH_TOOLBAR = (
  <>
    {/* Grouped so that on a narrow dialog the toolbar wraps between groups
        rather than leaving one button stranded on a line of its own. */}
    <span className="ql-formats">
      <select className="ql-header" defaultValue="">
        <option value="1" />
        <option value="2" />
        <option value="3" />
        <option value="" />
      </select>
    </span>
    <span className="ql-formats">
      <button aria-label="Bold" className="ql-bold" />
      <button aria-label="Italic" className="ql-italic" />
      <button aria-label="Underline" className="ql-underline" />
      <button aria-label="Strikethrough" className="ql-strike" />
    </span>
    <span className="ql-formats">
      <button aria-label="Bulleted table" className="ql-list" value="bullet" />
      <button aria-label="Numbered table" className="ql-list" value="ordered" />
      <button aria-label="Quote" className="ql-blockquote" />
      {/* ql-code (inline `<code>`), not ql-code-block: a Quill code block is a
          pair of nested divs carrying their meaning in class names, and the
          sanitiser drops both — that button would lose its formatting on save. */}
      <button aria-label="Code" className="ql-code" />
    </span>
    <span className="ql-formats">
      <button aria-label="Link" className="ql-link" />
      <button aria-label="Remove formatting" className="ql-clean" />
    </span>
  </>
);

/**
 * The dropdown entry standing for "none of these". Not a value anything stores:
 * picking it empties the cell, and what fills it again is whatever gets typed in
 * the box it reveals. A control character so it can never collide with a real
 * option — those are trimmed, non-empty labels.
 */
const OTHER = "\u0000other";

interface ChoiceFieldProps {
  id: string;
  column: Column;
  value: unknown;
  disabled: boolean;
  onChange: (v: unknown) => void;
}

/**
 * A choice cell — one option, or several when the column says so.
 *
 * A dispatcher with no state of its own, so that each shape owns its own hooks:
 * `multiple` is a column setting that can be toggled, and a single component
 * branching on it would be calling `useState` conditionally.
 */
function ChoiceField(props: ChoiceFieldProps) {
  return props.column.config.multiple ? (
    <MultiChoiceField {...props} />
  ) : (
    <SingleChoiceField {...props} />
  );
}

/**
 * Several options at once, as removable tokens.
 *
 * `ReferencePicker` rather than a `MultiSelect`, and it is a closer fit than its
 * name suggests: a choice value *is* its own label, so `labelFor` is identity and
 * the "search" is a local filter over `options`. Three things come with it — the
 * same control every other multi-valued column uses (a multi choice cell and a
 * multi lookup cell now look alike), the AutoComplete typing workaround documented
 * in that file, and `.cell-editor .p-autocomplete-multiple-container` in themes.css,
 * which already sizes it inside a grid cell.
 *
 * Its `create` footer carries the "Other" answer. That is the same affordance a
 * lookup uses to mint a target row, and it means one control covers both cases
 * rather than a picker with a text box bolted underneath.
 */
function MultiChoiceField({
  id,
  column,
  value,
  disabled,
  onChange,
}: ChoiceFieldProps) {
  const options = column.config.options ?? [];
  const allowOther = !!column.config.allow_other;
  // Tolerant of a bare value, though the API should never send one: reads run
  // through `coerce_shape`, which puts every cell in its column's declared shape.
  const selected = Array.isArray(value)
    ? (value as string[])
    : value
      ? [String(value)]
      : [];

  return (
    <ReferencePicker
      uuids={selected}
      multiple
      labelFor={(v) => v}
      search={async (term) => {
        const q = term.trim().toLowerCase();
        return (
          options
            // What is already held is not addable, and offering it again is how
            // a cell ends up holding ["STEM", "STEM"] — which the backend accepts,
            // since it only checks membership.
            .filter((o) => !selected.includes(o))
            .filter((o) => o.toLowerCase().includes(q))
            .map((o) => ({ label: o, value: o }))
        );
      }}
      onChange={onChange}
      placeholder="Select…"
      disabled={disabled}
      inputId={id}
      create={
        allowOther
          ? {
              label: (term) => `Use “${term}”…`,
              onCreate: (term) =>
                onChange(
                  selected.includes(term) ? selected : [...selected, term],
                ),
            }
          : undefined
      }
    />
  );
}

/**
 * One option, plus — when the column allows it — an answer of the record's own.
 *
 * An "other" answer is stored as the typed string itself, exactly as an option is
 * (D3 in the data-model doc), so nothing on disk marks one. That is what makes it
 * sort, filter, export and search like any other value, and it is why this control
 * recognises one by *not finding it among the options* rather than by a flag.
 */
function SingleChoiceField({
  id,
  column,
  value,
  disabled,
  onChange,
}: ChoiceFieldProps) {
  const options = column.config.options ?? [];
  const allowOther = !!column.config.allow_other;
  const offTable =
    allowOther &&
    typeof value === "string" &&
    value !== "" &&
    !options.includes(value);
  // Sticky rather than derived outright, because the box has to survive its own
  // contents: an answer typed a letter at a time passes through strings that
  // *are* options ("Done" on the way to "Done, late"), and a purely derived mode
  // would snatch the box away mid-word and put the half-typed answer in the
  // dropdown instead.
  const [othering, setOthering] = useState(offTable);
  const other = othering || offTable;

  return (
    <div className="flex flex-col gap-2">
      <Dropdown
        inputId={id}
        value={other ? OTHER : ((value as string) ?? null)}
        options={[
          ...options.map((o) => ({ label: o, value: o })),
          ...(allowOther ? [{ label: "Other…", value: OTHER }] : []),
        ]}
        onChange={(e) => {
          setOthering(e.value === OTHER);
          onChange(e.value === OTHER ? null : e.value);
        }}
        showClear
        placeholder="Select…"
        disabled={disabled}
      />
      {other && (
        <InputText
          aria-label={`${column.display_name}: your own answer`}
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
          placeholder="Type your answer"
          disabled={disabled}
        />
      )}
    </div>
  );
}

/**
 * A colour cell: a picker, the hex, and the column's palette if it has one.
 *
 * The text box is not a convenience — it is the only way to paste a brand colour
 * somebody was given as a string, and the only way to *see* what is stored. It
 * takes what is typed verbatim and lets the server normalise, for the same reason
 * the email field does: rewriting `#ab` to `#aabbcc` mid-word would fight whoever
 * is typing `#abcdef`.
 *
 * `swatches` are offered and never enforced (`colorSwatches`), so the picker and
 * the box stay live whatever the palette says.
 */
function ColorField({
  id,
  column,
  value,
  disabled,
  onChange,
}: ChoiceFieldProps) {
  const swatches = colorSwatches(column);
  const text = typeof value === "string" ? value : "";
  // PrimeReact's ColorPicker wants a bare hex with no `#`, and gives one back.
  const picked = isColor(text) ? normalizeColor(text).slice(1) : "";

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <ColorPicker
          inputId={id}
          format="hex"
          value={picked}
          onChange={(e) => onChange(e.value ? `#${String(e.value)}` : null)}
          disabled={disabled}
        />
        <InputText
          aria-label={`${column.display_name}: hex value`}
          className="font-mono"
          value={text}
          onChange={(e) => onChange(e.target.value || null)}
          placeholder="#1d4ed8"
          disabled={disabled}
        />
      </div>
      {swatches.length > 0 && (
        <div className="flex flex-wrap items-center gap-1">
          {swatches.map((swatch) => (
            <button
              key={swatch}
              type="button"
              className="h-6 w-6 rounded border"
              style={{ background: swatch, borderColor: "var(--surface-border)" }}
              title={swatch}
              aria-label={swatch}
              onClick={() => onChange(swatch)}
              disabled={disabled}
            />
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * A duration cell, typed the way the column is written.
 *
 * Two editors behind one case, split on the format for the reason `parseDuration`
 * documents: three of the four formats are colon forms that parser reads
 * unambiguously, and `decimal_hours` is a bare number it would read as *seconds*.
 * So decimal-hours columns get a number box in hours that multiplies out here,
 * and the value never passes through a parser that would mean something else by it.
 *
 * The text box holds its own draft while it is focused. A duration is typed a
 * character at a time and passes through strings that are not durations yet
 * ("1:" on the way to "1:30"), so committing on every keystroke would blank the
 * cell mid-word — the same problem `SingleChoiceField`'s sticky "other" mode has.
 */
function DurationField({
  id,
  column,
  value,
  disabled,
  onChange,
}: ChoiceFieldProps) {
  const format = durationFormat(column);
  const stored = typeof value === "number" ? value : null;
  const [draft, setDraft] = useState<string | null>(null);

  if (format === "decimal_hours") {
    return (
      <InputNumber
        inputId={id}
        value={stored === null ? null : stored / 3600}
        onValueChange={(e) => onChange(e.value == null ? null : e.value * 3600)}
        minFractionDigits={0}
        maxFractionDigits={2}
        min={0}
        suffix=" h"
        disabled={disabled}
      />
    );
  }

  const shown = draft ?? formatDuration(format, value);
  return (
    <InputText
      id={id}
      value={shown}
      onChange={(e) => {
        setDraft(e.target.value);
        // Committed as it goes so a dialog saved without blurring still saves the
        // value; an unreadable draft commits null rather than a stale number, so
        // what is stored is never something the box has stopped showing.
        onChange(parseDuration(format, e.target.value));
      }}
      onBlur={() => setDraft(null)} // fall back to the canonical rendering
      placeholder={durationPlaceholder(format)}
      disabled={disabled}
    />
  );
}

export function RecordField({
  tableUuid,
  column,
  value,
  disabled,
  onChange,
  columns,
  values,
  allowCreate = true,
  compact = false,
  creating = false,
}: {
  tableUuid: string;
  column: Column;
  value: unknown;
  disabled: boolean;
  onChange: (v: unknown) => void;
  /** The full column set and current draft, for editors whose behavior depends
   *  on a *sibling* cell — today, a nested lookup filtering by its parent. */
  columns?: Column[];
  values?: Record<string, unknown>;
  /** Whether an editor may open a dialog of its own — a lookup adding a row to
   *  its target table. False where this renders inside the grid's cell editor,
   *  which cannot host one (see `inlineEdit`). */
  allowCreate?: boolean;
  /** This editor sits in a grid cell rather than in a dialog, so it may not grow
   *  the row it is in. Editors that would otherwise show a line of their own
   *  beneath the control drop it here — `phone`, and the three temporal types,
   *  whose validity lines move to the input's tooltip. */
  compact?: boolean;
  /** The record is being created rather than edited. Only a field whose behaviour
   *  differs between the two reads it — a barcode column that generates codes. */
  creating?: boolean;
}) {
  const id = `field-${column.uuid}`;
  switch (column.type) {
    // A text column's editor comes from its config, not its type — "single" and
    // "multiline" used to be the `text` and `long_text` types. Anything
    // unrecognised, including unset, is a single line.
    case "text": {
      const mode = textMode(column);
      if (mode === "rich") {
        return (
          <Editor
            id={id}
            value={(value as string) ?? ""}
            // `htmlValue` is the markup; `textValue` is the same content
            // flattened. The column stores HTML, so it is the former that is
            // kept — see columns/richtext.py, which cleans it on arrival.
            onTextChange={(e) => onChange(e.htmlValue ?? "")}
            headerTemplate={RICH_TOOLBAR}
            style={{ height: 200 }}
            readOnly={disabled}
          />
        );
      }
      if (mode === "multiline") {
        return (
          <InputTextarea
            id={id}
            value={(value as string) ?? ""}
            onChange={(e) => onChange(e.target.value)}
            rows={3}
            disabled={disabled}
          />
        );
      }
      break;
    }
    case "number":
      return (
        <InputNumber
          inputId={id}
          value={(value as number) ?? null}
          onValueChange={(e) => onChange(e.value ?? null)}
          useGrouping={false}
          disabled={disabled}
        />
      );
    case "checkbox":
      return (
        <Checkbox
          inputId={id}
          checked={!!value}
          onChange={(e) => onChange(!!e.checked)}
          disabled={disabled}
        />
      );
    case "choice":
      return (
        <ChoiceField
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      );
    // One editor for the three of them: what differs between a date and a date-time
    // is what `TemporalInput` reads off the column, not which component is asked for.
    case "date":
    case "time":
    case "datetime":
      return (
        <TemporalInput
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
          compact={compact}
        />
      );
    case "link":
      return (
        <InputText
          id={id}
          type="url"
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value)}
          placeholder="https://example.com"
          disabled={disabled}
        />
      );
    case "email":
      return (
        <InputText
          id={id}
          type="email"
          value={(value as string) ?? ""}
          // Sent as typed. The server lowercases and trims it (`normalize_email`),
          // and normalising as somebody types would fight their cursor and their
          // capital letters for no gain.
          onChange={(e) => onChange(e.target.value)}
          placeholder="name@example.com"
          disabled={disabled}
        />
      );
    case "location":
      return (
        <LocationField
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "phone":
      return (
        <PhoneInput
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
          compact={compact}
        />
      );
    case "barcode":
      return (
        <BarcodeField
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
          compact={compact}
          creating={creating}
        />
      );
    case "color":
      return (
        <ColorField
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "rating":
      if (column.config.rating_icon === "number") {
        return (
          <InputNumber
            inputId={id}
            value={ratingValue(column, value)}
            onValueChange={(e) => onChange(e.value ?? null)}
            min={1}
            max={ratingScale(column)}
            useGrouping={false}
            disabled={disabled}
          />
        );
      }
      return (
        <Rating
          // A `Rating` renders a row of radio-ish stars and takes no `inputId`, so
          // the field's `<label htmlFor={`field-${uuid}`}>` had nothing to point at
          // and the widget announced as unlabelled. Naming the group is the honest
          // fix: the label belongs to all the stars together, not to any one of
          // them, and `aria-labelledby` reuses the visible text rather than
          // duplicating it into an aria-label that can drift.
          role="group"
          aria-labelledby={`${id}-label`}
          // `cancel` is how a cell gets emptied again, and it matters more here
          // than on an ordinary rating widget: there is no zero to fall back to,
          // so without it a mis-click is permanent.
          value={ratingValue(column, value) ?? undefined}
          onChange={(e) => onChange(e.value ?? null)}
          stars={ratingScale(column)}
          onIcon={column.config.rating_icon === "heart" ? "pi pi-heart-fill" : undefined}
          offIcon={column.config.rating_icon === "heart" ? "pi pi-heart" : undefined}
          disabled={disabled}
        />
      );
    case "duration":
      return (
        <DurationField
          id={id}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "lookup": {
      // Nested lookup: the parent's *draft* value (not the stored one) drives
      // what this picker may offer. A pairing whose parent column is gone
      // degrades to a plain picker, matching the backend's tolerance.
      const parentUuid = column.config.parent_column_uuid;
      const parent = parentUuid
        ? columns?.find((c) => c.uuid === parentUuid && c.type === "lookup")
        : undefined;
      let parentValues: string[] | undefined;
      if (parent && values) {
        const raw = values[parent.uuid];
        parentValues = Array.isArray(raw)
          ? raw.map(String)
          : raw
            ? [String(raw)]
            : [];
      }
      return (
        <LookupField
          tableUuid={tableUuid}
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
          parentValues={parentValues}
          parentLabel={parent?.display_name}
          allowCreate={allowCreate}
        />
      );
    }
    case "user":
    case "group":
      return (
        <PrincipalField
          column={column}
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "calculated":
      // Read-only, explicitly. This is unreachable from the record dialog today —
      // `resolveFields` drops calculated columns from an input form, and
      // `cellEditKinds` locks them in the grid — but `resolveFields` also takes
      // `includeCalculated`, which `RecordViewDialog` passes. Any future caller
      // pairing that flag with this component would otherwise get the editable
      // text box below, for a column the server refuses to be written.
      return (
        <InputText
          id={id}
          value={value === null || value === undefined ? "" : String(value)}
          readOnly
          disabled
        />
      );
  }
  // Everything that is a plain one-line box: a single-line text column, and any
  // type with no editor of its own.
  return (
    <InputText
      id={id}
      value={(value as string) ?? ""}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
    />
  );
}

/**
 * Every field of a form, labelled, in order.
 *
 * The one piece of behavior here beyond layout: changing a value clears every
 * lookup nested under that column, transitively — those selections were chosen
 * against the old parent and no longer mean anything. Any surface that edits
 * fields owes a record that, which is precisely why it is not left to callers.
 */
export function RecordFields({
  tableUuid,
  fields,
  columns,
  values,
  onChange,
  creating = false,
}: {
  tableUuid: string;
  fields: ResolvedField[];
  columns: Column[];
  values: Record<string, unknown>;
  onChange: (values: Record<string, unknown>) => void;
  /** Every field here is for a record about to be created. */
  creating?: boolean;
}) {
  return (
    <>
      {fields.map(({ column, enabled, label }) => (
        <div key={column.uuid} className="flex flex-col gap-2">
          {/* The `id` is what a `role="group"` control points `aria-labelledby`
              at — see the rating branch, which has no single input to name. */}
          <label id={`field-${column.uuid}-label`} htmlFor={`field-${column.uuid}`}>
            {label}
            {column.config.required ? " *" : ""}
          </label>
          <RecordField
            tableUuid={tableUuid}
            column={column}
            value={values[column.uuid]}
            disabled={!enabled}
            onChange={(v) =>
              onChange({
                ...values,
                [column.uuid]: v,
                ...clearedNested(columns, column.uuid),
              })
            }
            columns={columns}
            values={values}
            creating={creating}
          />
        </div>
      ))}
    </>
  );
}
