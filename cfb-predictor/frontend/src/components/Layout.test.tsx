import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import { SlipProvider } from "../slip";
import { SubscriberSessionProvider } from "../subscriberSession";
import { Layout } from "./Layout";

it("keeps subscriber access and theme controls in the shared header", () => {
  render(<SlipProvider><SubscriberSessionProvider><MemoryRouter><Layout /></MemoryRouter></SubscriberSessionProvider></SlipProvider>);
  expect(screen.getByRole("button", { name: "Log in" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Sign up" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Dark theme" })).toBeInTheDocument();
  expect(screen.getByRole("contentinfo")).toHaveTextContent("Subscriber tools provide paper analysis only; no wagers are placed.");
});
