import React from 'react';
import { GitCommit } from 'lucide-react';
import { ServiceMetrics } from '../types';

interface ServiceHealthStripProps {
  services: ServiceMetrics[];
  selectedServiceFilter: string;
  onSelectService: (svc: string) => void;
}

const Sparkline: React.FC<{ data: number[]; stroke: string }> = ({ data, stroke }) => {
  const width = 64;
  const height = 22;
  const points = data.length >= 2 ? data : [18, 20, 19, 21];
  const maxVal = Math.max(...points, 60);
  const span = Math.max(maxVal, 1);

  const coords = points
    .map((val, idx) => {
      const x = (idx / Math.max(points.length - 1, 1)) * (width - 2) + 1;
      const y = height - 2 - (val / span) * (height - 4);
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
      className="shrink-0 px-3 py-2 bg-[#0B0E11] border-b border-[#1E242D]"
    >
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-2">
        {services.map((svc) => {
          const isCrit = svc.status === 'CRITICAL';
          const isDeg = svc.status === 'DEGRADED';
          const isSelected = selectedServiceFilter === svc.service;

          const accentColor = isCrit ? '#EF4444' : isDeg ? '#F59E0B' : '#10B981';
          const borderClass = isCrit
            ? 'border-[#EF4444]/65'
            : isDeg
              ? 'border-[#F59E0B]/55'
              : isSelected
                ? 'border-[#E2E8F0]/60'
                : 'border-[#1E242D]';

          return (
            <button
              key={svc.service}
              type="button"
              onClick={() => onSelectService(isSelected ? 'ALL' : svc.service)}
              className={`text-left bg-[#12161C] border ${borderClass} rounded-sm px-2.5 py-2 transition-colors hover:bg-[#171C24]`}
            >
              {/* Top row */}
              <div className="flex items-center justify-between gap-1 mb-1">
                <div className="flex items-center gap-1.5 min-w-0">
                  <span
                    className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                      isCrit ? 'animate-pulse' : ''
                    }`}
                    style={{ backgroundColor: accentColor }}
                  />
                  <span className="tabular-mono text-[11px] font-semibold text-[#E2E8F0] truncate">
                    {svc.service}
                  </span>
                </div>
                {(svc.canary_pct ?? 0) > 0 ? (
                  <span className="px-1 py-0 rounded-sm bg-[#F59E0B]/20 border border-[#F59E0B]/60 tabular-mono text-[8.5px] font-bold text-[#F59E0B] shrink-0">
                    CNY {svc.canary_pct}%
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-0.5 tabular-mono text-[9.5px] text-[#5C6675] shrink-0">
                    <GitCommit className="w-2.5 h-2.5" />
                    {svc.deploy_sha.slice(0, 6)}
                  </span>
                )}
              </div>

              {/* Bottom row */}
              <div className="flex items-end justify-between gap-1.5">
                <div className="flex items-center gap-2.5">
                  <div>
                    <div className="text-[9px] uppercase text-[#5C6675]">p95</div>
                    <div
                      className={`tabular-mono text-xs font-semibold ${
                        svc.p95_ms >= 250
                          ? 'text-[#EF4444]'
                          : svc.p95_ms >= 100
                            ? 'text-[#F59E0B]'
                            : 'text-[#E2E8F0]'
                      }`}
                    >
                      {svc.p95_ms.toFixed(0)}
                      <span className="text-[9px] font-normal text-[#8B95A5]">ms</span>
                    </div>
                  </div>

                  <div>
                    <div className="text-[9px] uppercase text-[#5C6675]">err</div>
                    <div
                      className={`tabular-mono text-xs font-semibold ${
                        svc.error_rate_pct >= 15
                          ? 'text-[#EF4444]'
                          : svc.error_rate_pct > 0
                            ? 'text-[#F59E0B]'
                            : 'text-[#10B981]'
                      }`}
                    >
                      {svc.error_rate_pct.toFixed(0)}%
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
