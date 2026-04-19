import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function localName(iri: string): string {
  if (!iri) return "";
  if (iri.includes("#")) return iri.split("#").pop() || iri;
  const parts = iri.split("/");
  return parts[parts.length - 1] || iri;
}
