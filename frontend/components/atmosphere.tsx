"use client";

import { useEffect, useRef } from "react";
import gsap from "gsap";

/**
 * Atmospheric backdrop — layered gradient blobs + film grain.
 *
 * Fixed-position, behind-everything canvas. GSAP drifts three radial
 * gradients across the viewport on a long loop so the background is
 * never dead. Respects prefers-reduced-motion.
 */
export function Atmosphere() {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    if (reduced) return;

    const blobs = el.querySelectorAll<HTMLDivElement>("[data-blob]");
    const ctx = gsap.context(() => {
      blobs.forEach((blob, i) => {
        const seed = i + 1;
        gsap.to(blob, {
          xPercent: `+=${20 * seed}`,
          yPercent: `-=${14 * seed}`,
          duration: 28 + seed * 6,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
        });
        gsap.to(blob, {
          scale: 1 + 0.08 * seed,
          duration: 18 + seed * 4,
          ease: "sine.inOut",
          repeat: -1,
          yoyo: true,
          delay: seed * 0.5,
        });
      });
    }, el);

    return () => ctx.revert();
  }, []);

  return (
    <div
      ref={ref}
      aria-hidden
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden"
    >
      <div
        data-blob
        className="absolute -left-[20%] top-[-10%] h-[60vmax] w-[60vmax] rounded-full"
        style={{
          background:
            "radial-gradient(circle at 30% 30%, hsl(14 72% 38% / 0.18), transparent 65%)",
          filter: "blur(60px)",
        }}
      />
      <div
        data-blob
        className="absolute right-[-15%] top-[10%] h-[55vmax] w-[55vmax] rounded-full"
        style={{
          background:
            "radial-gradient(circle at 60% 40%, hsl(38 82% 52% / 0.14), transparent 70%)",
          filter: "blur(70px)",
        }}
      />
      <div
        data-blob
        className="absolute left-[30%] top-[55%] h-[50vmax] w-[50vmax] rounded-full"
        style={{
          background:
            "radial-gradient(circle at 40% 60%, hsl(150 28% 32% / 0.12), transparent 70%)",
          filter: "blur(80px)",
        }}
      />
      <div
        aria-hidden
        className="absolute inset-0 opacity-[0.035] mix-blend-multiply"
        style={{
          backgroundImage:
            "url(\"data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/></filter><rect width='100%' height='100%' filter='url(%23n)' opacity='0.8'/></svg>\")",
        }}
      />
    </div>
  );
}
