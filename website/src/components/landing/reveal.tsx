'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';

/**
 * Fades a block in as it scrolls into view. The block is fully visible in the server HTML and
 * without JavaScript; only blocks that start below the fold are hidden and then revealed.
 * Reduced motion: nothing is hidden.
 */
export function Reveal({ children, className = '' }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    if (el.getBoundingClientRect().top < window.innerHeight * 0.9) return;
    const arm = window.setTimeout(() => setHidden(true), 0);
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setHidden(false);
          io.disconnect();
        }
      },
      { rootMargin: '0px 0px -10% 0px' },
    );
    io.observe(el);
    return () => {
      window.clearTimeout(arm);
      io.disconnect();
    };
  }, []);

  return (
    <div
      ref={ref}
      className={`transition duration-700 ease-out motion-reduce:transition-none ${
        hidden ? 'translate-y-5 opacity-0' : 'translate-y-0 opacity-100'
      } ${className}`}
    >
      {children}
    </div>
  );
}
