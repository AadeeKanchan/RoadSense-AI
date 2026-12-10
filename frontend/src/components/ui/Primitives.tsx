import React from 'react';
import { AlertCircle, CheckCircle2, Info, Loader2 } from 'lucide-react';
import type { DamageStatus, SeverityLevel } from '../../types';

export function Card({
  children,
  className = '',
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] transition-colors duration-150 ${className}`}
    >
      {children}
    </div>
  );
}

export function Button({
  children,
  variant = 'primary',
  size = 'md',
  className = '',
  disabled,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'lg';
}) {
  const sizeClass =
    size === 'sm'
      ? 'px-3 py-1.5 text-xs rounded-lg'
      : size === 'lg'
        ? 'px-5 py-2.5 text-sm rounded-xl'
        : 'px-4 py-2 text-sm rounded-xl';

  const variantClass =
    variant === 'primary'
      ? 'bg-[var(--accent-bg)] text-[var(--accent-fg)] hover:opacity-90 font-medium'
      : variant === 'secondary'
        ? 'border border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:opacity-85 font-medium'
        : variant === 'danger'
          ? 'border border-red-500/30 bg-red-500/10 text-red-500 hover:bg-red-500/20 font-medium'
          : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)]';

  return (
    <button
      disabled={disabled}
      className={`inline-flex items-center justify-center gap-2 transition-all duration-150 cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${sizeClass} ${variantClass} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}

export function SeverityBadge({ severity }: { severity: SeverityLevel | string }) {
  const styles =
    severity === 'Critical'
      ? 'border-red-500/30 bg-red-500/10 text-red-500'
      : severity === 'High'
        ? 'border-red-500/20 bg-red-500/5 text-red-400'
        : severity === 'Moderate'
          ? 'border-amber-500/30 bg-amber-500/10 text-amber-500'
          : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]';

  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${styles}`}
    >
      {severity}
    </span>
  );
}

export function StatusBadge({ status }: { status: DamageStatus | string }) {
  const s = status || 'Unknown';
  let styles =
    'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]';
  if (
    s === 'Recurring' ||
    s === 'Rejected by Inspector' ||
    s === 'Potentially Unsuccessful' ||
    s === 'Failed' ||
    s === 'Overdue' ||
    s === 'Rework Required' ||
    s === 'Rejected'
  ) {
    styles = 'border-red-500/30 bg-red-500/10 text-red-500';
  } else if (
    s === 'Repair Initiated' ||
    s === 'Pending Review' ||
    s === 'Needs Manual Review' ||
    s === 'Inconclusive' ||
    s === 'Reported' ||
    s === 'Initiated' ||
    s === 'Processing' ||
    s === 'Queued' ||
    s === 'Uncertain' ||
    s === 'Due Soon' ||
    s === 'Awaiting Verification'
  ) {
    styles = 'border-amber-500/30 bg-amber-500/10 text-amber-500';
  } else if (
    s === 'Repaired' ||
    s === 'Monitoring' ||
    s === 'Verified by Inspector' ||
    s === 'Likely Improved' ||
    s === 'Completed' ||
    s === 'Confirmed' ||
    s === 'Automatically Accepted' ||
    s === 'Verified'
  ) {
    styles = 'border-emerald-500/30 bg-emerald-500/10 text-emerald-500';
  }
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${styles}`}
    >
      {s}
    </span>
  );
}

export function LoadingState({ label = 'Loading data...' }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-[var(--text-muted)]">
      <Loader2 className="h-5 w-5 animate-spin mb-2.5" strokeWidth={1.75} />
      <p className="text-sm">{label}</p>
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-secondary)] px-6 py-14 text-center">
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-card)] text-[var(--text-secondary)]">
        <Icon className="h-5 w-5" strokeWidth={1.6} />
      </div>
      <h3 className="text-sm font-medium text-[var(--text-primary)]">{title}</h3>
      <p className="mt-1 max-w-md text-xs leading-relaxed text-[var(--text-secondary)]">
        {description}
      </p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function AlertBanner({
  type = 'info',
  title,
  message,
  onDismiss,
}: {
  type?: 'info' | 'warning' | 'error' | 'success';
  title?: string;
  message: string;
  onDismiss?: () => void;
}) {
  const Icon =
    type === 'error' || type === 'warning'
      ? AlertCircle
      : type === 'success'
        ? CheckCircle2
        : Info;

  const tone =
    type === 'error'
      ? 'border-red-500/30 bg-red-500/10 text-red-500'
      : type === 'warning'
        ? 'border-amber-500/30 bg-amber-500/10 text-amber-500'
        : type === 'success'
          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-500'
          : 'border-[var(--border-subtle)] bg-[var(--bg-elevated)] text-[var(--text-secondary)]';

  return (
    <div className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-xs ${tone}`}>
      <div className="flex items-start gap-2.5">
        <Icon className="h-4 w-4 shrink-0 mt-0.5" strokeWidth={1.75} />
        <div>
          {title && <div className="font-semibold mb-0.5">{title}</div>}
          <div className="leading-relaxed opacity-95">{message}</div>
        </div>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="text-xs opacity-70 hover:opacity-100 cursor-pointer"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}
