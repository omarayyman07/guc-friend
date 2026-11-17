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

// The GUC Friend mark: a lagoon-tinted liquid-glass "G" in a glass ring,
// made in React Bits' Shape Magic (Emblem mark, Glass material, Unbounded
// 800, tint #4fc3dc) and exported as a 512px transparent PNG in
// public/brand/. Used in the header, the auth screen and Voice Mode, where
// .brand-icon puts it on a deep lagoon disc so the clear glass reads on
// both light and dark backgrounds. Decorative: the app name sits beside it.
const BRAND_MARK_SRC = `${import.meta.env.BASE_URL}brand/guc-friend-mark.png`;

export function BrandMark({ className, size = "100%" }) {
  return (
    <img
      src={BRAND_MARK_SRC}
      width={size}
      height={size}
      className={className}
      alt=""
      aria-hidden="true"
      decoding="async"
      draggable="false"
    />
  );
}
