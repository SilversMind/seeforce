/** The step numbers the selected feature performs inside one node, in order. */
import type { CSSProperties } from "react";

const BADGE: CSSProperties = {
  fontSize: 10,
  fontWeight: 700,
  lineHeight: "16px",
  minWidth: 16,
  height: 16,
  padding: "0 3px",
  textAlign: "center",
  borderRadius: 8,
  flexShrink: 0,
  background: "var(--c4-step-bg)",
  color: "var(--c4-step-text)",
  boxShadow: "0 0 0 2px var(--c4-step-ring)",
};

export function StepBadges({ data }: { data: Record<string, unknown> }) {
  const steps = (data.step_ordinals as number[] | undefined) ?? [];
  if (steps.length === 0) return null;
  return (
    <>
      {steps.map((ordinal) => (
        <span key={ordinal} title={`Step ${ordinal} of the selected feature happens in here`} style={BADGE}>
          {ordinal}
        </span>
      ))}
    </>
  );
}
