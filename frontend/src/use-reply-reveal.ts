"use client";

import { useLayoutEffect, useState } from "react";

export function useReplyReveal(text: string, reveal: boolean) {
  const [shown, setShown] = useState(0);
  const revealing = reveal && shown < text.length;

  useLayoutEffect(() => {
    if (!reveal || !text) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (motion.matches || document.hidden) {
      setShown(text.length);
      return;
    }

    let offset = 0;
    const segments =
      typeof Intl.Segmenter === "function"
        ? Array.from(new Intl.Segmenter().segment(text), ({ segment }) => segment)
        : Array.from(text);
    const ends = segments.map((segment) => {
      offset += segment.length;
      return offset;
    });
    const duration = Math.min(1600, Math.max(250, ends.length * 11));
    const start = performance.now();
    let frame: number;

    function revealFrame(now: number) {
      const progress = Math.min(1, (now - start) / duration);
      const index = Math.max(0, Math.floor(progress * ends.length) - 1);
      setShown(ends[index]);
      if (progress < 1) frame = requestAnimationFrame(revealFrame);
    }

    function finishIfNeeded() {
      if (motion.matches || document.hidden) {
        cancelAnimationFrame(frame);
        setShown(text.length);
      }
    }

    setShown(ends[0]);
    frame = requestAnimationFrame(revealFrame);
    motion.addEventListener("change", finishIfNeeded);
    document.addEventListener("visibilitychange", finishIfNeeded);
    return () => {
      cancelAnimationFrame(frame);
      motion.removeEventListener("change", finishIfNeeded);
      document.removeEventListener("visibilitychange", finishIfNeeded);
    };
  }, [reveal, text]);

  return { shown, revealing };
}
