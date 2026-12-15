/*
@c3:component
name: Feature List
container: Frontend
technology: React
description: |
  - Lists what the repo lets you do, grouped by category, beside the map
  - Shows prerequisites apart from capabilities
  - Marks whether a human reviewed a feature or an agent generated it
  - Selecting one lights its components on the current view and recedes the rest
  - Reads a traced feature's steps in order, each naming what it carries and what comes back
short_desc: Lists the catalogue beside the map and focuses the view on one feature
*/
import { useState } from "react";
import type { Catalogue, CatalogueFeature, CataloguePath } from "../../services/api";

const MUTED = "var(--c4-sidebar-muted)";
const BORDER = "1px solid var(--c4-sidebar-border)";

function ReviewMark({ reviewed }: { reviewed: boolean }) {
  return (
    <span
      title={reviewed ? "Reviewed by a human" : "Generated, not yet reviewed"}
      style={{
        fontSize: 9,
        textTransform: "uppercase",
        letterSpacing: 0.5,
        padding: "1px 5px",
        borderRadius: 3,
        border: BORDER,
        color: MUTED,
        whiteSpace: "nowrap",
      }}
    >
      {reviewed ? "reviewed" : "generated"}
    </span>
  );
}

function StepList({ path }: { path: CataloguePath }) {
  return (
    <div style={{ marginTop: 6 }}>
      <div style={{ fontSize: 10, color: MUTED, fontStyle: "italic" }}>{path.trigger}</div>
      <ol style={{ margin: "4px 0 0", padding: "0 0 0 18px", fontSize: 10, color: MUTED }}>
        {path.steps.map((step, index) => (
          <li key={index} style={{ marginTop: 2 }}>
            <span style={{ color: "var(--c4-sidebar-text)" }}>{step.description}</span>
            {step.carries && <span> — carries {step.carries}</span>}
            {step.comes_back && <span> · back: {step.comes_back}</span>}
            {step.reversed && <span> · reversed</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function FeatureRow({ feature, active, onSelect }: {
  feature: CatalogueFeature;
  active: boolean;
  onSelect: (feature: CatalogueFeature | null) => void;
}) {
  return (
    <li style={{ listStyle: "none" }}>
      <button
        onClick={() => onSelect(active ? null : feature)}
        aria-pressed={active}
        style={{
          width: "100%",
          textAlign: "left",
          padding: "8px 10px",
          background: active ? "var(--c4-sidebar-active-bg, rgba(148,163,184,0.16))" : "transparent",
          border: active ? "1px solid var(--c4-sidebar-text)" : "1px solid transparent",
          borderRadius: 6,
          cursor: "pointer",
          color: "var(--c4-sidebar-text)",
        }}
      >
        <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
          <span style={{ fontWeight: 600, fontSize: 13 }}>{feature.name}</span>
          <ReviewMark reviewed={feature.reviewed} />
        </div>
        <div style={{ fontSize: 11, color: MUTED, marginTop: 2 }}>{feature.intent}</div>
        {active && (feature.paths?.length ? (
          <StepList path={feature.paths[0]} />
        ) : (
          <div style={{ fontSize: 10, color: MUTED, marginTop: 4 }}>
            {feature.components.length} elements lit on this view and the levels above it
          </div>
        ))}
      </button>
    </li>
  );
}

export function FeaturePanel({ catalogue, active, onSelect }: {
  catalogue: Catalogue;
  active: CatalogueFeature | null;
  onSelect: (feature: CatalogueFeature | null) => void;
}) {
  const [open, setOpen] = useState(true);
  const categories = catalogue.categories ?? [];
  if (categories.length === 0) return null;

  return (
    <aside
      style={{
        width: open ? 260 : 44,
        flexShrink: 0,
        borderRight: BORDER,
        background: "var(--c4-sidebar-bg)",
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "10px 10px 6px" }}>
        <button
          onClick={() => setOpen(!open)}
          title={open ? "Collapse the catalogue" : "What this repo lets you do"}
          aria-label={open ? "Collapse the catalogue" : "Expand the catalogue"}
          style={{ background: "transparent", border: "none", color: MUTED, cursor: "pointer", fontSize: 13, padding: 2 }}
        >
          {open ? "‹" : "›"}
        </button>
        {open && (
          <span style={{ fontSize: 11, textTransform: "uppercase", letterSpacing: 0.6, color: MUTED }}>
            What this repo lets you do
          </span>
        )}
        {open && active && (
          <button
            onClick={() => onSelect(null)}
            style={{ marginLeft: "auto", background: "transparent", border: BORDER, borderRadius: 4, color: MUTED, cursor: "pointer", fontSize: 10, padding: "1px 6px" }}
          >
            clear
          </button>
        )}
      </div>

      {open && (
        <div style={{ overflowY: "auto", padding: "0 8px 12px" }}>
          {categories.map((category) => (
            <section key={category.name} style={{ marginTop: 10 }}>
              <div style={{ fontSize: 11, fontWeight: 600, color: "var(--c4-sidebar-text)", padding: "0 2px 4px", borderBottom: BORDER }}>
                {category.name}
              </div>
              <ul style={{ margin: "4px 0 0", padding: 0, display: "flex", flexDirection: "column", gap: 2 }}>
                {category.features.map((feature) => (
                  <FeatureRow
                    key={feature.id}
                    feature={feature}
                    active={active?.id === feature.id}
                    onSelect={onSelect}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </aside>
  );
}
