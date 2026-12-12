import { forceCollide } from "d3-force";
import { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph, { type ForceGraphMethods, type GraphData, type NodeObject } from "react-force-graph-2d";
import type { GraphNetwork, GraphNode, GraphRelationship, NodeKind } from "./api";

export const nodeTypes = {
  revision: { kind: "revision", label: "Learnings", color: "--entity-learning", size: 1.1 },
  module: { kind: "module", label: "Modules", color: "--entity-module", size: 1.45 },
  file: { kind: "file", label: "Files", color: "--entity-file", size: 0.85 },
  evidence: { kind: "evidence", label: "Evidence", color: "--entity-evidence", size: 0.68 },
  topic: { kind: "topic", label: "Topics", color: "--entity-topic", size: 1.35 },
} as const satisfies { [Kind in NodeKind]: { kind: Kind; label: string; color: string; size: number } };

export const nodeKey = (node: GraphNode) => `${node.kind}/${node.id}`;
const minZoom = 0.04;
const maxZoom = 12;
const bodyRadius = (kind: NodeKind) => 15 * Math.sqrt(nodeTypes[kind].size);
// The subpixel floor keeps distant nodes visible. The cap keeps labels legible at close zoom.
const dotRadius = (kind: NodeKind, scale: number) =>
  Math.min(32, Math.max(0.55, bodyRadius(kind) * scale)) / scale;

type CanvasNode = GraphNode & { key: string; caption: string };
type CanvasLink = { sourceKey: string; targetKey: string; relation: GraphRelationship };

const colorScheme = window.matchMedia("(prefers-color-scheme: light)");

function readCanvasTheme() {
  // Canvas drawing takes CSS color strings, so the theme tokens are read again whenever the color scheme changes.
  const styles = getComputedStyle(document.documentElement);
  const color = (token: string) => styles.getPropertyValue(token).trim();
  return {
    font: color("--font-sans"),
    background: color("--graph-background"),
    nodeLabel: color("--graph-node-label"),
    labelBackground: color("--surface"),
    labelBorder: color("--line-strong"),
    labelForeground: color("--text"),
    link: color("--graph-link"),
    challengeLink: color("--graph-link-challenge"),
    highlightedLink: color("--graph-link-selected"),
    nodes: {
      revision: color(nodeTypes.revision.color),
      module: color(nodeTypes.module.color),
      file: color(nodeTypes.file.color),
      evidence: color(nodeTypes.evidence.color),
      topic: color(nodeTypes.topic.color),
    } satisfies Record<NodeKind, string>,
  };
}

type GraphCanvasProps = {
  network: GraphNetwork;
  selected?: string;
  visibleNodes: Set<string>;
  visibleRelationships: Set<GraphRelationship>;
  selectNode: (node: GraphNode) => void;
  clearSelection: () => void;
};

export function GraphCanvas({
  network, selected, visibleNodes, visibleRelationships, selectNode, clearSelection,
}: GraphCanvasProps) {
  const container = useRef<HTMLDivElement>(null);
  const graph = useRef<ForceGraphMethods<CanvasNode, CanvasLink> | undefined>(undefined);
  const fitted = useRef(false);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [hovered, setHovered] = useState<string>();
  const [colors, setColors] = useState(readCanvasTheme);
  const ready = size.width > 0 && size.height > 0;
  const data = useMemo<GraphData<CanvasNode, CanvasLink>>(() => ({
    nodes: network.nodes.map((node) => ({
      ...node, key: nodeKey(node), caption: node.label.replace(/\s+/g, " ").replaceAll("`", "").trim(),
    })),
    links: network.relationships.map((edge) => ({
      ...edge, sourceKey: edge.source, targetKey: edge.target,
    })),
  }), [network]);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      setSize({ width: Math.floor(entry.contentRect.width), height: Math.floor(entry.contentRect.height) });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const update = () => setColors(readCanvasTheme());
    colorScheme.addEventListener("change", update);
    return () => colorScheme.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    const engine = graph.current;
    if (!ready || !engine) return;
    const linkCounts = new Map<string, number>();
    for (const { sourceKey, targetKey } of data.links) {
      linkCounts.set(sourceKey, (linkCounts.get(sourceKey) ?? 0) + 1);
      linkCounts.set(targetKey, (linkCounts.get(targetKey) ?? 0) + 1);
    }
    engine.d3Force("link")?.distance(({ sourceKey, targetKey }: CanvasLink) => {
      const fewestLinks = Math.min(linkCounts.get(sourceKey) ?? 1, linkCounts.get(targetKey) ?? 1);
      // Spread linked hubs apart while keeping leaf nodes close to their branches.
      return 44 + Math.min(84, 12 * (fewestLinks - 1));
    });
    engine.d3Force("collision", forceCollide<NodeObject<CanvasNode>>((node) => bodyRadius(node.kind) + 5).iterations(3));
    engine.d3ReheatSimulation();
  }, [data, ready]);

  useEffect(() => {
    if (!fitted.current || !selected) return;
    const node = data.nodes.find(({ key }) => key === selected);
    if (!node || node.x === undefined || node.y === undefined) return;
    graph.current?.centerAt(node.x, node.y, 300);
    if (graph.current && graph.current.zoom() < 2) graph.current.zoom(2, 300);
  }, [data, selected]);

  const fit = () => graph.current?.zoomToFit(300, 28, (node) => visibleNodes.has(node.key));
  const zoom = (factor: number) => {
    if (graph.current) {
      graph.current.zoom(Math.min(maxZoom, Math.max(minZoom, graph.current.zoom() * factor)), 200);
    }
  };
  function finishLayout() {
    if (fitted.current || !visibleNodes.size) return;
    fitted.current = true;
    const node = selected && data.nodes.find(({ key }) => key === selected);
    if (node && node.x !== undefined && node.y !== undefined) {
      graph.current?.centerAt(node.x, node.y, 300);
      graph.current?.zoom(2, 300);
    } else {
      fit();
    }
  }

  function drawNode(node: NodeObject<CanvasNode>, context: CanvasRenderingContext2D, scale: number) {
    if (node.x === undefined || node.y === undefined) return;
    const radius = dotRadius(node.kind, scale);
    context.beginPath();
    context.arc(node.x, node.y, radius, 0, Math.PI * 2);
    context.fillStyle = colors.nodes[node.kind];
    context.fill();
    const screenRadius = radius * scale;
    if (screenRadius >= 14) {
      // Paths and source IDs share prefixes, so their last segment is the part that tells nodes apart.
      const tail = node.caption.slice(node.caption.lastIndexOf("/") + 1);
      const caption = (node.kind === "file" || node.kind === "evidence") && tail ? tail : node.caption;
      const fontSize = Math.min(9.5, screenRadius * 0.55);
      const maxWidth = radius * 1.65;
      const maxChars = Math.floor(maxWidth * scale / (fontSize * 0.57));
      const text = caption.length > maxChars ? caption.slice(0, maxChars - 1).trimEnd() + "…" : caption;
      context.font = `600 ${fontSize / scale}px ${colors.font}`;
      context.textAlign = "center";
      context.textBaseline = "middle";
      context.fillStyle = colors.nodeLabel;
      context.fillText(text, node.x, node.y, maxWidth);
    }
    if (node.key !== selected && node.key !== hovered) return;
    const text = node.caption.length > 58 ? node.caption.slice(0, 55) + "…" : node.caption;
    const pixel = 1 / scale;
    const y = node.y + radius + 16 * pixel;
    context.font = `500 ${12 * pixel}px ${colors.font}`;
    context.textAlign = "center";
    context.textBaseline = "middle";
    const width = context.measureText(text).width + 16 * pixel;
    context.beginPath();
    context.roundRect(node.x - width / 2, y - 10 * pixel, width, 20 * pixel, 5 * pixel);
    context.fillStyle = colors.labelBackground;
    context.fill();
    context.lineWidth = pixel;
    context.strokeStyle = colors.labelBorder;
    context.stroke();
    context.fillStyle = colors.labelForeground;
    context.fillText(text, node.x, y);
    if (node.key === selected) {
      context.beginPath();
      context.arc(node.x, node.y, radius + 3.5 * pixel, 0, Math.PI * 2);
      context.lineWidth = 2 * pixel;
      context.strokeStyle = colors.labelForeground;
      context.stroke();
    }
  }

  return <div className="graph-canvas" ref={container} aria-label="Knowledge graph canvas">
    {ready && <ForceGraph<CanvasNode, CanvasLink>
      ref={graph}
      graphData={data}
      nodeId="key"
      {...size}
      backgroundColor={colors.background}
      nodeVal={(node) => nodeTypes[node.kind].size}
      nodeVisibility={(node) => visibleNodes.has(node.key)}
      nodeLabel=""
      nodeCanvasObject={drawNode}
      nodePointerAreaPaint={(node, paintColor, context, scale) => {
        if (node.x === undefined || node.y === undefined) return;
        const radius = dotRadius(node.kind, scale);
        context.beginPath();
        context.arc(node.x, node.y, radius + Math.min(2 / scale, radius * 0.55), 0, Math.PI * 2);
        context.fillStyle = paintColor;
        context.fill();
      }}
      linkVisibility={(link) =>
        visibleRelationships.has(link.relation) && visibleNodes.has(link.sourceKey) && visibleNodes.has(link.targetKey)
      }
      linkColor={(link) => {
        if (selected === link.sourceKey || selected === link.targetKey) return colors.highlightedLink;
        return link.relation === "CHALLENGES" ? colors.challengeLink : colors.link;
      }}
      linkWidth={(link) => selected === link.sourceKey || selected === link.targetKey ? 1.7 : 0.85}
      linkDirectionalArrowLength={(link) => selected === link.sourceKey || selected === link.targetKey ? 3 : 0}
      warmupTicks={80}
      cooldownTicks={90}
      cooldownTime={1200}
      onEngineStop={finishLayout}
      minZoom={minZoom}
      maxZoom={maxZoom}
      enableNodeDrag={false}
      onNodeClick={selectNode}
      onBackgroundClick={clearSelection}
      onNodeHover={(node) => setHovered(node?.key)}
    />}
    {!visibleNodes.size && <p className="graph-empty muted">No node types are visible.</p>}
    <div className="actions-row graph-controls" aria-label="Graph zoom">
      <button aria-label="Zoom out" onClick={() => zoom(0.72)}>−</button>
      <button aria-label="Zoom in" onClick={() => zoom(1.38)}>+</button>
      <button disabled={!visibleNodes.size} onClick={fit}>Fit view</button>
    </div>
  </div>;
}
