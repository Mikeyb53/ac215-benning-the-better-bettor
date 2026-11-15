// The bet slip's provider: holds which games the user has added, for every screen.
import { useCallback, useMemo, useState, type ReactNode } from "react";
import { SlipContext } from "./useSlip";

export function SlipProvider({ children }: { children: ReactNode }) {
  const [gameIds, setGameIds] = useState<number[]>([]);
  const toggle = useCallback(
    (id: number) => setGameIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id])),
    [],
  );
  const value = useMemo(() => ({ gameIds, has: (id: number) => gameIds.includes(id), toggle }), [gameIds, toggle]);
  return <SlipContext.Provider value={value}>{children}</SlipContext.Provider>;
}
