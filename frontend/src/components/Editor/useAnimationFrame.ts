import { useEffect, useRef } from "react";

/**
 * Run `callback` once per animation frame as long as `enabled` is true.
 *
 * The latest callback is always called (no stale closure surprises) — we keep
 * it in a ref so updating it doesn't restart the rAF loop.
 */
export function useAnimationFrame(
  enabled: boolean,
  callback: (timestamp: number) => void,
) {
  const cbRef = useRef(callback);
  cbRef.current = callback;

  useEffect(() => {
    if (!enabled) return;
    let raf = 0;
    const tick = (ts: number) => {
      cbRef.current(ts);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [enabled]);
}
