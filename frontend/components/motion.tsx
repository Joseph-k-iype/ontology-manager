"use client";

import { motion, type HTMLMotionProps, type Variants } from "framer-motion";
import type { ComponentPropsWithoutRef, ReactNode } from "react";

/**
 * Shared motion primitives.
 *
 * Defaults match the editorial aesthetic: slow, considered, never
 * cartoonish. Prefers-reduced-motion is honored automatically by
 * framer-motion's `useReducedMotion` integration for layout reveals.
 */

export const staggerContainer: Variants = {
  hidden: { opacity: 1 },
  visible: {
    opacity: 1,
    transition: {
      staggerChildren: 0.08,
      delayChildren: 0.05,
    },
  },
};

export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 14 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.7, ease: [0.2, 0.8, 0.2, 1] },
  },
};

export const fadeIn: Variants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { duration: 0.9, ease: "easeOut" },
  },
};

export const ruleGrow: Variants = {
  hidden: { scaleX: 0 },
  visible: {
    scaleX: 1,
    transition: { duration: 0.9, ease: [0.2, 0.8, 0.2, 1] },
  },
};

type SectionProps = HTMLMotionProps<"section"> & { children: ReactNode };

export function Reveal({ children, ...rest }: SectionProps) {
  return (
    <motion.section
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: "0px 0px -10% 0px" }}
      variants={staggerContainer}
      {...rest}
    >
      {children}
    </motion.section>
  );
}

type DivProps = ComponentPropsWithoutRef<typeof motion.div>;

export function FadeUp({ children, ...rest }: DivProps) {
  return (
    <motion.div variants={fadeUp} {...rest}>
      {children}
    </motion.div>
  );
}

export function FadeIn({ children, ...rest }: DivProps) {
  return (
    <motion.div variants={fadeIn} {...rest}>
      {children}
    </motion.div>
  );
}

export function Rule({ className = "" }: { className?: string }) {
  return (
    <motion.div
      variants={ruleGrow}
      style={{ transformOrigin: "left" }}
      className={`h-px bg-ember ${className}`}
    />
  );
}
