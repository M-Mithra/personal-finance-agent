import type { ReactNode, SVGProps } from "react";
import type { ResponseStatus, Trust } from "../types";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 16, children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>
      {children}
    </svg>
  );
}

export const Icon = {
  Shield: (p: IconProps) => <Svg {...p}><path d="M12 3l8 3.5v5.5c0 4.8-3.3 8.6-8 10-4.7-1.4-8-5.2-8-10V6.5z" /><path d="M8.5 12.2l2.4 2.4 4.6-4.8" /></Svg>,
  Check: (p: IconProps) => <Svg {...p}><path d="M5 12.5l4.2 4.2L19 7" /></Svg>,
  X: (p: IconProps) => <Svg {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>,
  Alert: (p: IconProps) => <Svg {...p}><path d="M12 3.5L22 20.5H2z" /><path d="M12 10v4.5M12 17.5v.01" /></Svg>,
  Help: (p: IconProps) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M9.5 9.5a2.5 2.5 0 015 .5c0 1.7-2.5 2-2.5 3.5M12 17v.01" /></Svg>,
  Ban: (p: IconProps) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M5.6 5.6l12.8 12.8" /></Svg>,
  Upload: (p: IconProps) => <Svg {...p}><path d="M12 15V4M7.5 8.5L12 4l4.5 4.5" /><path d="M4 15v3a2 2 0 002 2h12a2 2 0 002-2v-3" /></Svg>,
  File: (p: IconProps) => <Svg {...p}><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z" /><path d="M14 3v5h5" /></Svg>,
  Lock: (p: IconProps) => <Svg {...p}><rect x="5" y="11" width="14" height="10" rx="2" /><path d="M8 11V8a4 4 0 018 0v3" /></Svg>,
  Cloud: (p: IconProps) => <Svg {...p}><path d="M7 18.5a4.5 4.5 0 01-.6-8.96A6 6 0 0118 8.8a4.9 4.9 0 01-.6 9.7z" /></Svg>,
  Swap: (p: IconProps) => <Svg {...p}><path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4" /></Svg>,
  Send: (p: IconProps) => <Svg {...p}><path d="M5 12h13M13 6l6 6-6 6" /></Svg>,
  Sun: (p: IconProps) => <Svg {...p}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></Svg>,
  Moon: (p: IconProps) => <Svg {...p}><path d="M20 14.5A8 8 0 019.5 4a8 8 0 1010.5 10.5z" /></Svg>,
  Monitor: (p: IconProps) => <Svg {...p}><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></Svg>,
  Chevron: (p: IconProps) => <Svg {...p}><path d="M9 6l6 6-6 6" /></Svg>,
  ArrowUp: (p: IconProps) => <Svg {...p}><path d="M12 19V5M6 11l6-6 6 6" /></Svg>,
  ArrowDown: (p: IconProps) => <Svg {...p}><path d="M12 5v14M6 13l6 6 6-6" /></Svg>,
  Spark: (p: IconProps) => <Svg {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6.3 6.3l2.5 2.5M15.2 15.2l2.5 2.5M6.3 17.7l2.5-2.5M15.2 8.8l2.5-2.5" /></Svg>,
  Sound: (p: IconProps) => <Svg {...p}><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z" /><path d="M15.5 9a4.2 4.2 0 010 6M18 6.5a7.8 7.8 0 010 11" /></Svg>,
  Stop: (p: IconProps) => <Svg {...p}><rect x="6.5" y="6.5" width="11" height="11" rx="1.5" /></Svg>,
  Table: (p: IconProps) => <Svg {...p}><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18M9 10v10" /></Svg>,
  Chart: (p: IconProps) => <Svg {...p}><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></Svg>,
};

export function Card({ title, subtitle, action, children, className = "", bodyClass = "card-body" }: {
  title?: ReactNode; subtitle?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; bodyClass?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || action) && (
        <header className="card-head">
          <div>
            {title && <h2 className="card-title">{title}</h2>}
            {subtitle && <p className="card-sub">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      <div className={bodyClass}>{children}</div>
    </section>
  );
}

/** Verification label for a tool result: never colour alone. */
export function TrustChip({ trust }: { trust: Trust }) {
  if (trust === "verified") {
    return <span className="chip chip-good" title="Independently recomputed and matched"><Icon.Shield size={13} />Verified</span>;
  }
  if (trust === "failed") {
    return <span className="chip chip-bad" title="Independent recomputation disagreed"><Icon.X size={13} />Check failed</span>;
  }
  return <span className="chip chip-warn" title="No independent check ran"><Icon.Alert size={13} />Unverified</span>;
}

const STATUS: Record<string, { label: string; tone: string; icon: (p: IconProps) => JSX.Element; hint: string }> = {
  verified: { label: "Verified answer", tone: "chip-good", icon: Icon.Shield, hint: "Every figure was recomputed independently and matched." },
  ambiguous: { label: "Needs detail", tone: "chip-warn", icon: Icon.Help, hint: "The question could mean more than one thing." },
  unsupported: { label: "Out of scope", tone: "chip-neutral", icon: Icon.Ban, hint: "Not something this agent answers." },
  failed_verification: { label: "Verification failed", tone: "chip-bad", icon: Icon.X, hint: "A figure didn't survive independent recomputation." },
  incomplete: { label: "Incomplete", tone: "chip-warn", icon: Icon.Alert, hint: "Not every step could finish." },
  error: { label: "Error", tone: "chip-bad", icon: Icon.Alert, hint: "Something went wrong." },
};

export function StatusBadge({ status }: { status: ResponseStatus }) {
  const meta = STATUS[status] ?? STATUS.error;
  const I = meta.icon;
  return <span className={`chip ${meta.tone}`} title={meta.hint}><I size={13} />{meta.label}</span>;
}

export function Segmented<T extends string | null>({ label, options, value, onChange, role = "tablist" }: {
  label: string;
  options: { value: T; label: string; disabled?: boolean; title?: string }[];
  value: T;
  onChange: (value: T) => void;
  role?: "tablist" | "group";
}) {
  return (
    <div className="segmented" role={role} aria-label={label}>
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button key={String(option.value)} type="button" disabled={option.disabled} title={option.title}
            role={role === "tablist" ? "tab" : undefined}
            aria-selected={role === "tablist" ? selected : undefined}
            aria-pressed={role === "group" ? selected : undefined}
            onClick={() => onChange(option.value)}>
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
