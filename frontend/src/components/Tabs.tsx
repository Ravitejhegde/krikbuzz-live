import { useEffect, useRef } from "react";

export type TabDef<T extends string> = { id: T; label: string; badge?: string };

/**
 * Underline tabs with the ARIA tabs pattern: one tab stop, arrow keys move,
 * Home/End jump. Panels are labelled by their tab (see tabPanelProps).
 */
export function Tabs<T extends string>({ tabs, value, onChange, label, idBase, variant = "light" }: {
  tabs: TabDef<T>[]; value: T; onChange: (id: T) => void; label: string; idBase: string; variant?: "light" | "dark";
}) {
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Keep the chosen tab in view when the strip scrolls on narrow phones.
    list.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [value]);

  const onKey = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === value);
    let next = -1;
    if (e.key === "ArrowRight") next = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    onChange(tabs[next].id);
    list.current?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus();
  };

  return (
    <div className={`tabs tabs-${variant}`} role="tablist" aria-label={label} ref={list} onKeyDown={onKey}>
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" id={`${idBase}-tab-${t.id}`} aria-controls={`${idBase}-panel-${t.id}`}
                aria-selected={t.id === value} tabIndex={t.id === value ? 0 : -1} onClick={() => onChange(t.id)}>
          {t.label}
          {t.badge && <span className="tab-badge"><span className="sr-only">, </span>{t.badge}<span className="sr-only"> new</span></span>}
        </button>
      ))}
    </div>
  );
}

export const tabPanelProps = (idBase: string, id: string) => ({
  role: "tabpanel" as const,
  id: `${idBase}-panel-${id}`,
  "aria-labelledby": `${idBase}-tab-${id}`,
});
