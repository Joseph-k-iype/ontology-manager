"use client";

import type { Route } from "next";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { use } from "react";

export default function OntologyLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const pathname = usePathname();

  const tabs: { href: Route; label: string }[] = [
    { href: `/ontologies/${slug}/canvas` as Route, label: "Canvas" },
    { href: `/ontologies/${slug}/classes` as Route, label: "Classes" },
    { href: `/ontologies/${slug}/individuals` as Route, label: "Individuals" },
    { href: `/ontologies/${slug}/shapes` as Route, label: "Shapes" },
    { href: `/ontologies/${slug}/versions` as Route, label: "Versions" },
    { href: `/ontologies/${slug}/activities` as Route, label: "Activities" },
  ];

  return (
    <div className="flex flex-col gap-6">
      <nav className="flex gap-1 border-b">
        {tabs.map((t) => {
          const active = pathname === t.href;
          return (
            <Link
              key={t.href}
              href={t.href}
              className={`rounded-t-md px-3 py-2 text-sm ${
                active
                  ? "border-b-2 border-primary font-medium text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {t.label}
            </Link>
          );
        })}
      </nav>
      {children}
    </div>
  );
}
