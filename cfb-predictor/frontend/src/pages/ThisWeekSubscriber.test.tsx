import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { SlipProvider } from "../slip";
import { SessionContext } from "../useSubscriberSession";
import { ThisWeek } from "./ThisWeek";

afterEach(() => { vi.unstubAllGlobals(); sessionStorage.clear(); });

it("loads GameIntel weeks for a signed-in subscriber while keeping refresh staff-only", async () => {
  const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/status") return new Response(JSON.stringify({ access_code_required: true }));
    if (url === "/api/week") {
      expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer subscriber-token");
      const { week } = JSON.parse(String(init?.body));
      return new Response(JSON.stringify({ season: 2026, week: week ?? 15, games: [], opportunities: [], skipped: [] }));
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal("fetch", fetcher);
  const value = { session: { subscriber_id: "one", display_name: "subscriber", credential: "subscriber-token", session_expires_at: 4_000_000_000 },
    expired: false, start: vi.fn(), signOut: vi.fn() };
  render(<SessionContext.Provider value={value}><SlipProvider><MemoryRouter><ThisWeek /></MemoryRouter></SlipProvider></SessionContext.Provider>);
  expect(await screen.findByText("No games to show for this week")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Week"), "21");
  await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url === "/api/week")).toHaveLength(2));
  await userEvent.click(screen.getByRole("button", { name: "Refresh data" }));
  expect(await screen.findByRole("heading", { name: "Enter the access code" })).toBeInTheDocument();
  expect(fetcher.mock.calls.filter(([url]) => url === "/api/week")).toHaveLength(2);
});
