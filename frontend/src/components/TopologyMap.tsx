import React from 'react';
import { TopologyNodeMetric, TopologySnapshot } from '../types';

interface TopologyMapProps {
  topology: TopologySnapshot | null;
  selectedService: string;
  blastRadius?: string[];
  rootCauseService?: string;
  compact?: boolean;
  onSelectService: (service: string) => void;
}

const NODE_W = 148;
const NODE_H = 66;

function statusColor(status: 'HEALTHY' | 'DEGRADED' | 'CRITICAL'): string {
  if (status === 'CRITICAL') return '#EF4444';
  if (status === 'DEGRADED') return '#F59E0B';
  return '#10B981';
}

export const TopologyMap: React.FC<TopologyMapProps> = ({
  topology,
  selectedService,
  blastRadius = [],
  rootCauseService,
  compact = false,
  onSelectService,
}) => {
  if (!topology || topology.nodes.length === 0) {
    return (
      <div className="h-full flex items-center justify-center tabular-mono text-xs text-[#5C6675]">
        Awaiting service topology telemetry...
      </div>
    );
  }

  const nodeMap = new Map<string, TopologyNodeMetric>();
  topology.nodes.forEach((n) => nodeMap.set(n.service, n));

  const blastSet = new Set(blastRadius);

  return (
    <div
      data-testid="topology-map"
      className="w-full h-full bg-[#0B0E11] relative overflow-hidden select-none"
    >
      <svg
        viewBox="0 0 1000 385"
        preserveAspectRatio="xMidYMid meet"
        className={`w-full ${compact ? 'h-[190px]' : 'h-full min-h-[340px]'}`}
        aria-label="Live Microservice Dependency Topology"
      >
        <defs>
          <marker
            id="arrow-healthy"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155" />
          </marker>
          <marker
            id="arrow-degraded"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#F59E0B" />
          </marker>
          <marker
            id="arrow-critical"
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#EF4444" />
          </marker>
        </defs>

        {/* Subtle matte grid */}
        <pattern id="sre-grid" width="32" height="32" patternUnits="userSpaceOnUse">
          <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#141921" strokeWidth="1" />
        </pattern>
        <rect width="1000" height="385" fill="url(#sre-grid)" />

        {/* Tier column guide labels */}
        <text x="95" y="20" textAnchor="middle" fill="#475569" fontSize="10" className="tabular-mono">
          INGRESS
        </text>
        <text x="325" y="20" textAnchor="middle" fill="#475569" fontSize="10" className="tabular-mono">
          ORCHESTRATION &amp; AUTH
        </text>
        <text x="590" y="20" textAnchor="middle" fill="#475569" fontSize="10" className="tabular-mono">
          DOMAIN &amp; CACHE
        </text>
        <text x="855" y="20" textAnchor="middle" fill="#475569" fontSize="10" className="tabular-mono">
          DATA PROXY
        </text>

        {/* Dependency Edges */}
        {topology.edges.map((edge) => {
          const src = nodeMap.get(edge.source);
          const dst = nodeMap.get(edge.target);
          if (!src || !dst) return null;

          const x1 = src.x + NODE_W / 2;
          const y1 = src.y;
          const x2 = dst.x - NODE_W / 2 - 4;
          const y2 = dst.y;
          const cx = (x1 + x2) / 2;
          const d = `M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`;

          const onBlastPath = blastSet.has(edge.source) && blastSet.has(edge.target);
          const stroke =
            edge.status === 'CRITICAL'
              ? '#EF4444'
              : edge.status === 'DEGRADED' || onBlastPath
                ? '#F59E0B'
                : '#2C3542';
          const marker =
            edge.status === 'CRITICAL'
              ? 'url(#arrow-critical)'
              : edge.status === 'DEGRADED' || onBlastPath
                ? 'url(#arrow-degraded)'
                : 'url(#arrow-healthy)';

          const midX = (x1 + x2) / 2;
          const midY = (y1 + y2) / 2 - 7;

          return (
            <g key={`${edge.source}-${edge.target}`}>
              <path
                d={d}
                fill="none"
                stroke={stroke}
                strokeWidth={edge.status === 'CRITICAL' || onBlastPath ? 2.2 : 1.4}
                strokeDasharray={edge.status === 'CRITICAL' || onBlastPath ? '6 4' : undefined}
                markerEnd={marker}
              />
              {!compact && (
                <g transform={`translate(${midX}, ${midY})`}>
                  <rect
                    x="-36"
                    y="-9"
                    width="72"
                    height="15"
                    rx="2"
                    fill="#0B0E11"
                    stroke="#1E242D"
                    strokeWidth="0.8"
                  />
                  <text
                    x="0"
                    y="2"
                    textAnchor="middle"
                    fill={edge.error_rate_pct > 0 ? '#EF4444' : '#8B95A5'}
                    fontSize="9"
                    className="tabular-mono"
                  >
                    {edge.avg_latency_ms.toFixed(0)}ms · {edge.error_rate_pct.toFixed(0)}%
                  </text>
                </g>
              )}
            </g>
          );
        })}

        {/* Service Nodes */}
        {topology.nodes.map((node) => {
          const accent = statusColor(node.status);
          const isRoot = rootCauseService === node.service;
          const isSelected = selectedService === node.service;
          const inBlast = blastSet.has(node.service);

          const x = node.x - NODE_W / 2;
          const y = node.y - NODE_H / 2;

          const borderStroke = isRoot
            ? '#EF4444'
            : isSelected
              ? '#E2E8F0'
              : node.status === 'CRITICAL'
                ? '#EF4444'
                : node.status === 'DEGRADED' || inBlast
                  ? '#F59E0B'
                  : '#1E242D';

          return (
            <g
              key={node.service}
              role="button"
              tabIndex={0}
              aria-label={`Inspect ${node.service} (${node.status})`}
              transform={`translate(${x}, ${y})`}
              onClick={() => onSelectService(isSelected ? 'ALL' : node.service)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelectService(isSelected ? 'ALL' : node.service);
                }
              }}
              className="cursor-pointer focus:outline-none"
            >
              <rect
                width={NODE_W}
                height={NODE_H}
                rx="3"
                fill={isSelected ? '#171C24' : '#12161C'}
                stroke={borderStroke}
                strokeWidth={isRoot || isSelected ? 2 : 1.2}
              />
              {/* Left status bar */}
              <rect width="3.5" height={NODE_H} rx="1" fill={accent} />

              {/* Root / Canary top badges */}
              {isRoot && (
                <g transform="translate(86, -9)">
                  <rect width="58" height="15" rx="2" fill="#EF4444" />
                  <text
                    x="29"
                    y="10.5"
                    textAnchor="middle"
                    fill="#0B0E11"
                    fontSize="8.5"
                    fontWeight="700"
                    className="tabular-mono"
                  >
                    ROOT CAUSE
                  </text>
                </g>
              )}

              {!isRoot && node.canary_pct > 0 && (
                <g transform="translate(76, -9)">
                  <rect width="68" height="15" rx="2" fill="#F59E0B" />
                  <text
                    x="34"
                    y="10.5"
                    textAnchor="middle"
                    fill="#0B0E11"
                    fontSize="8.5"
                    fontWeight="700"
                    className="tabular-mono"
                  >
                    CANARY {node.canary_pct}%
                  </text>
                </g>
              )}

              {/* Service Name & SHA */}
              <circle cx="14" cy="17" r="3.5" fill={accent} />
              <text
                x="23"
                y="20"
                fill="#E2E8F0"
                fontSize="11"
                fontWeight="600"
                className="tabular-mono"
              >
                {node.service}
              </text>

              <text x="12" y="36" fill="#8B95A5" fontSize="9.5" className="tabular-mono">
                #{node.deploy_sha} · {node.replicas}x
                {node.circuit_breaker_open ? ' · CB' : ''}
              </text>

              {/* Live Metrics Row */}
              <text
                x="12"
                y="54"
                fill={node.p95_ms >= 250 ? '#EF4444' : node.p95_ms >= 100 ? '#F59E0B' : '#CBD5E1'}
                fontSize="10"
                fontWeight="600"
                className="tabular-mono"
              >
                p95 {node.p95_ms.toFixed(0)}ms
              </text>

              <text
                x={NODE_W - 10}
                y="54"
                textAnchor="end"
                fill={
                  node.error_rate_pct >= 15
                    ? '#EF4444'
                    : node.error_rate_pct > 0
                      ? '#F59E0B'
                      : '#10B981'
                }
                fontSize="10"
                fontWeight="600"
                className="tabular-mono"
              >
                {node.error_rate_pct.toFixed(1)}% err
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};
