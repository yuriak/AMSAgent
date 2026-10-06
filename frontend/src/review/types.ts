import type { Analysis, Case } from "../api";
export type Task = { id: string; question: string };
export type Block = {
  kind: "markdown" | "task";
  task_id?: string;
  title?: string;
  markdown: string;
};
export type ReviewData = {
  analysis: Omit<Analysis, "run_path">;
  case: Case;
  context: string;
  tasks: Task[];
  related: {
    id: string;
    engine: string;
    model: string;
    status: string;
    created_at: string;
  }[];
  reviewable: boolean;
  review_status?: { code: string; message: string };
  report: { blocks: Block[]; valid: boolean } | null;
};
export type WorkspaceFile = {
  path: string;
  size: number;
  digest: string;
  content_type: string;
  is_dictionary: boolean;
};
export type SourceTarget = { path: string; start?: string; end?: string };
export type SourcePage = {
  kind: "csv" | "text";
  path: string;
  text?: string;
  columns?: string[];
  rows?: Record<string, string>[];
  page?: number;
  limit?: number;
  total?: number;
  resolved?: boolean;
  highlight_ids?: string[];
};
export type Field = {
  id: string;
  label: string;
  type: "radio" | "checkbox" | "select" | "text" | "textarea";
  required?: boolean;
  options?: { value: string; label: string }[];
  help?: string;
  visible_when?: { field: string; equals?: string; in?: string[] };
};
export type Schema = {
  id: string;
  version: string;
  title: string;
  description?: string;
  fields: Field[];
};
export type ResponseData = Record<string, string | string[]>;
export type Annotation = {
  id?: string;
  task_id: string;
  annotator_id: string;
  schema: Schema;
  schema_digest: string;
  response: ResponseData;
  status: "untouched" | "draft" | "submitted";
  updated_at?: string | null;
};
