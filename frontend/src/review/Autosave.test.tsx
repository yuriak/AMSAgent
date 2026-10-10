import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { useAnnotation } from "./Annotation";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
test("debounces typing and retains newer text while a slow save is in flight", async () => {
  vi.useFakeTimers();
  const saves: Record<string, unknown>[] = [];
  let release: (value: unknown) => void = () => {};
  const original = {
    task_id: "M1",
    annotator_id: "A",
    response: {},
    schema: { fields: [{ id: "comment", type: "textarea" }] },
    schema_digest: "s",
    status: "untouched",
    updated_at: null,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body));
      if (url.endsWith("annotation_save")) {
        saves.push(body);
        if (saves.length === 1)
          return new Promise((resolve) => {
            release = resolve;
          });
        return {
          ok: true,
          json: async () => ({
            ...original,
            response: body.response,
            status: "draft",
            updated_at: "second",
          }),
        };
      }
      return {
        ok: true,
        json: async () => (url.endsWith("annotation_get") ? original : {}),
      };
    }),
  );
  const { result } = renderHook(() =>
    useAnnotation("analysis", "M1", "A", true),
  );
  await act(async () => {
    await Promise.resolve();
  });
  act(() => result.current.update("comment", "first"));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1999);
  });
  expect(saves).toHaveLength(0);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1);
  });
  expect(saves).toHaveLength(1);
  act(() => result.current.update("comment", "newer uninterrupted text"));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2500);
  });
  expect(saves).toHaveLength(1);
  await act(async () => {
    release({
      ok: true,
      json: async () => ({
        ...original,
        response: { comment: "first" },
        status: "draft",
        updated_at: "first",
      }),
    });
  });
  expect(result.current.record?.response.comment).toBe(
    "newer uninterrupted text",
  );
  await act(async () => {
    await vi.runOnlyPendingTimersAsync();
  });
  expect(saves).toHaveLength(2);
  expect(saves[1].response).toEqual({ comment: "newer uninterrupted text" });
  expect(saves[1].expected_updated_at).toBe("first");
  act(() => result.current.update("comment", "last edit before leave"));
  await act(async () => {
    expect(await result.current.flush()).toBe(true);
  });
  expect(saves[2].response).toEqual({ comment: "last edit before leave" });
});
