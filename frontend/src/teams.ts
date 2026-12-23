/** Team identity. Matches backend/app/cricket/teams.py. Colours pass 4.5:1 with white text. */
export const TEAMS: Record<string, { code: string; color: string }> = {
  Tigers: { code: "TIG", color: "#C2410C" },
  Kites: { code: "KIT", color: "#1D4ED8" },
  Rhinos: { code: "RHI", color: "#475569" },
  Comets: { code: "COM", color: "#0E7490" },
};

export function team(name: string | undefined) {
  return (name && TEAMS[name]) || { code: (name ?? "").slice(0, 3).toUpperCase(), color: "#475569" };
}
