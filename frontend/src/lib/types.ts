/**
 * The API's types, re-exported from the generated schema.
 *
 * `api-schema.ts` is produced by `npm run gen:api` from the backend's own OpenAPI
 * document, so these names are the Pydantic schemas themselves rather than a
 * hand-written mirror of them that quietly falls behind. Add a field to a Read
 * schema in Python, regenerate, and every place the frontend is now wrong stops
 * compiling. (It was accurate when this switch was made — the point is that staying
 * accurate is no longer anybody's job.)
 *
 * The aliases exist because the app's names for things predate the API's and read
 * better in components: `Column`, not `ColumnRead`.
 *
 * **The `config` blobs are refined here, deliberately.** The backend types a
 * column's, a view's and a form's `config` as a plain `dict` — their shape depends
 * on the column type and is validated per type, which OpenAPI cannot express. So
 * the generated types say `Record<string, unknown>`, and the interfaces below say
 * what the UI actually relies on. That is a promise this file is making, not one
 * the backend is: keep them in step with the backend's column/view/form schemas by
 * hand.
 */
import type { components } from "./api-schema";

type Schemas = components["schemas"];

/**
 * Every field of a response, present.
 *
 * OpenAPI marks a field "not required" when its Pydantic model gives it a default
 * (`permissions_inherit`, `settings`, `is_deleted`…), and `openapi-typescript`
 * faithfully turns that into `field?: T`. But FastAPI serializes a response model
 * in full — defaults and nulls included — so those fields are always *there*; only
 * their value may be null. Without this, half the app would be `?? false`-ing
 * fields that cannot actually be absent.
 *
 * Note it is about *responses*. Request bodies genuinely may omit those fields, and
 * are typed from the API schema's own `…Create` / `…Update` models where it matters.
 */
type Response<T> = { [K in keyof T]-?: T[K] };

export type ResourceLink = Response<Schemas["ResourceLink"]>;
export type Workspace = Response<Schemas["WorkspaceRead"]>;
export type TableRead = Response<Schemas["TableRead"]>;
/** The keys of `tables.settings` this build reads.
 *
 *  Hand-written for the same reason `ColumnConfig` is: the backend types `settings` as a
 *  free-form blob (`{[key: string]: unknown}`) because it *is* one — only the keys the app
 *  understands are validated server-side, and stripping the rest on read would destroy
 *  them on the next write. So the generated type cannot narrow this, and this is the
 *  frontend's own claim about it.
 *
 *  Every field optional, because a table that has never been configured has none of them.
 *  Read it through `tableSettings()` rather than casting at each call site. */
export interface TableSettings {
  /** Which fields a record's QR code carries. Columns are **names** — the payload's own
   *  key, and what makes the setting survive a clone. */
  qr?: {
    columns?: string[];
    include_uuid?: boolean;
  };
  [key: string]: unknown;
}

/** A table's settings, typed. The cast lives here once rather than at each reader. */
export function tableSettings(lst: TableRead | undefined): TableSettings {
  return (lst?.settings ?? {}) as TableSettings;
}
export type TableRecord = Response<Schemas["TableRecordRead"]>;
// A record in the bin: a TableRecord plus when it was deleted.
export type DeletedTableRecord = Response<Schemas["DeletedTableRecordRead"]>;
// A record in the archive: a TableRecord plus when it was archived. A separate axis
// from the bin — there is no retention window to count down here, so `archived_at`
// only ever says how long ago, never how long is left.
export type ArchivedTableRecord = Response<Schemas["ArchivedTableRecordRead"]>;
// Bin rows for workspaces and tables: the read shape plus when it was deleted. The
// backend exposes DeletedWorkspaceRead / DeletedTableRead, so `npm run gen:api` will
// fold these into the generated schema; until it is re-run they mirror them here by
// extension, exactly as DeletedTableRecord does through the generated model.
export type DeletedWorkspace = Workspace & { deleted_at: string };
export type DeletedTable = TableRead & { deleted_at: string };
/** One row of a table's config bin — a deleted column, view, form or metric. The
 *  same shape for all four, and deliberately narrower than their live schemas: it
 *  carries what identifies the thing and when it went, not its `config`. */
export type BinnedChild = Response<Schemas["BinnedChildRead"]>;
/** One row of the accounts/groups bin, narrow for the same reason. `detail` is the
 *  email of an account and the description of a group. */
export type BinnedPrincipal = Response<Schemas["BinnedPrincipalRead"]>;
export type Person = Response<Schemas["PersonRead"]>;
export type ApiUser = Response<Schemas["UserRead"]>;
export type ApiUserGroup = Response<Schemas["UserGroupRead"]>;
// Unlike the config blobs below, this one *is* published: the backend types it as a
// Pydantic model rather than a dict, so there is nothing to keep in step by hand.
export type UserSettings = Response<Schemas["UserSettings"]>;
export type UserSettingsUpdate = Schemas["UserSettingsUpdate"];
export type Grant = Response<Schemas["GrantRead"]>;

/** One account the batch importer created. `generated_password` is set only for the
 *  rows whose password the server minted, and it comes back exactly once — nothing
 *  stores it and there is no way to ask again. */
export type CreatedUser = Response<Schemas["CreatedUser"]>;
export type BatchUserError = Response<Schemas["BatchUserError"]>;
/** The result of a batch user import.
 *
 * The two arrays are re-spelled rather than left to `Response<>`, which is shallow:
 * it would make `created` present but leave its *elements* raw, so every consumer
 * would be back to `?? null`-ing fields that a response always carries. */
export type BatchUserSummary = Omit<
  Response<Schemas["BatchUserSummary"]>,
  "created" | "errors"
> & { created: CreatedUser[]; errors: BatchUserError[] };

/** A row a record import skipped. `values` is the row as the uploaded file wrote it,
 *  which is what makes a downloaded errors file worth re-uploading — see
 *  `features/transfer/importErrors.ts`. */
export type ImportRowError = Response<Schemas["ImportRowError"]>;
/** The result of a record import. `errors` is re-spelled for the reason
 *  `BatchUserSummary` re-spells its own arrays: `Response<>` is shallow. */
export type ImportSummary = Omit<Response<Schemas["ImportSummary"]>, "errors"> & {
  errors: ImportRowError[];
};

export type ColumnType = Schemas["ColumnType"];
export type ConversionReport = Response<Schemas["ConversionReport"]>;
export type ConversionFailure = Response<Schemas["ConversionFailure"]>;
export type RecomputeReport = Response<Schemas["RecomputeReport"]>;
export type FormType = Schemas["FormType"];
export type ResourceType = Schemas["ResourceType"];
/** The backend calls it `Action`; in the UI it is always an action *on* something. */
export type PermissionAction = Schemas["Action"];

// ---- The config blobs: shapes the backend validates but does not publish ----

/** How a text column is edited. Unset means "single". "rich" is the one that
 *  changes what is *stored*: HTML rather than plain text (sanitised on write by
 *  the backend — see columns/richtext.py). */
export type TextMode = "single" | "multiline" | "rich";

export interface ColumnConfig {
  required?: boolean;
  default?: unknown;
  onupdate?: unknown;
  /** Text columns only. One line or several is an editing choice, not a storage
   *  one, so it lives here rather than in `type` — which also means it can be
   *  changed after the column exists, as `type` cannot. */
  text_mode?: TextMode;
  /** Choice options are plain labels; a cell stores the label itself. */
  options?: string[];
  /** Choice columns only. With this on the options are what the column *offers*:
   *  a cell may hold an answer of its own, stored as the typed string like any
   *  other label, so nothing downstream can tell the two apart. */
  allow_other?: boolean;
  /** Nullable, not merely absent: deleting the target table clears these in place
   *  rather than dropping the keys, so the server really does send `null` here. */
  target_table_uuid?: string | null;
  display_column_uuid?: string | null;
  /** Lookup columns only. The target column a *scanned code* is matched against
   *  (a barcode or text column) — found by this, shown by `display_column_uuid`. */
  match_column_uuid?: string | null;
  /** Nested lookup: the sibling lookup whose value filters this one's options,
   *  and the target-table lookup column the filter matches on. Set together. */
  parent_column_uuid?: string | null;
  target_filter_column_uuid?: string | null;
  /** Lookup columns only. Narrows which target rows the picker offers, over the
   *  *target table's* columns. Saved with the column and applied server-side; the
   *  picker never sends one, because a caller-chosen predicate would make a
   *  lookup-only target's hidden columns readable by elimination. */
  option_filters?: FilterGroup | null;
  /** Lookup columns only. Lets the picker create a missing target row instead of
   *  dead-ending. An affordance and nothing more: the button also needs `create`
   *  on the *target* table, and the target's own route enforces that whatever this
   *  says. Only the pickers honour it — import and the API still refuse a label
   *  that matches no row. */
  allow_create?: boolean;
  multiple?: boolean;
  allowed_schemes?: string[];
  label?: string;
  /** Text, link and email columns. */
  max_length?: number;
  /** Phone columns only. `default_region` is what lets a *national* number be
   *  typed at all: without one the server takes only a number carrying its own
   *  country code, because a geography guess would read one country's number as
   *  another's. `display_format` is a UI hint like `number_format`. */
  default_region?: string;
  allowed_regions?: string[];
  display_format?: "e164" | "national" | "international";
  /** Barcode columns only. The symbology, which decides what a valid value *is*
   *  — not a UI hint. Unset means Code 128. See `lib/barcode.ts`. */
  barcode_format?: "code128" | "ean13" | "upca";
  /** Barcode columns only. Records created with the cell empty get the next code in
   *  the sequence — `generate_prefix` + a number zero-padded to `generate_digits`
   *  (Code 128; EAN/UPC get whatever the prefix leaves, plus the check digit). Create
   *  only, never on an edit. Requires `unique`. See `columns/autogen.py`. */
  auto_generate?: boolean | null;
  generate_prefix?: string | null;
  generate_digits?: number | null;
  /** Location columns only. A cell is an OBJECT — `{address, lat, lng}` — which
   *  is why `lib/location.ts` exists: `String(value)` on one is `[object Object]`,
   *  so every surface that shows a location goes through that module. */
  require_coordinates?: boolean;
  default_center?: { lat: number; lng: number } | null;
  default_zoom?: number;
  map_link?: "osm" | "google" | "apple";
  /** Colour columns only. A palette the picker offers first — it constrains
   *  nothing, because the point of a colour field is picking one. */
  swatches?: string[];
  /** Number, rating, duration and the temporal types — read per type. On a
   *  rating `max` is the top of the scale, which is a bound like any other; on a
   *  duration both are counts of seconds. */
  min?: number | string;
  max?: number | string;
  /** Rating columns only. Which glyph the scale is drawn with. */
  rating_icon?: "star" | "heart" | "number";
  /** Duration columns only. A cell holds seconds; this is how they are shown and
   *  typed. A display setting in the same sense `number_format` is — the server
   *  never formats anything, so a CSV carries the raw seconds. */
  duration_format?: "h:mm" | "h:mm:ss" | "m:ss" | "decimal_hours";
  formula?: string;
  [key: string]: unknown;
}

export interface ViewSort {
  column_uuid: string;
  direction: "asc" | "desc";
}

export interface FilterCondition {
  column_uuid: string;
  operator: string;
  value?: unknown;
}

export interface FilterGroup {
  conjunction: "and" | "or";
  conditions: FilterCondition[];
}

export interface ViewConfig {
  filters?: FilterGroup;
  sorts?: ViewSort[];
  group_by?: { column_uuid: string } | null;
  hidden_columns?: string[];
  column_order?: string[];
  page_size?: number;
}

/** What an unmet condition does to the field it governs. */
export type ConditionEffect = "hide" | "disable";

/**
 * When a form field applies.
 *
 * `when` is a view's `FilterGroup`, deliberately the same shape: the same operators
 * over the same columns, asked of the one record being filled in rather than of every
 * record. An empty `conditions` means **always**, matching what an empty filter group
 * does to a view — so a half-built block is inert rather than hiding the field it was
 * meant to reveal.
 */
export interface FieldCondition {
  when: FilterGroup;
  effect: ConditionEffect;
}

export interface FormField {
  column_uuid: string;
  included: boolean;
  enabled: boolean;
  order: number;
  label_override?: string | null;
  /** Absent means unconditional, which is most fields. */
  condition?: FieldCondition | null;
}

export interface FormConfig {
  fields: FormField[];
}

/** The generated shape, with its untyped `config` replaced by the one the UI reads. */
export type Column = Omit<Response<Schemas["ColumnRead"]>, "config"> & {
  config: ColumnConfig;
};
export type View = Omit<Response<Schemas["ViewRead"]>, "config"> & {
  config: ViewConfig;
};
export type Form = Omit<Response<Schemas["FormRead"]>, "config"> & {
  config: FormConfig;
};

/** What restoring a column answers with: the column, plus the one consequence of
 *  its delete that the restore does *not* undo and can still be observed — the
 *  table being left without a primary column. Built on the refined `Column` so the
 *  `config` shape does not have to be stated twice. */
export type RestoredColumn = Column &
  Pick<Response<Schemas["RestoredColumnRead"]>, "table_has_no_primary_column">;

/** Metrics need no refinement, unlike the three above: a metric's config is one
 *  shape whatever the metric is, so the backend types it as a Pydantic model and
 *  the generated types already say what it holds. */
export type Metric = Response<Schemas["MetricRead"]>;
export type MetricConfig = Response<Schemas["MetricConfig"]>;
/** One card's answer. `value` and `error` are alternatives — a formula whose
 *  column was renamed reports why rather than reading zero. */
export type MetricValue = Response<Schemas["MetricValue"]>;
export type MetricValues = Response<Schemas["MetricValues"]>;
