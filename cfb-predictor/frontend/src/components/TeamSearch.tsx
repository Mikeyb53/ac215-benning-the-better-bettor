export function TeamSearch({ value, onChange, disabled = false, label = "Find a team" }: {
  value: string; onChange: (value: string) => void; disabled?: boolean; label?: string;
}) {
  return <label className="relative block w-full sm:w-56">
    <span className="sr-only">{label}</span>
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted">
      <circle cx="11" cy="11" r="7" /><path d="m16 16 4 4" />
    </svg>
    <input type="search" className="w-full rounded-lg border border-field bg-card py-2 pl-9 pr-3 text-sm text-ink"
      placeholder="Find a team" aria-label={label} value={value} maxLength={100} disabled={disabled}
      onChange={(event) => onChange(event.target.value)} />
  </label>;
}
