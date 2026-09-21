export type Profile = { model: string; [key: string]: unknown };
export type Endpoint = {
  id: string;
  name: string;
  base_url: string;
  profile: Profile;
  enabled: boolean;
  max_active_runs: number;
  has_api_key: boolean;
};
export type Case = {
  id: string;
  source: string;
  locator: Record<string, unknown>;
  review_time: string;
  created_at: string;
};
export type Job = {
  id: string;
  state: string;
  started_at: string | null;
  finished_at: string | null;
  failure_code: string | null;
  cancel_requested_at: string | null;
};
export type Analysis = {
  id: string;
  case_id: string;
  endpoint_id: string;
  endpoint_name: string;
  engine: string;
  model: string;
  status: string;
  created_at: string;
  active_job: string | null;
  can_retry: boolean;
  failure_code: string | null;
  run_path: string;
  task_package: Record<string, string>;
  knowledge_build: string | null;
  jobs: Job[];
};
export type Snapshot = {
  cases: Case[];
  analyses: Analysis[];
  endpoints: Endpoint[];
  settings: { max_active_runs: number };
};
export type Outcome = {
  index?: number;
  case_id?: string;
  analysis_id?: string;
  job_id?: string;
  status: string;
  failure_code?: string;
};
export type Batch = {
  total?: number;
  successful?: number;
  failed: number;
  submitted?: number;
  outcomes: Outcome[];
};
export const caseLabel = (c: Case) => {
  const anchor = c.locator.micro_specimen_id ?? c.locator.cohort_accession;
  return `${c.source.toUpperCase()} · ${anchor ?? Object.values(c.locator).join(" / ")}`;
};
export async function request<T>(path: string, payload?: unknown): Promise<T> {
  const r = await fetch(
    path,
    payload === undefined
      ? undefined
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        },
  );
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || "operation_failed");
  return data;
}
export const operation = <T>(name: string, payload: unknown) =>
  request<T>(`/operations/${name}`, payload);
export function message(error: unknown) {
  const code = error instanceof Error ? error.message : "operation_failed";
  const messages: Record<string, string> = {
    model_endpoint_unavailable: "Model endpoint is unavailable.",
    invalid_default_knowledge:
      "The configured clinical knowledge is unavailable. Contact the application administrator.",
    analysis_not_retryable: "This analysis cannot be retried. Use Run Again.",
    operation_failed:
      "The operation could not be completed. Check your input and try again.",
  };
  return (
    messages[code] || "Unable to connect to the application. Please try again."
  );
}
export function fileBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(new Error("upload_failed"));
    reader.readAsDataURL(file);
  });
}
