// Time formatting (in PINGDESK_TZ) and alert/mail status labels.
import { state } from "./state.js";

export function relTime(iso) {
  if (!iso) return "never";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const diff = Math.round((Date.now() - t) / 1000);
  if (diff < 45) return "just now";
  if (diff < 3600) return `${Math.max(1, Math.round(diff / 60))}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  if (diff < 86400 * 14) return `${Math.round(diff / 86400)}d ago`;
  return fmtShortDate(iso, state.settings?.tz);
}

export function fmtShortDate(iso, tz) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: tz || undefined }).format(d);
  } catch {
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  }
}

export function fmtDateTime(iso, tz) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  try {
    return new Intl.DateTimeFormat("en-GB", {
      day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
      timeZone: tz || undefined,
    }).format(d);
  } catch {
    return d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
  }
}

export function fmtHHMM(ms) {
  const d = new Date(ms);
  try {
    return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: state.settings?.tz || undefined }).format(d);
  } catch {
    return d.toTimeString().slice(0, 5);
  }
}

export function leaseLeft(iso) {
  if (!iso) return { text: "no lease", soon: false, expired: false };
  const leftSec = Math.round((Date.parse(iso) - Date.now()) / 1000);
  if (leftSec <= 0) return { text: "expiring", soon: true, expired: true };
  if (leftSec < 60) return { text: "<1m left", soon: true, expired: false };
  const mins = Math.ceil(leftSec / 60);
  return { text: `${mins}m left`, soon: mins <= 3, expired: false };
}

export const STATUS_LABELS = {
  open: "Open",
  claimed: "Claimed",
  needs_me: "Needs you",
  resolved: "Resolved",
  dismissed: "Dismissed",
  info: "Info",
};

export function statusLabel(s) { return STATUS_LABELS[s] || s; }

export function shortKind(kind, app) {
  if (!kind) return "";
  if (app && kind.startsWith(app + ".")) return kind.slice(app.length + 1);
  return kind;
}

export function mailChip(status) {
  if (status === "sent") return { text: "Mailed", cls: "ok" };
  if (status === "pending" || status === "retry") return { text: "Mail pending", cls: "warn" };
  if (status === "error") return { text: "Mail failed", cls: "bad" };
  return { text: "Mail off", cls: "neutral" };
}
