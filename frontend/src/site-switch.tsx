"use client";

import Link from "next/link";
import { createContext, useContext, useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const DURATION = 240;
const EASING = "cubic-bezier(.215,.61,.355,1)";

interface Slide {
  from: number;
  to: number;
  started: number;
}

const SwitchMotion = createContext<RefObject<Slide | null> | null>(null);

export function SwitchMotionProvider({ children }: { children: ReactNode }) {
  const motion = useRef<Slide | null>(null);
  return <SwitchMotion.Provider value={motion}>{children}</SwitchMotion.Provider>;
}

function translate(position: number) {
  return `translateX(${position * 100}%)`;
}

interface ViewLink {
  href: string;
  label: string;
  active: boolean;
}

export function SiteSwitch({ links, sidebar }: { links: ViewLink[]; sidebar?: boolean }) {
  const motion = useContext(SwitchMotion);
  const indicator = useRef<HTMLSpanElement>(null);
  const selected = links.findIndex(({ active }) => active);

  useLayoutEffect(() => {
    if (!motion || !indicator.current) return;
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const now = performance.now();
    const previous = motion.current;
    if (!previous || preference.matches) {
      motion.current = { from: selected, to: selected, started: now };
      return;
    }

    // A route can remount the header while the pill is in motion, including during Workspace loading.
    const progress = Math.min(1, (now - previous.started) / DURATION);
    if (previous.to !== selected) {
      const position = previous.from + (previous.to - previous.from) * (1 - (1 - progress) ** 3);
      motion.current = { from: position, to: selected, started: now };
    }
    const slide = motion.current;
    if (!slide || slide.from === slide.to || now - slide.started >= DURATION) return;

    const animation = indicator.current.animate(
      [{ transform: translate(slide.from) }, { transform: translate(slide.to) }],
      { duration: DURATION, easing: EASING },
    );
    animation.currentTime = now - slide.started;

    function finishOnReduce() {
      if (!preference.matches || !motion) return;
      animation.cancel();
      motion.current = { from: selected, to: selected, started: performance.now() };
    }

    preference.addEventListener("change", finishOnReduce);
    return () => {
      animation.cancel();
      preference.removeEventListener("change", finishOnReduce);
    };
  }, [motion, selected]);

  return (
    <nav aria-label="Main navigation"
      className={cn("isolate w-[min(12.75rem,calc(100vw-6rem))] rounded-full bg-muted p-1 sm:w-[17rem] lg:motion-safe:transition-transform lg:motion-safe:duration-200",
        sidebar && "lg:translate-x-28")}>
      <div className="relative grid grid-cols-3">
        <span ref={indicator} aria-hidden="true" data-slot="view-indicator"
          className="pointer-events-none absolute inset-y-0 left-0 w-1/3 rounded-full bg-primary forced-colors:hidden"
          style={{ transform: translate(selected) }} />
        {links.map(({ href, label, active }) => (
          <Button key={label} asChild variant="ghost" size="sm"
            className="group h-9 min-w-0 rounded-full px-0 text-[0.6875rem] hover:bg-transparent motion-reduce:transition-none sm:h-8 sm:text-sm forced-colors:aria-[current=page]:border">
            <Link href={href} aria-current={active ? "page" : undefined}>
              <span className="text-white opacity-75 mix-blend-difference group-aria-[current=page]:opacity-100 forced-colors:text-[LinkText] forced-colors:mix-blend-normal">
                {label}
              </span>
            </Link>
          </Button>
        ))}
      </div>
    </nav>
  );
}
