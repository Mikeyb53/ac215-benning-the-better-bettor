// The bet slip's provider: the loaded week and which of its games the user has added.
import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import type { Week } from "./api";
import { SlipContext } from "./useSlip";

type Props = { children: ReactNode; initialWeek?: Week | null; initialGameIds?: number[] };

export function SlipProvider({ children, initialWeek = null, initialGameIds = [] }: Props) {
  const [week, setWeekState] = useState<Week | null>(initialWeek);
  const [gameIds, setGameIds] = useState<number[]>(initialGameIds);
  const toggle = useCallback(
    (id: number) => setGameIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id])),
    [],
  );
  const current = useRef(initialWeek);
  const setWeek = useCallback((next: Week) => {
    const prev = current.current;
    if (prev && (prev.season !== next.season || prev.week !== next.week)) setGameIds([]);
    current.current = next;
    setWeekState(next);
  }, []);
  const clear = useCallback(() => setGameIds([]), []);
  const value = useMemo(
    () => ({ week, gameIds, has: (id: number) => gameIds.includes(id), toggle, setWeek, clear }),
    [week, gameIds, toggle, setWeek, clear],
  );
  return <SlipContext.Provider value={value}>{children}</SlipContext.Provider>;
}
