// The bet slip as any component reads it: useSlip() inside <SlipProvider> (slip.tsx).
import { createContext, useContext } from "react";
import type { Week } from "./api";

export type Slip = {
  /** The /week response the slip's bets come from (needed to lock a plan). */
  week: Week | null;
  gameIds: number[];
  has: (id: number) => boolean;
  toggle: (id: number) => void;
  /** Called when a week loads; a different week empties the slip. */
  setWeek: (week: Week) => void;
  clear: () => void;
};

export const SlipContext = createContext<Slip | null>(null);

export function useSlip(): Slip {
  const slip = useContext(SlipContext);
  if (!slip) throw new Error("useSlip must be used inside <SlipProvider>");
  return slip;
}
