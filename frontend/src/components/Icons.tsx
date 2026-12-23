/** One icon set: 24px grid, 1.75 stroke, round joins. Decorative unless labelled by the parent. */
type P = { size?: number; className?: string };

function Svg({ size = 20, className, children }: P & { children: React.ReactNode }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className={className}>
      {children}
    </svg>
  );
}

export const IconMore = (p: P) => <Svg {...p}><circle cx="5" cy="12" r="1.2" fill="currentColor" /><circle cx="12" cy="12" r="1.2" fill="currentColor" /><circle cx="19" cy="12" r="1.2" fill="currentColor" /></Svg>;
export const IconSend = (p: P) => <Svg {...p}><path d="M4 12l16-8-6 16-2.5-6.5L4 12z" /></Svg>;
export const IconMic = (p: P) => <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" /></Svg>;
export const IconCheck = (p: P) => <Svg {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></Svg>;
export const IconClose = (p: P) => <Svg {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>;
export const IconData = (p: P) => <Svg {...p}><ellipse cx="12" cy="6" rx="7" ry="2.5" /><path d="M5 6v12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V6M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5" /></Svg>;
export const IconSpeaker = (p: P) => <Svg {...p}><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z" /><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11" /></Svg>;
export const IconPulse = (p: P) => <Svg {...p}><path d="M3 12h4l2.5-6 5 12 2.5-6h4" /></Svg>;

/** The Krikbuzz mark: a cricket ball, seam and stitching. */
export function BallMark({ size = 22 }: { size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 32 32">
      <circle cx="16" cy="16" r="14" fill="#D62839" />
      <path d="M7.5 6.5c5 4.5 5 14.5 0 19M24.5 6.5c-5 4.5-5 14.5 0 19" fill="none" stroke="#FFFFFF" strokeWidth="1.6" strokeLinecap="round" />
      <path d="M9.6 9.5l1.6-.6M10.9 13l1.7-.3M11.3 16.7h1.7M10.9 20.4l1.7.3M9.6 23.9l1.6.6M22.4 9.5l-1.6-.6M21.1 13l-1.7-.3M20.7 16.7h-1.7M21.1 20.4l-1.7.3M22.4 23.9l-1.6.6"
            stroke="#FFFFFF" strokeWidth="1.1" strokeLinecap="round" opacity="0.85" />
    </svg>
  );
}
