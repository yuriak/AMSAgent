import { useCallback, useEffect, useRef, useState } from "react";
import { operation } from "../api";
import type { Annotation, Field, ResponseData, Schema } from "./types";

// The router waits for this guard before unmounting a report with pending edits.
export const reviewNavigation: { flush?: () => Promise<boolean> } = {};
export function visible(field: Field, response: ResponseData) {
  const c = field.visible_when;
  return (
    !c ||
    (c.equals !== undefined
      ? response[c.field] === c.equals
      : c.in?.includes(String(response[c.field])))
  );
}
export function clean(schema: Schema, response: ResponseData) {
  const result: ResponseData = {};
  for (const f of schema.fields)
    if (visible(f, result) && response[f.id] !== undefined)
      result[f.id] = response[f.id];
  return result;
}
export function useAnnotation(
  id: string,
  task: string,
  annotator: string,
  enabled: boolean,
) {
  const [record, setRecord] = useState<Annotation>();
  const [state, setState] = useState("");
  const [statuses, setStatuses] = useState<Record<string, string>>({});
  const current = useRef<Annotation | undefined>(undefined),
    dirty = useRef(false),
    revision = useRef(0),
    saving = useRef<Promise<boolean> | undefined>(undefined),
    timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const flush = useCallback(async (): Promise<boolean> => {
    clearTimeout(timer.current);
    if (saving.current) {
      const ok = await saving.current;
      if (!ok) return false;
    }
    if (!dirty.current || !current.current) return true;
    const save = async () => {
      while (dirty.current && current.current) {
        const old = current.current,
          version = revision.current;
        setState("Saving…");
        try {
          const saved = await operation<Annotation>("annotation_save", {
            identifier: id,
            task_id: old.task_id,
            annotator_id: old.annotator_id,
            response: old.response,
            schema_digest: old.schema_digest,
            expected_updated_at: old.updated_at ?? null,
          });
          current.current = {
            ...saved,
            response:
              revision.current === version
                ? saved.response
                : current.current.response,
          };
          dirty.current = revision.current !== version;
          setRecord({ ...current.current });
          setStatuses((s) => ({ ...s, [saved.task_id]: saved.status }));
          setState(dirty.current ? "Unsaved changes" : "Saved");
        } catch {
          setState(
            "Save failed. Your changes remain here; retry before leaving.",
          );
          return false;
        }
      }
      return true;
    };
    saving.current = save();
    const ok = await saving.current;
    saving.current = undefined;
    return ok;
  }, [id]);
  useEffect(() => {
    reviewNavigation.flush = flush;
    const before = (e: BeforeUnloadEvent) => {
      if (dirty.current || saving.current) {
        void flush();
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", before);
    return () => {
      if (reviewNavigation.flush === flush) delete reviewNavigation.flush;
      window.removeEventListener("beforeunload", before);
      clearTimeout(timer.current);
    };
  }, [flush]);
  useEffect(() => {
    let ignore = false;
    if (!enabled || !annotator) {
      setRecord(undefined);
      current.current = undefined;
      return;
    }
    current.current = undefined;
    setRecord(undefined);
    setState("Loading annotation…");
    Promise.all([
      operation<Annotation>("annotation_get", {
        identifier: id,
        task_id: task,
        annotator_id: annotator,
      }),
      operation<Record<string, string>>("annotation_statuses", {
        identifier: id,
        annotator_id: annotator,
      }),
    ])
      .then(([r, s]) => {
        if (!ignore) {
          current.current = r;
          dirty.current = false;
          setRecord(r);
          setStatuses(s);
          setState(r.updated_at ? "Saved" : "Not started");
        }
      })
      .catch(() => {
        if (!ignore) setState("Annotation unavailable.");
      });
    return () => {
      ignore = true;
    };
  }, [id, task, annotator, enabled]);
  function update(key: string, value: string | string[]) {
    if (!current.current) return;
    const r = current.current;
    current.current = {
      ...r,
      response: clean(r.schema, { ...r.response, [key]: value }),
    };
    revision.current++;
    dirty.current = true;
    setRecord({ ...current.current });
    setState("Unsaved changes");
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void flush(), 700);
  }
  return { record, state, statuses, update, flush };
}
export function AnnotationForm({
  record,
  state,
  update,
  retry,
}: {
  record?: Annotation;
  state: string;
  update: (key: string, value: string | string[]) => void;
  retry: () => void;
}) {
  if (!record) return <p role="status">{state}</p>;
  return (
    <section
      className="annotation-form"
      aria-label={`Annotation for ${record.task_id}`}
    >
      <h4>
        {record.schema.title} · {record.task_id}
      </h4>
      <p>{record.schema.description}</p>
      {record.schema.fields
        .filter((f) => visible(f, record.response))
        .map((f) => (
          <fieldset key={f.id}>
            <legend>
              {f.label}
              {f.required ? " *" : ""}
            </legend>
            {f.help && <p className="field-help">{f.help}</p>}
            {f.type === "radio" || f.type === "checkbox" ? (
              f.options?.map((o) => (
                <label className="choice" key={o.value}>
                  <input
                    type={f.type}
                    name={`${record.task_id}-${f.id}`}
                    checked={
                      f.type === "radio"
                        ? record.response[f.id] === o.value
                        : (record.response[f.id] || []).includes(o.value)
                    }
                    onChange={(e) =>
                      update(
                        f.id,
                        f.type === "radio"
                          ? o.value
                          : e.target.checked
                            ? [
                                ...((record.response[f.id] as string[]) || []),
                                o.value,
                              ]
                            : (
                                (record.response[f.id] as string[]) || []
                              ).filter((v) => v !== o.value),
                      )
                    }
                  />
                  {o.label}
                </label>
              ))
            ) : f.type === "select" ? (
              <select
                aria-label={f.label}
                value={String(record.response[f.id] || "")}
                onChange={(e) => update(f.id, e.target.value)}
              >
                <option value="">Select…</option>
                {f.options?.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : f.type === "textarea" ? (
              <textarea
                aria-label={f.label}
                maxLength={12000}
                value={String(record.response[f.id] || "")}
                onChange={(e) => update(f.id, e.target.value)}
              />
            ) : (
              <input
                aria-label={f.label}
                maxLength={12000}
                value={String(record.response[f.id] || "")}
                onChange={(e) => update(f.id, e.target.value)}
              />
            )}
          </fieldset>
        ))}
      <p role="status">{state}</p>
      {state.startsWith("Save failed") && (
        <button onClick={retry}>Retry save</button>
      )}
      <small>
        Required answers determine completion; partial annotations are saved
        automatically.
      </small>
    </section>
  );
}
