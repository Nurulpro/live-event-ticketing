import type { ReactNode } from "react";

export function Loading({ label }: { label: string }) {
  return (
    <div className="state" role="status">
      <span className="pulse" aria-hidden="true">
        <i /> <i /> <i />
      </span>
      <p>{label}</p>
    </div>
  );
}

export function ErrorPanel({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="state" role="alert">
      <h2>This did not load</h2>
      <p>{message}</p>
      {retry && (
        <button className="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}

export function Notice({
  tone = "info",
  children,
  onClose,
}: {
  tone?: "info" | "warn" | "good";
  children: ReactNode;
  onClose?: () => void;
}) {
  const mark = { info: "i", warn: "!", good: "✓" }[tone];
  return (
    <div className={`notice ${tone}`} role={tone === "warn" ? "alert" : "status"}>
      <span className="mark" aria-hidden="true">
        {mark}
      </span>
      <div>{children}</div>
      {onClose && (
        <button className="close" onClick={onClose} aria-label="Close this message">
          ×
        </button>
      )}
    </div>
  );
}
