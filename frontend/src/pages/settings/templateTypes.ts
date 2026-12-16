/** Payloads of the Excel template routes (backend/marketlens/api/routes_templates.py, services/excel_template.py). */

export interface TemplateSummary {
  id: number;
  name: string;
  filename: string;
  sheet: string;
  is_default: boolean;
  size: number;
  created_at: string;
  updated_at: string;
  file_missing: boolean;
  macros: boolean;
}

export interface TemplateList {
  templates: TemplateSummary[];
  max_templates: number;
  max_upload_mb: number;
  info_sheet: string;
  sheet_names: string[];
}

/** Something a row can be filled with: a line item, a price/share figure, a company detail, or "clear". */
export interface TemplateTarget {
  key: string;
  label: string;
  group: string;
  unit: string;
}

/** A block of periods: a header row of dates with the labelled rows under it. */
export interface TemplateSection {
  index: number;
  header_row: number;
  title: string | null;
  kind: "A" | "Q" | null;
  kind_source: "title" | "dates" | "chosen" | string;
  columns: number;
  first_cell: string;
  last_cell: string;
  recognised: number;
  dates_kept: number;
}

export type RowStatus = "fill" | "leave" | "clear" | "kept";

export interface TemplateRow {
  row: number;
  label: string;
  section: number | null;
  kind: "meta" | "item";
  suggested: string | null;
  confidence: number;
  target: string | null;
  target_label: string | null;
  corrected: boolean;
  status: RowStatus;
  cells: number;
  cells_kept: number;
  has_figures: boolean;
}

/** What a workbook would do as a template (the preview), also part of a saved template's detail. */
export interface TemplateAnalysis {
  sheet: string | null;
  sheets: string[];
  sheet_found_by: "name" | "chosen" | "guess" | "none" | string;
  layout: "marketlens" | "screener" | "custom" | string;
  usable: boolean;
  sections: TemplateSection[];
  rows: TemplateRow[];
  recognised: number;
  unrecognised: number;
  warnings: string[];
  targets: TemplateTarget[];
}

export interface TemplatePreview extends TemplateAnalysis {
  filename: string;
  size: number;
}

export type TemplateDetail = TemplateSummary & TemplateAnalysis;

/** Corrections: row number -> target key, "clear", or null (leave the row alone); header row -> "A" | "Q". */
export interface TemplateOverrides {
  rows: Record<string, string | null>;
  kinds: Record<string, "A" | "Q">;
}
