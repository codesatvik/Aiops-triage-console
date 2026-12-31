import React from 'react';
import { GitCommit } from 'lucide-react';
import { ServiceMetrics } from '../types';

interface ServiceHealthStripProps {
  services: ServiceMetrics[];
  selectedServiceFilter: string;
  onSelectService: (svc: string) => void;
}

const Sparkline: React.FC<{ data: number[]; stroke: string }> = ({ data, stroke }) => {
  const width = 128;
  const height = 28;
  const points = data.length >= 2 ? data : [18, 20, 19, 21];
  const maxVal = Math.max(...points, 60);
  const minVal = 0;
  const span = Math.max(maxVal - minVal, 1);

  const coords = points
    .map((val, idx) => {
      const x = (idx / Math.max(points.length - 1, 1)) * (width - 4) + 2;
      const y = height - 3 - ((val - minVal) / span) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="shrink-0 overflow-visible"
      aria-label="Latency sparkline"
    >
      <line
        x1="0"
        y1={height - 3}
        x2={width}
        y2={height - 3}
        stroke="#1E242D"
        strokeWidth="1"
      />
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth="1.5"
        strokeLinejoin="round"
        strokeLinecap="round"
        points={coords}
      />
    </svg>
  );
};

export const ServiceHealthStrip: React.FC<ServiceHealthStripProps> = ({
  services,
  selectedServiceFilter,
  onSelectService,
}) => {
  return (
    <section
      aria-label="Microservice Fleet Health"
      className="shrink-0 px-4 py-2.5 bg-[#0B0E11] border-b border-[#1E242D]"
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {services.map((svc) => {
          const isCrit = svc.status === 'CRITICAL';
          const isDeg = svc.status === 'DEGRADED';
          const isSelected = selectedServiceFilter === svc.service;

          const accentColor = isCrit ? '#EF4444' : isDeg ? '#F59E0B' : '#10B981';
          const borderClass = isCrit
            ? 'border-[#EF4444]/60'
            : isDeg
              ? 'border-[#F59E0B]/50'
              : isSelected
                ? 'border-[#E2E8F0]/50'
                : 'border-[#1E242D]';

          return (
            <button
              key={svc.service}
              type="button"
              onClick={() =>
                onSelectService(isSelected ? 'ALL' : svc.service)
              }
              className={`text-left bg-[#12161C] border ${borderClass} rounded-sm px-3.5 py-2.5 transition-colors hover:bg-[#171C24]`}
            >
              {/* Top row: service name + deploy SHA + status */}
              <div className="flex items-center justify-between gap-2 mb-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span
                    className={`w-2 h-2 rounded-full shrink-0 ${
                      isCrit ? 'animate-pulse' : ''
                    }`}
                    style={{ backgroundColor: accentColor }}
                  />
                  <span className="tabular-mono text-xs font-semibold text-[#E2E8F0] truncate">
                    {svc.service}
                  </span>
                  <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] tabular-mono text-[10px] text-[#8B95A5]">
                    <GitCommit className="w-2.5 h-2.5" />#{svc.deploy_sha}
                  </span>
                </div>

                <span
                  className="tabular-mono text-[10px] font-semibold tracking-wider"
                  style={{ color: accentColor }}
                >
                  {svc.status}
                </span>
              </div>

              {/* Bottom row: p95 / err% / mem% + inline SVG sparkline */}
              <div className="flex items-end justify-between gap-3">
                <div className="flex items-center gap-4">
                  <div>
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      p95
                    </div>
                    <div
                      className={`tabular-mono text-sm font-semibold ${
                        svc.p95_ms >= 250
                          ? 'text-[#EF4444]'
                          : svc.p95_ms >= 90
                            ? 'text-[#F59E0B]'
                            : 'text-[#E2E8F0]'
                      }`}
                    >
                      {svc.p95_ms.toFixed(0)}
                      <span className="text-[10px] font-normal text-[#8B95A5] ml-0.5">
                        ms
                      </span>
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      err %
                    </div>
                    <div
                      className={`tabular-mono text-sm font-semibold ${
                        svc.error_rate_pct >= 15
                          ? 'text-[#EF4444]'
                          : svc.error_rate_pct > 0
                            ? 'text-[#F59E0B]'
                            : 'text-[#E2E8F0]'
                      }`}
                    >
                      {svc.error_rate_pct.toFixed(1)}%
                    </div>
                  </div>

                  <div>
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      mem
                    </div>
                    <div
                      className={`tabular-mono text-sm font-semibold ${
                        svc.mem_pct >= 92
                          ? 'text-[#EF4444]'
                          : svc.mem_pct >= 78
                            ? 'text-[#F59E0B]'
                            : 'text-[#E2E8F0]'
                      }`}
                    >
                      {svc.mem_pct.toFixed(0)}%
                    </div>
                  </div>
                </div>

                <Sparkline data={svc.sparkline} stroke={accentColor} />
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
};
