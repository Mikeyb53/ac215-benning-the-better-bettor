import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { SubscriberAccount } from "./SubscriberAccount";
import { SubscriberSessionProvider } from "../subscriberSession";

afterEach(() => {
  vi.unstubAllGlobals();
  delete window.google;
});

it("requires paper acknowledgement before signup and sends the Google token", async () => {
  let callback: (response: { credential: string }) => void = () => {};
  window.google = { accounts: { id: {
    initialize: ({ callback: cb }) => { callback = cb; },
    renderButton: (element) => { element.textContent = "Google button"; },
    disableAutoSelect: vi.fn(),
  } } };
  const fetcher = vi.fn(async (url: string, options?: RequestInit) => {
    if (url.endsWith("/config") && options?.method !== "POST") {
      return new Response(JSON.stringify({ oauth_client_id: "client" }));
    }
    return new Response(JSON.stringify({
      subscriber_id: "subscriber-1", display_name: "test.user", session_expires_at: Math.floor(Date.now() / 1000) + 3600,
    }));
  });
  vi.stubGlobal("fetch", fetcher);
  render(<SubscriberSessionProvider><SubscriberAccount /></SubscriberSessionProvider>);
  await userEvent.click(screen.getByRole("button", { name: "Sign up" }));
  expect(fetcher).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("checkbox"));
  await screen.findByText("Google button");
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByText("Google button"));
  callback({ credential: "signed-token" });
  expect(await screen.findByText("test.user")).toBeVisible();
  expect(screen.queryByText("Sign out")).not.toBeInTheDocument();
  const [url, options] = fetcher.mock.calls[1];
  expect(url).toBe("/api/subscriber/signup");
  expect(new Headers(options?.headers).get("Authorization")).toBe("Bearer signed-token");
  expect(JSON.parse(String(options?.body))).toEqual({ paper_only_acknowledged: true });
  await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
  expect(screen.getByRole("button", { name: "Log in" })).toBeInTheDocument();
  expect(window.google?.accounts.id.disableAutoSelect).toHaveBeenCalledOnce();
});

it("reports an unapproved account without signing in", async () => {
  let callback: (response: { credential: string }) => void = () => {};
  window.google = { accounts: { id: {
    initialize: ({ callback: cb }) => { callback = cb; },
    renderButton: (element) => { element.textContent = "Google button"; },
    disableAutoSelect: vi.fn(),
  } } };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/config")
    ? new Response(JSON.stringify({ oauth_client_id: "client" }))
    : new Response("{}", { status: 403 })));
  render(<SubscriberSessionProvider><SubscriberAccount /></SubscriberSessionProvider>);
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByText("Google button");
  callback({ credential: "signed-token" });
  expect(await screen.findByRole("alert")).toHaveTextContent("not approved");
  expect(screen.queryByText("Subscriber account")).not.toBeInTheDocument();
});

it("shows the verified name after login and rejects a missing display name", async () => {
  let callback: (response: { credential: string }) => void = () => {};
  window.google = { accounts: { id: {
    initialize: ({ callback: cb }) => { callback = cb; },
    renderButton: (element) => { element.textContent = "Google button"; },
    disableAutoSelect: vi.fn(),
  } } };
  const account: { displayName?: string } = {};
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/config")
    ? new Response(JSON.stringify({ oauth_client_id: "client" }))
    : new Response(JSON.stringify({ subscriber_id: "subscriber-1", display_name: account.displayName,
      session_expires_at: Math.floor(Date.now() / 1000) + 3600 }))));
  render(<SubscriberSessionProvider><SubscriberAccount /></SubscriberSessionProvider>);
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
  await screen.findByText("Google button");
  callback({ credential: "signed-token" });
  expect(await screen.findByRole("alert")).toHaveTextContent("invalid or expired session");
  account.displayName = "another.user";
  callback({ credential: "signed-token" });
  expect(await screen.findByText("another.user")).toBeVisible();
  expect(screen.getByRole("button", { name: "Sign out" }).querySelector("svg")).toHaveAttribute("aria-hidden", "true");
});
