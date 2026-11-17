// Shared motion setup: GSAP (+ the React hook and SplitText), and a Lenis
// smooth-scroll hook driven by GSAP's ticker so the app runs one animation
// loop, not two. Everything here respects prefers-reduced-motion.

import { useEffect, useRef } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";
import { SplitText } from "gsap/SplitText";
import Lenis from "lenis";
import "lenis/dist/lenis.css";

gsap.registerPlugin(useGSAP, SplitText);

export { gsap, useGSAP, SplitText };

export function prefersReducedMotion() {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

// Smooth wheel scrolling inside one scroll container (the chat), not the
// window. Touch keeps native scrolling (Lenis' default). Lenis itself
// turns smoothing off under reduced motion. Skipped where the browser
// lacks ResizeObserver (jsdom), which Lenis needs to track content size.
export function useLenis(wrapperRef, contentRef, enabled) {
  const lenisRef = useRef(null);

  useEffect(() => {
    const wrapper = wrapperRef.current;
    const content = contentRef.current;

    if (!enabled || !wrapper || !content || typeof ResizeObserver === "undefined") {
      return undefined;
    }

    const lenis = new Lenis({ wrapper, content, lerp: 0.12, smoothWheel: true });
    const tick = (time) => lenis.raf(time * 1000);

    gsap.ticker.add(tick);
    gsap.ticker.lagSmoothing(0);
    lenisRef.current = lenis;

    return () => {
      gsap.ticker.remove(tick);
      lenis.destroy();
      lenisRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  return lenisRef;
}
