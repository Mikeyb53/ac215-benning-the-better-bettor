import { NavLink, Outlet } from "react-router";
import { Logo } from "./Brand";
import { ThemeToggle } from "./ThemeToggle";
import { useSlip } from "../useSlip";
import { SubscriberAccount } from "./SubscriberAccount";

const tab = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-3.5 py-2 text-[15px] no-underline ${
    isActive ? "bg-crimson-tint font-semibold text-crimson" : "font-medium text-muted hover:text-ink"}`;

export function Layout() {
  const { gameIds } = useSlip();
  return (
    <div className="min-h-screen">
      <header className="border-b border-line bg-card">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-4 px-6 py-3.5">
          <NavLink to="/" className="flex items-center gap-2.5 text-ink no-underline">
            <Logo />
            <span className="text-lg font-bold">Better Bettor</span>
          </NavLink>
          <nav aria-label="Main" className="flex flex-wrap gap-1">
            <NavLink to="/" end className={tab}>Gameintel</NavLink>
            <NavLink to="/playerintel" className={tab}>PlayerIntel</NavLink>
            <NavLink to="/gametime" className={tab}>Gametime</NavLink>
            <NavLink to="/gameplan" className={tab}>Gameplan</NavLink>
            <NavLink to="/gamehut" className={tab}>Gamehut</NavLink>
            <NavLink to="/track" className={tab}>Track record</NavLink>
          </nav>
          <div className="flex-1" />
          <SubscriberAccount />
          <ThemeToggle />
          <NavLink to="/slip" className="flex items-center gap-2 rounded-full bg-ink px-4 py-2.5 text-[15px] font-semibold text-cream no-underline">
            Bet slip
            <span className="rounded-full bg-card px-2 text-[13px] text-ink">{gameIds.length}</span>
          </NavLink>
        </div>
      </header>
      <main className="mx-auto flex max-w-7xl flex-col gap-6 p-6">
        <Outlet />
      </main>
      <footer className="pb-8 text-center text-[13px] text-muted">
        <p>AC215 · Harvard · Educational class project, not betting or financial advice.</p>
        <p>Subscriber tools provide paper analysis only; no wagers are placed.</p>
      </footer>
    </div>
  );
}

export function ComingSoon({ title }: { title: string }) {
  return (
    <section className="rounded-2xl border border-line bg-card p-8">
      <h1 className="m-0 text-2xl font-bold">{title}</h1>
      <p className="mt-2 text-muted">This screen is next on the list.</p>
    </section>
  );
}
