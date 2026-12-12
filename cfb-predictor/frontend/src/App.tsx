import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { ComingSoon, Layout } from "./components/Layout";
import { BetSlip } from "./pages/BetSlip";
import { Matchup } from "./pages/Matchup";
import { ThisWeek } from "./pages/ThisWeek";
import { TrackRecord } from "./pages/TrackRecord";
import { Gametime, Gameplan, Gamehut } from "./pages/SubscriberTools";
import { PlayerIntel } from "./pages/PlayerIntel";
import { SlipProvider } from "./slip";
import { SubscriberSessionProvider } from "./subscriberSession";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<SubscriberSessionProvider><Layout /></SubscriberSessionProvider>}>
        <Route index element={<ThisWeek />} />
        <Route path="matchup" element={<Matchup />} />
        <Route path="slip" element={<BetSlip />} />
        <Route path="track" element={<TrackRecord />} />
        <Route path="gametime" element={<Gametime />} />
        <Route path="gameday" element={<Navigate to="/gametime" replace />} />
        <Route path="gameplan" element={<Gameplan />} />
        <Route path="gamehut" element={<Gamehut />} />
        <Route path="playerintel" element={<PlayerIntel />} />
        <Route path="*" element={<ComingSoon title="Page not found" />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <SlipProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </SlipProvider>
  );
}
