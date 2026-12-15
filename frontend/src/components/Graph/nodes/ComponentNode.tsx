/*
@c3:component
name: Node manager
container: Frontend
description: |
  - Renders System, Container, Component, Person and External nodes
  - Shows each node's name, technology and short description
  - Scales a node and its text with its lines of code, from 1x to 2.4x
  - Marks a node with the step numbers the selected feature performs in it
short_desc: Renders System/Container/Component nodes on the graph canvas
uses:
- Lexicon: "highlights and links glossary terms found in node description"

*/
import { Handle, Position, type NodeProps } from "@xyflow/react";
import { useGraphMode } from "../../../contexts/GraphModeContext";
import { DescriptionWithHighlights } from "./DescriptionWithHighlights";
import { cardText } from "../../../lib/description";
import { locTitle, nodeBox, nodeScale } from "../../../lib/nodeSize";

export function ComponentNode({ data }: NodeProps) {
  const mode = useGraphMode();
  const label = mode === "enriched" ? ((data.overlay_label as string) || (data.label as string)) : (data.label as string);
  const desc = cardText(data, mode);
  const hasOverlay = mode === "enriched" && (data.has_overlay as boolean);
  const nav = data.nav as { containerName?: string } | undefined;
  const scale = nodeScale(data);
  const steps = (data.step_ordinals as number[] | undefined) ?? [];

  return (
    <div
      title={nav ? `Lives in ${nav.containerName} — double-click to view it there` : locTitle(data)}
      style={{
        padding: 12 * scale,
        background: "var(--c4-component-bg)",
        border: nav ? "1px dashed var(--c4-component-border)" : "1px solid var(--c4-component-border)",
        borderRadius: 6,
        ...nodeBox(data, { width: 160, height: 70, maxWidth: 440 }),
        color: "var(--c4-component-text)",
        cursor: nav ? "pointer" : undefined,
      }}
    >
      <Handle id="top-t" type="target" position={Position.Top} />
      <Handle id="top-s" type="source" position={Position.Top} />
      <Handle id="bottom-t" type="target" position={Position.Bottom} />
      <Handle id="bottom-s" type="source" position={Position.Bottom} />
      <Handle id="left-t" type="target" position={Position.Left} />
      <Handle id="left-s" type="source" position={Position.Left} />
      <Handle id="right-t" type="target" position={Position.Right} />
      <Handle id="right-s" type="source" position={Position.Right} />
      <div style={{ fontWeight: 600, fontSize: 13 * scale, display: "flex", alignItems: "center", gap: 4 }}>
        {steps.map((ordinal) => (
          <span
            key={ordinal}
            title={`Step ${ordinal} of the selected feature happens here`}
            style={{
              fontSize: 10,
              fontWeight: 700,
              lineHeight: "16px",
              minWidth: 16,
              height: 16,
              textAlign: "center",
              borderRadius: 8,
              flexShrink: 0,
              background: "var(--c4-component-border)",
              color: "var(--c4-component-bg)",
            }}
          >
            {ordinal}
          </span>
        ))}
        {label}
        {hasOverlay && <span style={{ width: 6, height: 6, borderRadius: "50%", background: "var(--c4-component-border)", flexShrink: 0 }} />}
      </div>
      {nav?.containerName && (
        <div style={{ fontSize: 10 * scale, color: "var(--c4-component-desc)", fontStyle: "italic", marginTop: 2 }}>
          in {nav.containerName}
        </div>
      )}
      {(data.technology as string) && (
        <div style={{ fontSize: 10 * scale, color: "var(--c4-component-desc)", marginTop: 2 }}>
          {data.technology as string}
        </div>
      )}
      {desc && <DescriptionWithHighlights text={desc} style={{ fontSize: 10 * scale, color: "var(--c4-component-desc)", marginTop: 4 }} />}
    </div>
  );
}
