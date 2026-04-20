import type { Metadata, Route } from "next";
import { Fraunces, Instrument_Sans, JetBrains_Mono } from "next/font/google";
import Link from "next/link";

import { Providers } from "@/lib/query-client";
import { Atmosphere } from "@/components/atmosphere";
import { CommandK } from "@/lib/commandK";

import "./globals.css";

const display = Fraunces({
  subsets: ["latin"],
  variable: "--font-display",
  axes: ["opsz", "SOFT"],
  display: "swap",
});

const sans = Instrument_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Semantic Utility — an enterprise ontology manager",
  description:
    "A curated hub-and-spoke semantic layer on FalkorDB, governed by RDF/OWL/SKOS. Built for enterprise AI and digital-twin use cases.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`${display.variable} ${sans.variable} ${mono.variable}`}
    >
      <body className="relative min-h-screen overflow-x-hidden bg-parchment font-sans text-ink antialiased">
        <Atmosphere />
        <Providers>
          <CommandK />
          <header className="relative z-10 border-b border-ink/10 backdrop-blur-[2px]">
            <nav className="container flex h-16 items-center gap-8 text-sm">
              <Link
                href="/"
                className="flex items-baseline gap-2 font-display text-xl tracking-tight text-ink"
              >
                <span className="italic">Semantic</span>
                <span className="font-light text-ink/70">Utility</span>
              </Link>
              <div className="hidden items-center gap-6 md:flex">
                <NavLink href="/atlas">Atlas</NavLink>
                <NavLink href="/ontologies">Ontologies</NavLink>
                <NavLink href="/alignments">Alignments</NavLink>
                <NavLink href="/query">Query</NavLink>
                <NavLink href="/glossary">Glossary</NavLink>
                <NavLink href="/exec">Exec</NavLink>
                <NavLink href="/setup">Setup</NavLink>
              </div>
              <div className="ml-auto hidden items-center gap-4 font-mono text-[11px] uppercase tracking-[0.18em] text-ink/50 lg:flex">
                <span className="hidden xl:inline">
                  hub · spoke · FalkorDB · RDF/OWL/SKOS
                </span>
                <kbd className="rounded border border-ink/15 bg-parchment-deep/40 px-2 py-0.5 normal-case tracking-normal text-ink/60">
                  ⌘K
                </kbd>
              </div>
            </nav>
          </header>
          <main className="container relative z-10 py-12">{children}</main>
          <footer className="container relative z-10 border-t border-ink/10 py-8 text-xs text-ink/50">
            <div className="flex items-center justify-between">
              <span className="font-mono uppercase tracking-[0.18em]">
                v0.1 · MVP
              </span>
              <span className="font-display italic">
                The ontology is the interface.
              </span>
            </div>
          </footer>
        </Providers>
      </body>
    </html>
  );
}

function NavLink({
  href,
  children,
}: {
  href: Route;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={href}
      className="group relative text-ink/70 transition-colors hover:text-ink"
    >
      <span>{children}</span>
      <span className="absolute inset-x-0 -bottom-1 h-px scale-x-0 bg-ember transition-transform duration-300 group-hover:scale-x-100" />
    </Link>
  );
}
