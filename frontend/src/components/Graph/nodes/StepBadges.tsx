/** The step numbers the selected feature performs inside one node, straddling its top border. */
import type { CSSProperties } from "react";
import type { StepMark } from "../../../lib/featureFocus";

const ROW: CSSProperties = {
  position: "absolute",
  top: -9,
  left: 12,
  display: "flex",
  gap: 4,
  pointerEvents: "none",
};

const BADGE: CSSProperties = {
  fontSize: 11,
  fontWeight: 700,
  lineHeight: "18px",
  minWidth: 18,
  height: 18,
  padding: "0 4px",
  textAlign: "center",
  borderRadius: 9,
  flexShrink: 0,
  pointerEvents: "auto",
  background: "var(--c4-step-bg)",
  color: "var(--c4-step-text)",
  boxShadow: "0 0 0 2px var(--c4-step-ring)",
};

export function StepBadges({ data }: { data: Record<string, unknown> }) {
  const steps = (data.step_ordinals as StepMark[] | undefined) ?? [];
  if (steps.length === 0) return null;
  return (
    <div style={ROW}>
      {steps.map(({ ordinal, description }) => (
        <span key={ordinal} title={`Step ${ordinal} — ${description}`} style={BADGE}>
          {ordinal}
        </span>
      ))}
    </div>
  );
}
