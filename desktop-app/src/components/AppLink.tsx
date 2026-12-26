import type { AnchorHTMLAttributes } from "react";

/** A plain link (full page load). See lib/nav.ts for why this replaces next/link. */
export default function AppLink(props: AnchorHTMLAttributes<HTMLAnchorElement>) {
  return <a {...props} />;
}
