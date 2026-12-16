/*
@c3:component
name: Project Workspace
container: Frontend
technology: React
description: |
  - Hosts the graph canvas for one project
  - Keeps the current C4 level and drill-down target
  - Keeps which catalogue feature is selected, and resolves the elements it lights
  - Resolves the project's GitHub repo and branch for source links
  - Mints, copies and revokes share links
short_desc: Per-project screen — hosts the graph, share modal, and current C4 level
uses:
- Architecture Visualizer:
  - "embeds the graph canvas for the level currently selected in the view store"
  - "passes the elements the selected feature lights and the step number each carries"
  short_desc: "embeds the canvas, passes the lit elements"
- Feature List: "hands it the catalogue and takes back the feature the reader selected"
- API Client:
  - "reads the repo and branch for source links"
  - "mints, reads and revokes the share token"
  short_desc: "reads source links, manages share token"
  technology: REST
*/
import { useEffect, useMemo, useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import useSWR from "swr";
import { useViewStore } from "../store/viewStore";
import { C4Graph } from "../components/Graph/C4Graph";
import { FeaturePanel } from "../components/Graph/FeaturePanel";
import { focusKeys, stepOrdinals } from "../lib/featureFocus";
import { getShareToken, createShareToken, revokeShareToken, fetchProjectMap, type CatalogueFeature } from "../services/api";
import { BrandMark } from "../components/BrandMark";

function ShareModal({ projectMapId, onClose }: { projectMapId: number; onClose: () => void }) {
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    getShareToken(projectMapId).then(setToken).finally(() => setLoading(false));
  }, [projectMapId]);

  async function handleCreate() {
    setLoading(true);
    const t = await createShareToken(projectMapId);
    setToken(t);
    setLoading(false);
  }

  async function handleRevoke() {
    setLoading(true);
    await revokeShareToken(projectMapId);
    setToken(null);
    setLoading(false);
  }

  function copyLink() {
    if (!token) return;
    navigator.clipboard.writeText(`${window.location.origin}/share/${token}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 100 }}
      onClick={onClose}>
      <div style={{ background: "var(--c4-sidebar-bg)", border: "1px solid var(--c4-sidebar-border)", borderRadius: 10, padding: 24, width: 400, display: "flex", flexDirection: "column", gap: 16 }}
        onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span style={{ fontWeight: 700, fontSize: 14, color: "var(--c4-sidebar-text)" }}>Share project</span>
          <button onClick={onClose} style={{ background: "none", border: "none", color: "var(--c4-sidebar-muted)", fontSize: 18, cursor: "pointer", lineHeight: 1 }}>×</button>
        </div>

        <p style={{ fontSize: 12, color: "var(--c4-sidebar-muted)", margin: 0 }}>
          Anyone with a SeeForce account can view this project via the share link. Read-only access.
        </p>

        {loading && <div style={{ fontSize: 12, color: "var(--c4-sidebar-muted)" }}>Loading…</div>}

        {!loading && !token && (
          <button onClick={handleCreate}
            style={{ background: "#3b82f6", color: "#fff", border: "none", borderRadius: 6, padding: "8px 0", fontSize: 13, fontWeight: 600, cursor: "pointer" }}>
            Generate share link
          </button>
        )}

        {!loading && token && (
          <>
            <div style={{ display: "flex", gap: 8 }}>
              <input readOnly value={`${window.location.origin}/share/${token}`}
                style={{ flex: 1, background: "var(--c4-sidebar-input-bg)", border: "1px solid var(--c4-sidebar-border)", borderRadius: 6, padding: "6px 10px", fontSize: 12, color: "var(--c4-sidebar-text)", outline: "none" }} />
              <button onClick={copyLink}
                style={{ background: copied ? "#22c55e" : "#3b82f6", color: "#fff", border: "none", borderRadius: 6, padding: "6px 14px", fontSize: 12, fontWeight: 600, cursor: "pointer", whiteSpace: "nowrap" }}>
                {copied ? "Copied!" : "Copy"}
              </button>
            </div>
            <button onClick={handleRevoke}
              style={{ background: "none", color: "#ef4444", border: "1px solid rgba(239,68,68,0.3)", borderRadius: 6, padding: "6px 0", fontSize: 12, cursor: "pointer" }}>
              Revoke link
            </button>
          </>
        )}
      </div>
    </div>
  );
}

export function GraphView() {
  const { id } = useParams<{ id: string }>();
  const projectMapId = parseInt(id!, 10);
  const navigate = useNavigate();
  const setProjectMap = useViewStore((s) => s.setProjectMap);
  const setGithubMeta = useViewStore((s) => s.setGithubMeta);
  const setPullRequest = useViewStore((s) => s.setPullRequest);
  const pullRequest = useViewStore((s) => s.pullRequest);
  const storeProjectMapId = useViewStore((s) => s.projectMapId);
  const [searchParams, setSearchParams] = useSearchParams();
  const githubRepo = useViewStore((s) => s.githubRepo);
  const githubBranch = useViewStore((s) => s.githubBranch);
  const [shareOpen, setShareOpen] = useState(false);

  const [feature, setFeature] = useState<CatalogueFeature | null>(null);

  const { data: meta } = useSWR(
    !isNaN(projectMapId) ? [projectMapId] : null,
    ([projectMapId]) => fetchProjectMap(projectMapId),
  );

  // One pass per selection: the lit elements and the step numbers they carry come out together.
  const { focus, ordinals } = useMemo(
    () => ({ focus: focusKeys(feature, meta), ordinals: stepOrdinals(feature, meta) }),
    [feature, meta],
  );

  useEffect(() => {
    if (isNaN(projectMapId)) {
      navigate("/");
      return;
    }
    setProjectMap(projectMapId);
  }, [projectMapId, setProjectMap, navigate]);

  // A link carries the comparison, so reopening or sharing it shows the same two commits.
  useEffect(() => {
    const fromUrl = searchParams.get("pr");
    setPullRequest(fromUrl && /^\d+$/.test(fromUrl) ? Number(fromUrl) : null);
  }, [projectMapId, searchParams, setPullRequest]);

  useEffect(() => {
    // The store still holds the previous project on the first render after a switch, and its pr belongs to that project.
    if (storeProjectMapId !== projectMapId) return;
    const inUrl = searchParams.get("pr");
    const selected = pullRequest == null ? null : String(pullRequest);
    if (inUrl === selected) return;
    const next = new URLSearchParams(searchParams);
    if (selected === null) next.delete("pr");
    else next.set("pr", selected);
    setSearchParams(next, { replace: true });
  }, [pullRequest, storeProjectMapId, projectMapId, searchParams, setSearchParams]);

  useEffect(() => {
    if (meta) {
      setGithubMeta(meta.github_repo ?? "", meta.github_branch ?? "");
    }
  }, [meta, setGithubMeta]);

  if (isNaN(projectMapId)) {
    return null;
  }

  return (
    <div style={{ width: "100vw", height: "100vh", display: "flex", flexDirection: "column" }}>
      <header
        style={{
          height: 48,
          background: "#0f172a",
          display: "flex",
          alignItems: "center",
          padding: "0 20px",
          gap: 12,
          flexShrink: 0,
        }}
      >
        <BrandMark onClick={() => navigate("/")} />
        {githubRepo && githubBranch && (
          <>
            <span style={{ color: "#475569", fontSize: 12 }}>·</span>
            <span style={{ color: "#64748b", fontSize: 12, fontFamily: "monospace" }}>{githubBranch}</span>
          </>
        )}
        <button
          onClick={() => navigate("/")}
          style={{
            marginLeft: "auto",
            background: "#1e293b",
            color: "#94a3b8",
            border: "1px solid #334155",
            borderRadius: 6,
            padding: "4px 12px",
            fontSize: 12,
            cursor: "pointer",
          }}
        >
          ← Projects
        </button>
        <button
          onClick={() => setShareOpen(true)}
          style={{
            background: "#1e293b",
            color: "#94a3b8",
            border: "1px solid #334155",
            borderRadius: 6,
            padding: "4px 12px",
            fontSize: 12,
            cursor: "pointer",
          }}
        >
          Share
        </button>
      </header>
      <div style={{ flex: 1, display: "flex", minHeight: 0 }}>
        {meta?.features && (
          <FeaturePanel catalogue={meta.features} active={feature} onSelect={setFeature} />
        )}
        <div style={{ flex: 1, minWidth: 0 }}>
          <C4Graph focus={focus} ordinals={ordinals} />
        </div>
      </div>
      {shareOpen && <ShareModal projectMapId={projectMapId} onClose={() => setShareOpen(false)} />}
    </div>
  );
}
