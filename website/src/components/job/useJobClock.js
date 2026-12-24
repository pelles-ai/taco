import {useCallback, useEffect, useRef, useState} from 'react';

/** Seconds of the recording per second on screen: slower than it happened, so it can be read. */
const PACE = 0.55;

export const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Plays a recording from 0 to ``end``. Stops by itself at the end or when the box leaves the screen. */
export default function useJobClock({end, box}) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const onScreen = useRef(true);
  const limit = useRef(end);
  limit.current = end;

  useEffect(() => {
    if (!box.current) return undefined;
    const watcher = new IntersectionObserver(
      ([entry]) => {
        onScreen.current = entry.isIntersecting;
      },
      {threshold: 0.1},
    );
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, [box]);

  useEffect(() => {
    if (!playing) return undefined;
    let frame;
    let last = performance.now();
    const tick = (now) => {
      // A tab in the background delivers one huge step; skip it.
      const step = Math.min(now - last, 100) / 1000;
      last = now;
      if (onScreen.current) setT((before) => Math.min(limit.current, before + step * PACE));
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing]);

  useEffect(() => {
    if (playing && t >= end) setPlaying(false);
  }, [t, end, playing]);

  const play = useCallback(() => setPlaying(true), []);
  const pause = useCallback(() => setPlaying(false), []);
  const seek = useCallback((to) => setT(to), []);
  const restart = useCallback(() => {
    setT(0);
    setPlaying(true);
  }, []);
  return {t, playing, play, pause, seek, restart, done: t >= end};
}
