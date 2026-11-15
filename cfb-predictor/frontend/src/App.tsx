import { BrowserRouter, Route, Routes } from "react-router";
import { ComingSoon, Layout } from "./components/Layout";
import { Matchup } from "./pages/Matchup";
import { ThisWeek } from "./pages/ThisWeek";
import { SlipProvider } from "./slip";

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<ThisWeek />} />
        <Route path="matchup" element={<Matchup />} />
        <Route path="slip" element={<ComingSoon title="Bet slip" />} />
        <Route path="track" element={<ComingSoon title="Track record" />} />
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
