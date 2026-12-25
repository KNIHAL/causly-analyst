'use client';

import { useEffect, useRef, useState } from 'react';

const QUESTION = 'Why did repeat orders drop last quarter?';
const LOOP_PAUSE_MS = 5500;

type Step = { kind: string; text: string; code?: boolean; finding?: boolean; delay: number };

const STEPS: Step[] = [
  { kind: 'hypothesis', text: 'Late deliveries made customers stop reordering.', delay: 900 },
  { kind: 'query', text: 'orders joined with delivery dates', code: true, delay: 900 },
  { kind: 'result', text: 'Arrived 5+ days late: 9% ordered again. On time: 21%.', delay: 1000 },
  { kind: 'test', text: 'Does it hold within each product category?', delay: 900 },
  { kind: 'result', text: 'Yes, in every category with enough orders.', delay: 900 },
  {
    kind: 'finding',
    text: 'Late delivery goes with a 12 point lower repeat rate. An association, not proof of cause.',
    finding: true,
    delay: 900,
  },
  { kind: 'artifact', text: 'Chart saved: repeat rate by delivery delay.', delay: 600 },
];

/**
 * An example investigation that plays on a loop. The text is in the server-rendered HTML; on the
 * client it types the question, reveals the steps one by one, pauses, and starts over. With
 * reduced motion it just shows everything and stays still.
 */
export function InvestigationDemo() {
  const [ready, setReady] = useState(false);
  const [typed, setTyped] = useState(QUESTION);
  const [visible, setVisible] = useState(STEPS.length);
  const [done, setDone] = useState(false);
  const [run, setRun] = useState(0);
  const timers = useRef<number[]>([]);

  useEffect(() => {
    const later = (fn: () => void, ms: number) => {
      timers.current.push(window.setTimeout(fn, ms));
    };
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const reveal = (n: number) => {
      if (n >= STEPS.length) {
        setDone(true);
        later(() => setRun((r) => r + 1), LOOP_PAUSE_MS);
        return;
      }
      setVisible(n + 1);
      later(() => reveal(n + 1), STEPS[n].delay);
    };

    const type = (i: number) => {
      setTyped(QUESTION.slice(0, i));
      if (i < QUESTION.length) later(() => type(i + 1), 28);
      else later(() => reveal(0), 500);
    };

    later(() => {
      if (reduce) {
        setTyped(QUESTION);
        setVisible(STEPS.length);
        setDone(true);
      } else {
        setTyped('');
        setVisible(0);
        setDone(false);
        later(() => type(1), 300);
      }
      setReady(true);
    }, 0);

    const pending = timers.current;
    return () => {
      pending.forEach((t) => window.clearTimeout(t));
      timers.current = [];
    };
  }, [run]);

  const progress = ready ? Math.round((visible / STEPS.length) * 100) : 100;

  return (
    <div className="relative">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -inset-6 -z-10 rounded-[2rem] bg-[radial-gradient(60%_60%_at_50%_40%,color-mix(in_oklab,var(--color-fd-primary)_22%,transparent),transparent)] blur-2xl"
      />
      <div
        aria-label="Example investigation"
        role="group"
        className="overflow-hidden rounded-lg border border-fd-border bg-elevated shadow-[0_24px_60px_-24px_rgba(0,0,0,0.55)]"
      >
        <div className="flex items-center gap-3 border-b border-fd-border bg-fd-muted/60 px-4 py-2.5">
          <span aria-hidden="true" className="flex gap-1.5">
            <i className="size-2.5 rounded-full bg-fd-border" />
            <i className="size-2.5 rounded-full bg-fd-border" />
            <i className="size-2.5 rounded-full bg-fd-border" />
          </span>
          <span className="font-mono text-[0.75rem] text-subtle">Causly Analyst</span>
          <span className="ml-auto inline-flex items-center gap-1.5 font-mono text-[0.72rem] text-subtle">
            <i
              aria-hidden="true"
              className={`size-1.5 rounded-full ${
                done ? 'bg-emerald-500' : 'animate-[pulse-dot_1.2s_ease-in-out_infinite] bg-fd-primary'
              } motion-reduce:animate-none`}
            />
            {done ? 'finding ready' : 'investigating'}
          </span>
        </div>
        <div className="h-px bg-fd-border">
          <div
            aria-hidden="true"
            className="h-px bg-fd-primary transition-[width] duration-500 motion-reduce:transition-none"
            style={{ width: `${progress}%` }}
          />
        </div>
        <div className="px-4 pb-3 pt-4 sm:px-5 sm:pb-4 sm:pt-5">
          <p className="mb-0.5 text-sm text-subtle">Question</p>
          <p className="mb-3 min-h-[2.4em] font-display text-[1.45rem] leading-tight sm:text-[1.55rem]">
            <span className={ready ? undefined : 'invisible'}>{typed}</span>
            {!done && (
              <span
                aria-hidden="true"
                className="ml-0.5 inline-block h-[1em] w-0.5 animate-[caret-blink_1s_steps(1)_infinite] bg-fd-primary align-text-bottom motion-reduce:animate-none"
              />
            )}
          </p>
          <ul className="m-0 min-h-[17.5rem] list-none p-0 text-[0.82rem] leading-relaxed">
            {STEPS.map((s, i) => {
              const shown = ready && i < visible;
              return (
                <li
                  key={i}
                  className={`grid grid-cols-[5.4rem_minmax(0,1fr)] gap-2.5 border-t border-fd-border/60 py-[7px] transition duration-300 motion-reduce:transition-none sm:grid-cols-[6rem_minmax(0,1fr)] sm:gap-3 ${
                    shown ? 'translate-y-0 opacity-100' : 'translate-y-1.5 opacity-0'
                  } ${s.finding ? 'rounded bg-fd-primary/10' : ''}`}
                >
                  <b
                    className={`font-mono font-medium ${s.finding ? 'pl-2 text-accent-text' : 'text-subtle'}`}
                  >
                    {s.kind}
                  </b>
                  <span
                    className={`${s.code ? 'font-mono' : ''} ${s.finding ? 'pr-2 font-medium text-accent-text' : ''}`}
                  >
                    {s.text}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </div>
  );
}
