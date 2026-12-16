import { Handle, Position, type NodeProps } from "@xyflow/react";
import { StepBadges } from "./StepBadges";
import { stepText, type StepMark } from "../../../lib/featureFocus";
import { useGraphMode } from "../../../contexts/GraphModeContext";
import { DescriptionWithHighlights } from "./DescriptionWithHighlights";
import { cardText } from "../../../lib/description";

export function ExternalNode({ data }: NodeProps) {
  const mode = useGraphMode();
  const label = mode === "enriched" ? ((data.overlay_label as string) || (data.label as string)) : (data.label as string);
  const desc = cardText(data, mode);
  const steps = stepText(data.step_ordinals as StepMark[] | undefined);
  const hasOverlay = mode === "enriched" && (data.has_overlay as boolean);

  return (
    <div style={{ padding: 16, background: "var(--c4-external-bg)", border: "2px dashed var(--c4-external-border)", borderRadius: 8, position: "relative", minWidth: 140, maxWidth: 520, color: "var(--c4-external-text)" }}>
      <StepBadges data={data} />
      <Handle id="top-t" type="target" position={Position.Top} />
      <Handle id="top-s" type="source" position={Position.Top} />
      <Handle id="bottom-t" type="target" position={Position.Bottom} />
      <Handle id="bottom-s" type="source" position={Position.Bottom} />
      <Handle id="left-t" type="target" position={Position.Left} />
      <Handle id="left-s" type="source" position={Position.Left} />
      <Handle id="right-t" type="target" position={Position.Right} />
      <Handle id="right-s" type="source" position={Position.Right} />
      <div style={{ fontWeight: 600, fontSize: 13, display: "flex", alignItems: "center", gap: 4 }}>
        {label}
        {hasOverlay && <span style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--c4-external-border)", flexShrink: 0 }} />}
      </div>
      <div style={{ fontSize: 10, color: "var(--c4-external-desc)", marginTop: 2 }}>External</div>
      {(steps || desc) && <DescriptionWithHighlights text={steps || desc} style={{ fontSize: 10, color: "var(--c4-external-desc)", marginTop: 4 }} />}
    </div>
  );
}
