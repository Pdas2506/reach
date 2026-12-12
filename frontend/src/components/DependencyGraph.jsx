import { useMemo, useState } from "react";

const STATUS_STYLE = {
  added: { label: "Added", color: "#10b981", column: 2 },
  modified: { label: "Modified", color: "#6366f1", column: 2 },
  deleted: { label: "Deleted (Base)", color: "#ef4444", column: 2 },
  affected: { label: "Affected App", color: "#3b82f6", column: 1 },
  related_test: { label: "Static Test", color: "#14b8a6", column: 0 },
  historical: { label: "Historical Caller", color: "#f59e0b", column: 1 },
  normal: { label: "Unchanged", color: "#64748b", column: 3 },
};

const COLUMN_TITLES = [
  "Static Tests",
  "Affected Callers",
  "Changed & Deleted Symbols",
  "Unchanged Symbols",
];

function nodeStatus(node) {
  if (node.status && STATUS_STYLE[node.status]) return node.status;
  if (node.role === "changed") return "modified";
  return STATUS_STYLE[node.role] ? node.role : "normal";
}

function computeLayout(nodes, showNormal, showDeleted) {
  const visibleNodes = nodes.filter((node) => {
    const st = nodeStatus(node);
    if (!showNormal && st === "normal") return false;
    if (!showDeleted && (st === "deleted" || st === "historical")) return false;
    return true;
  });

  const columns = [[], [], [], []];
  for (const node of visibleNodes) {
    const st = nodeStatus(node);
    const colIdx = STATUS_STYLE[st]?.column ?? 3;
    columns[colIdx].push(node);
  }

  const activeColIndices = showNormal ? [0, 1, 2, 3] : [0, 1, 2];
  const colWidth = 270;
  const nodeWidth = 216;
  const nodeHeight = 58;
  const rowGap = 28;
  const paddingX = 28;
  const paddingTop = 48;

  const positions = {};
  let maxRows = 1;

  activeColIndices.forEach((colIdx, visualCol) => {
    const colNodes = columns[colIdx];
    if (colNodes.length > maxRows) {
      maxRows = colNodes.length;
    }
    colNodes.forEach((node, rowIdx) => {
      positions[node.id] = {
        x: paddingX + visualCol * colWidth,
        y: paddingTop + rowIdx * (nodeHeight + rowGap),
        width: nodeWidth,
        height: nodeHeight,
      };
    });
  });

  const width = Math.max(
    640,
    paddingX * 2 + activeColIndices.length * colWidth - (colWidth - nodeWidth)
  );
  const height = Math.max(240, paddingTop + maxRows * (nodeHeight + rowGap) + 32);

  return { visibleNodes, positions, width, height, activeColIndices };
}

function buildEdgePath(from, to, edgeIndex) {
  const sameColumn = Math.abs(from.x - to.x) < 10;
  if (sameColumn) {
    const x1 = from.x + from.width;
    const y1 = from.y + from.height / 2;
    const x2 = to.x + to.width;
    const y2 = to.y + to.height / 2;
    const arc = 42 + (edgeIndex % 3) * 14;
    return `M ${x1} ${y1} C ${x1 + arc} ${y1}, ${x2 + arc} ${y2}, ${x2} ${y2}`;
  }

  const goingRight = from.x < to.x;
  const x1 = goingRight ? from.x + from.width : from.x;
  const y1 = from.y + from.height / 2;
  const x2 = goingRight ? to.x : to.x + to.width;
  const y2 = to.y + to.height / 2;
  const dx = Math.abs(x2 - x1) * 0.48;
  const yOffset = ((edgeIndex % 3) - 1) * 6;
  return `M ${x1} ${y1} C ${goingRight ? x1 + dx : x1 - dx} ${y1 + yOffset}, ${
    goingRight ? x2 - dx : x2 + dx
  } ${y2 + yOffset}, ${x2} ${y2}`;
}

export default function DependencyGraph({ graph }) {
  const [showNormal, setShowNormal] = useState(true);
  const [showDeleted, setShowDeleted] = useState(true);
  const [selectedNodeId, setSelectedNodeId] = useState(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState(false);
  const [dragOrigin, setDragOrigin] = useState({ x: 0, y: 0 });

  const nodes = graph.nodes || [];
  const edgeDetails = useMemo(() => {
    if (graph.edge_details && graph.edge_details.length > 0) {
      return graph.edge_details;
    }
    return (graph.edges || []).map((e) => ({
      source: e.source,
      target: e.target,
      relationship_type: "static_call",
      evidence: "",
      historical: false,
    }));
  }, [graph.edges, graph.edge_details]);

  const layout = useMemo(
    () => computeLayout(nodes, showNormal, showDeleted),
    [nodes, showNormal, showDeleted]
  );

  const visibleIds = useMemo(
    () => new Set(layout.visibleNodes.map((n) => n.id)),
    [layout.visibleNodes]
  );

  const visibleEdges = useMemo(
    () =>
      edgeDetails.filter(
        (edge) => visibleIds.has(edge.source) && visibleIds.has(edge.target)
      ),
    [edgeDetails, visibleIds]
  );

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || null,
    [nodes, selectedNodeId]
  );

  const selectedConnections = useMemo(() => {
    if (!selectedNode) return { incoming: [], outgoing: [] };
    return {
      incoming: edgeDetails.filter((e) => e.target === selectedNode.id),
      outgoing: edgeDetails.filter((e) => e.source === selectedNode.id),
    };
  }, [edgeDetails, selectedNode]);

  const handleFitView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  if (nodes.length === 0) {
    return (
      <section className="panel">
        <h3>Impact Dependency Graph</h3>
        <p className="muted">No symbols available to visualize.</p>
      </section>
    );
  }

  return (
    <section className="panel">
      <div className="panel-header-row">
        <div>
          <h3>Impact Dependency Graph</h3>
          <p className="muted small-note">
            Drag canvas to pan, use zoom controls, or click any symbol node to inspect relationship evidence.
          </p>
        </div>

        <div className="graph-controls">
          <label className="toggle-label">
            <input
              type="checkbox"
              checked={showDeleted}
              onChange={(e) => setShowDeleted(e.target.checked)}
            />
            <span>Deleted / Historical</span>
          </label>
          <label className="toggle-label">
            <input
              type="checkbox"
              checked={showNormal}
              onChange={(e) => setShowNormal(e.target.checked)}
            />
            <span>Show unchanged functions</span>
          </label>

          <div className="zoom-group" role="group" aria-label="Graph zoom controls">
            <button
              type="button"
              className="chip-btn"
              onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}
              aria-label="Zoom out"
            >
              -
            </button>
            <span className="mono-sm">{Math.round(zoom * 100)}%</span>
            <button
              type="button"
              className="chip-btn"
              onClick={() => setZoom((z) => Math.min(2, +(z + 0.15).toFixed(2)))}
              aria-label="Zoom in"
            >
              +
            </button>
            <button type="button" className="chip-btn" onClick={handleFitView}>
              Fit to View
            </button>
          </div>
        </div>
      </div>

      <div className="graph-legend" aria-label="Graph legend">
        {["added", "modified", "deleted", "affected", "related_test", "normal"].map((key) => (
          <span key={key} className="legend-item">
            <span
              className="legend-dot"
              style={{ backgroundColor: STATUS_STYLE[key].color }}
            />
            {STATUS_STYLE[key].label}
          </span>
        ))}
      </div>

      <div
        className="graph-viewport"
        onMouseDown={(e) => {
          if (e.target.closest(".graph-node")) return;
          setDragging(true);
          setDragOrigin({ x: e.clientX - pan.x, y: e.clientY - pan.y });
        }}
        onMouseMove={(e) => {
          if (!dragging) return;
          setPan({ x: e.clientX - dragOrigin.x, y: e.clientY - dragOrigin.y });
        }}
        onMouseUp={() => setDragging(false)}
        onMouseLeave={() => setDragging(false)}
      >
        <svg
          className="dependency-svg"
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          style={{
            transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            transformOrigin: "top left",
          }}
          role="img"
          aria-label="Code dependency graph"
        >
          <defs>
            <marker id="arrow-std" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#64748b" />
            </marker>
            <marker id="arrow-hi" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#facc15" />
            </marker>
            <marker id="arrow-hist" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#ef4444" />
            </marker>
          </defs>

          {layout.activeColIndices.map((colIdx, visualCol) => (
            <text
              key={COLUMN_TITLES[colIdx]}
              x={28 + visualCol * 270}
              y={24}
              className="graph-col-title"
            >
              {COLUMN_TITLES[colIdx]}
            </text>
          ))}

          {visibleEdges.map((edge, idx) => {
            const from = layout.positions[edge.source];
            const to = layout.positions[edge.target];
            if (!from || !to) return null;

            const isHighlighted =
              selectedNodeId &&
              (edge.source === selectedNodeId || edge.target === selectedNodeId);
            const pathD = buildEdgePath(from, to, idx);

            return (
              <path
                key={`${edge.source}->${edge.target}-${idx}`}
                d={pathD}
                fill="none"
                stroke={
                  isHighlighted
                    ? "#facc15"
                    : edge.historical
                    ? "#ef4444"
                    : "#475569"
                }
                strokeWidth={isHighlighted ? 2.4 : 1.5}
                strokeDasharray={edge.historical ? "5 4" : undefined}
                markerEnd={
                  isHighlighted
                    ? "url(#arrow-hi)"
                    : edge.historical
                    ? "url(#arrow-hist)"
                    : "url(#arrow-std)"
                }
              />
            );
          })}

          {layout.visibleNodes.map((node) => {
            const pos = layout.positions[node.id];
            const st = nodeStatus(node);
            const meta = STATUS_STYLE[st] || STATUS_STYLE.normal;
            const isSelected = node.id === selectedNodeId;
            const isClass = node.symbol_type === "class";

            return (
              <g
                key={node.id}
                className="graph-node"
                onClick={() => setSelectedNodeId(isSelected ? null : node.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    setSelectedNodeId(isSelected ? null : node.id);
                  }
                }}
                aria-label={`Graph node ${node.id}`}
              >
                <rect
                  x={pos.x}
                  y={pos.y}
                  width={pos.width}
                  height={pos.height}
                  rx="8"
                  fill="#11141a"
                  stroke={isSelected ? "#facc15" : meta.color}
                  strokeWidth={isSelected ? 2.8 : 1.8}
                  strokeDasharray={st === "deleted" ? "5 3" : undefined}
                />
                <text x={pos.x + 10} y={pos.y + 22} className="graph-node-name">
                  {node.name}
                </text>
                <text x={pos.x + 10} y={pos.y + 42} className="graph-node-file">
                  {node.file_path}
                </text>
                {(isClass || st === "deleted") && (
                  <text
                    x={pos.x + pos.width - 10}
                    y={pos.y + 20}
                    textAnchor="end"
                    className="graph-node-tag"
                    fill={meta.color}
                  >
                    {st === "deleted" ? "DEL" : "CLASS"}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>

      {selectedNode && (
        <div className="node-inspector">
          <div className="row-between">
            <h4>
              Selected Node: <code>{selectedNode.id}</code>
            </h4>
            <span className="badge badge-neutral">
              {selectedNode.symbol_type || "function"} &middot;{" "}
              {STATUS_STYLE[nodeStatus(selectedNode)]?.label || nodeStatus(selectedNode)}
            </span>
          </div>

          <div className="two-col-grid mt-sm">
            <div>
              <strong>Incoming Dependents ({selectedConnections.incoming.length})</strong>
              {selectedConnections.incoming.length === 0 ? (
                <p className="muted small-note">No incoming dependencies detected.</p>
              ) : (
                <ul className="compact-list mt-xs">
                  {selectedConnections.incoming.map((edge, i) => (
                    <li key={i} className="list-item">
                      <code>{edge.source}</code>{" "}
                      <span className="badge badge-neutral">{edge.relationship_type}</span>
                      {edge.evidence && (
                        <div className="muted mono-sm mt-xs">{edge.evidence}</div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div>
              <strong>Outgoing Dependencies ({selectedConnections.outgoing.length})</strong>
              {selectedConnections.outgoing.length === 0 ? (
                <p className="muted small-note">No outgoing repo dependencies detected.</p>
              ) : (
                <ul className="compact-list mt-xs">
                  {selectedConnections.outgoing.map((edge, i) => (
                    <li key={i} className="list-item">
                      <code>{edge.target}</code>{" "}
                      <span className="badge badge-neutral">{edge.relationship_type}</span>
                      {edge.evidence && (
                        <div className="muted mono-sm mt-xs">{edge.evidence}</div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
