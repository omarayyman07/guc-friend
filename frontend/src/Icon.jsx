// A small, coherent inline-SVG icon set -- no icon-library dependency.
// Every icon shares a 24x24 viewBox and a 2px stroke so they read as one
// consistent system. Purely presentational: swap-in replacements for a
// few of the plain-glyph buttons (send/stop/close/copy/regenerate) --
// none of them carry their own aria-label, the parent button still does.

const base = {
  width: "1em",
  height: "1em",
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": "true",
  focusable: "false",
};

export function SendIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M12 19V5" />
      <path d="M5.5 11.5 12 5l6.5 6.5" />
    </svg>
  );
}

export function StopIcon(props) {
  return (
    <svg {...base} fill="currentColor" stroke="none" {...props}>
      <rect x="6" y="6" width="12" height="12" rx="2.5" />
    </svg>
  );
}

export function CloseIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M6 6l12 12" />
      <path d="M18 6 6 18" />
    </svg>
  );
}

export function CopyIcon(props) {
  return (
    <svg {...base} {...props}>
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15V6a2 2 0 0 1 2-2h9" />
    </svg>
  );
}

export function RefreshIcon(props) {
  return (
    <svg {...base} {...props}>
      <path d="M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3" />
      <path d="M18 4v3.5h-3.5" />
      <path d="M6 20v-3.5h3.5" />
    </svg>
  );
}

// The GUC Friend mark: an open ring ("G") with a bar closing it, drawn
// entirely in SVG -- an original mark, not a font glyph or a third-party
// logo. Used in the header, the auth screen, Voice Mode, and (exported
// standalone as a data URI) the favicon.
export function BrandMark({ className, size = "1em" }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 40 40"
      fill="none"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <circle
        cx="20"
        cy="20"
        r="13.5"
        stroke="currentColor"
        strokeWidth="5"
        strokeLinecap="round"
        strokeDasharray="72 100"
        transform="rotate(-38 20 20)"
      />
      <rect x="20.5" y="17.5" width="10.5" height="5" rx="2.5" fill="currentColor" />
    </svg>
  );
}
