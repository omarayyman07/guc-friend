// The light behind the glass. Glass only reads as glass when something is
// moving behind it, so this is the one bold element of the design -- and
// it carries meaning: three soft lights drift slowly while idle, and when
// GUC Friend is working on an answer they gather and brighten under the
// conversation (--gather, 0..1, tweened by GSAP and read by the CSS).
// Under reduced motion the drift is off and the state change is instant.

import { useRef } from "react";
import { gsap, prefersReducedMotion, useGSAP } from "../motion";

export default function LightField({ busy = false }) {
  const rootRef = useRef(null);

  useGSAP(
    () => {
      const mm = gsap.matchMedia();

      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.utils.toArray(".light", rootRef.current).forEach((light, index) => {
          gsap.to(light, {
            xPercent: "random(-14, 14)",
            yPercent: "random(-12, 12)",
            scale: "random(0.92, 1.08)",
            duration: "random(16, 24)",
            ease: "sine.inOut",
            repeat: -1,
            yoyo: true,
            repeatRefresh: true,
            delay: -index * 4,
          });
        });
      });

      return () => mm.revert();
    },
    { scope: rootRef }
  );

  useGSAP(
    () => {
      gsap.to(rootRef.current, {
        "--gather": busy ? 1 : 0,
        duration: prefersReducedMotion() ? 0 : busy ? 1.1 : 1.8,
        ease: "power2.inOut",
        overwrite: true,
      });
    },
    { dependencies: [busy], scope: rootRef }
  );

  return (
    <div className="light-field" ref={rootRef} aria-hidden="true">
      <span className="light light-lagoon" />
      <span className="light light-lilac" />
      <span className="light light-apricot" />
      <span className="light-grain" />
    </div>
  );
}
