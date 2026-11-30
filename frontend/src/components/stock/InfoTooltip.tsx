"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Info } from "lucide-react";

interface InfoTooltipProps {
  text: string;
  example?: string;
}

interface TooltipCoords {
  left: number;
  top?: number;
  bottom?: number;
  width: number;
}

function splitTextAndExample(text: string, explicitExample?: string): {
  description: string;
  exampleText: string | null;
} {
  if (explicitExample && explicitExample.trim()) {
    return { description: text.trim(), exampleText: explicitExample.trim() };
  }
  const idx = text.indexOf("💡");
  if (idx >= 0) {
    const desc = text.slice(0, idx).trim();
    const ex = text.slice(idx).replace(/^💡\s*/, "").trim();
    return { description: desc, exampleText: ex || null };
  }
  return { description: text.trim(), exampleText: null };
}

export function InfoTooltip({ text, example }: InfoTooltipProps) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<TooltipCoords | null>(null);
  const btnRef = useRef<HTMLButtonElement | null>(null);

  const computeCoords = useCallback(() => {
    const el = btnRef.current;
    if (!el || typeof window === "undefined") return;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const margin = 12;
    const width = Math.min(360, Math.max(240, vw - margin * 2));
    const centeredLeft = rect.left + rect.width / 2 - width / 2;
    const left = Math.max(margin, Math.min(vw - width - margin, centeredLeft));

    // Place above the button if there is comfortable vertical room; otherwise flip below
    if (rect.top >= 210) {
      setCoords({ left, bottom: vh - rect.top + 8, width });
    } else {
      setCoords({ left, top: rect.bottom + 8, width });
    }
  }, []);

  const handleOpen = useCallback(() => {
    computeCoords();
    setOpen(true);
  }, [computeCoords]);

  useEffect(() => {
    if (!open) return;
    const onScrollOrResize = () => computeCoords();
    const onDocClick = (e: MouseEvent) => {
      if (btnRef.current && !btnRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    document.addEventListener("click", onDocClick);
    return () => {
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
      document.removeEventListener("click", onDocClick);
    };
  }, [open, computeCoords]);

  const { description, exampleText } = splitTextAndExample(text, example);

  return (
    <span
      className="relative inline-flex items-center"
      onMouseEnter={handleOpen}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        ref={btnRef}
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          if (open) {
            setOpen(false);
          } else {
            handleOpen();
          }
        }}
        onFocus={handleOpen}
        onBlur={() => setOpen(false)}
        aria-label={description || text}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600 dark:hover:bg-slate-800 dark:hover:text-slate-200 cursor-pointer"
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {open &&
        coords &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            role="tooltip"
            style={{
              position: "fixed",
              left: `${coords.left}px`,
              top: coords.top !== undefined ? `${coords.top}px` : undefined,
              bottom: coords.bottom !== undefined ? `${coords.bottom}px` : undefined,
              width: `${coords.width}px`,
              zIndex: 9999,
            }}
            className="pointer-events-none rounded-xl border border-slate-700/80 bg-slate-900/95 p-3 text-left text-xs font-normal leading-relaxed text-slate-100 shadow-2xl backdrop-blur-xs dark:border-slate-600 dark:bg-slate-800/95"
          >
            {description && <p className="text-slate-100">{description}</p>}
            {exampleText && (
              <div className="mt-2 rounded-r-lg border-l-2 border-amber-400 bg-slate-800/90 px-2.5 py-2 text-[11.5px] leading-relaxed text-amber-50/95 dark:bg-slate-900/85">
                <span className="mr-1" aria-hidden="true">
                  💡
                </span>
                <span>{exampleText}</span>
              </div>
            )}
          </div>,
          document.body
        )}
    </span>
  );
}
