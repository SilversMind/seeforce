/*
@c3:component
name: Step List
container: Frontend
technology: React
description: |
  - Lists the selected feature's steps in order, so the flow reads without opening the sidebar
short_desc: Reads out the selected feature's ordered steps
*/
import { useState } from "react";
import type { StepOrdinals } from "../../lib/featureFocus";

const PANEL: React.CSSProperties = {
  position: "absolute", top: 8, right: 284, zIndex: 15, width: 300,
  background: "var(--c4-sidebar-bg)", border: "1px solid var(--c4-sidebar-border)",
  borderRadius: 6, padding: "8px 10px",
};

export function StepList({ ordinals }: { ordinals: StepOrdinals }) {
  const [open, setOpen] = useState(true);
  // NOTE: one step lands on a key per level, so the same ordinal arrives several times.
  const byOrdinal = new Map<number, string>();
  for (const marks of [...Object.values(ordinals.nodes), ...Object.values(ordinals.edges)]) {
    for (const mark of marks) byOrdinal.set(mark.ordinal, mark.description);
  }
  const steps = [...byOrdinal.entries()].sort(([a], [b]) => a - b);
  if (steps.length === 0) return null;

  return (
    <div style={{ ...PANEL, maxHeight: open ? "70%" : undefined, overflowY: open ? "auto" : "visible" }}>
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={open ? "Hide the steps" : "Show the steps"}
        style={{
          display: "flex", alignItems: "center", gap: 6, width: "100%",
          background: "var(--c4-sidebar-chip-bg, rgba(127,127,127,0.12))",
          border: "1px solid var(--c4-sidebar-border)", borderRadius: 4,
          padding: "4px 6px", cursor: "pointer", textAlign: "left",
          fontSize: 10, fontWeight: 600, textTransform: "uppercase",
          letterSpacing: "0.05em", color: "var(--c4-sidebar-text)",
        }}
      >
        <span style={{ fontSize: 9 }}>{open ? "▾" : "▸"}</span>
        <span>{steps.length} step{steps.length === 1 ? "" : "s"}</span>
      </button>

      {open && steps.map(([ordinal, description]) => (
        <div
          key={ordinal}
          style={{ display: "flex", gap: 6, borderTop: "1px solid var(--c4-sidebar-border)", padding: "5px 0" }}
        >
          <span style={{ fontSize: 11, fontWeight: 700, color: "var(--c4-step-text)", background: "var(--c4-step-bg)", borderRadius: 9, minWidth: 18, height: 18, lineHeight: "18px", textAlign: "center", flexShrink: 0 }}>
            {ordinal}
          </span>
          <span style={{ fontSize: 11, color: "var(--c4-sidebar-text)" }}>{description}</span>
        </div>
      ))}
    </div>
  );
}
