// The bet slip as any component reads it: useSlip() inside <SlipProvider> (slip.tsx).
import { createContext, useContext } from "react";

export type Slip = { gameIds: number[]; has: (id: number) => boolean; toggle: (id: number) => void };

export const SlipContext = createContext<Slip | null>(null);

export function useSlip(): Slip {
  const slip = useContext(SlipContext);
  if (!slip) throw new Error("useSlip must be used inside <SlipProvider>");
  return slip;
}
