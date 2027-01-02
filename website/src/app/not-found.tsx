import type { Metadata } from 'next';
import Link from 'next/link';

export const metadata: Metadata = {
  title: 'Page not found',
  robots: { index: false },
};

export default function NotFound() {
  return (
    <main className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-24 text-center">
      <p className="font-mono text-sm text-fd-muted-foreground">404</p>
      <h1 className="font-[family-name:var(--font-instrument)] text-5xl">Page not found</h1>
      <p className="max-w-[40ch] text-fd-muted-foreground">
        The page may have moved, or the link is wrong.
      </p>
      <div className="flex gap-6 underline underline-offset-4">
        <Link href="/">Home</Link>
        <Link href="/docs">Docs</Link>
      </div>
    </main>
  );
}
