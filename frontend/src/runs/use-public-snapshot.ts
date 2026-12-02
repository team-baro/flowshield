"use client";

import { useEffect, useState } from "react";
import { fetchJson } from "@/types";

export function usePublicSnapshot<T>(path: string, validate: (value: unknown) => value is T) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      if (controller.signal.aborted || document.hidden || pending) return;
      clearTimeout(timer);
      pending = true;
      setLoading(true);
      try {
        const value = await fetchJson<unknown>(path, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!validate(value)) {
          setError(true);
        } else {
          setData(value);
          setError(false);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        pending = false;
        if (!controller.signal.aborted) {
          setLoading(false);
          if (!document.hidden) timer = setTimeout(() => void read(), 60000);
        }
      }
    }
    function visibility() {
      clearTimeout(timer);
      if (!document.hidden) void read();
    }
    document.addEventListener("visibilitychange", visibility);
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [path, validate, attempt]);
  return { data, error, loading, refresh: () => setAttempt((n) => n + 1) };
}
