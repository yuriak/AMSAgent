import { useEffect, useState } from "react";
import { operation } from "./api";
type Progress = {
  saved: number;
  submitted: number;
  total: number;
  complete: boolean;
};
export function AnnotationCompletion({
  analysis,
  annotator,
  revision = "",
}: {
  analysis: string;
  annotator: string;
  revision?: string;
}) {
  const [progress, setProgress] = useState<Progress>();
  const [format, setFormat] = useState("csv");
  useEffect(() => {
    let ignore = false;
    setProgress(undefined);
    if (annotator)
      void operation<Progress>("annotation_progress", {
        identifier: analysis,
        annotator_id: annotator,
      })
        .then((p) => {
          if (!ignore) setProgress(p);
        })
        .catch(() => {});
    return () => {
      ignore = true;
    };
  }, [analysis, annotator, revision]);
  if (!annotator)
    return <small>Choose an Annotator ID to view progress.</small>;
  if (!progress)
    return <small>Annotation progress unavailable or loading.</small>;
  return (
    <span className="annotation-completion">
      <small>
        {progress.saved}/{progress.total} saved · {progress.submitted}/
        {progress.total} submitted
      </small>
      {progress.complete && (
        <>
          <strong>Annotation complete</strong>
          <select
            aria-label={`Export format ${analysis}`}
            value={format}
            onChange={(e) => setFormat(e.target.value)}
          >
            <option value="csv">CSV</option>
            <option value="jsonl">JSONL</option>
          </select>
          <a
            href={`/analyses/${encodeURIComponent(analysis)}/annotation-export?${new URLSearchParams({ format, annotator_id: annotator })}`}
            download
          >
            Export annotations
          </a>
        </>
      )}
    </span>
  );
}
