// The visual heart of Voice Mode -- a pure, state-driven orb. No canvas,
// no WebGL, no JS animation loop: every motion is a CSS @keyframes rule
// (see App.css's "Voice Orb" section) selected by className, so this
// component only ever decides *which* class to render.
//
// `state` is one of voice/controller.js's VoiceState values. `energy`
// (0..1, optional) is the live mic RMS level while the user is
// speaking -- it nudges the orb's scale via a CSS custom property so it
// visibly responds to real volume, not a fake animation.

export default function VoiceOrb({ state, energy = 0 }) {
  const variant = String(state || "idle").toLowerCase().replace(/_/g, "-");
  const clampedEnergy = Math.max(0, Math.min(1, energy || 0));

  return (
    <div
      className={`voice-orb voice-orb-${variant}`}
      style={{ "--gf-energy": clampedEnergy }}
      aria-hidden="true"
    >
      <span className="voice-orb-halo" />
      <span className="voice-orb-ring voice-orb-ring-1" />
      <span className="voice-orb-ring voice-orb-ring-2" />
      <span className="voice-orb-core" />
    </div>
  );
}
