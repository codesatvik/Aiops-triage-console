import React, { useEffect, useState } from 'react';
import { Cpu, GitBranch, Network, RefreshCw, Server } from 'lucide-react';
import { IncidentRecord, TopologySnapshot, TraceSummary } from '../types';
import { TopologyMap } from './TopologyMap';

interface TopologyTracesViewProps {
  topology: TopologySnapshot | null;
  activeIncident: IncidentRecord | null;
  onFetchTraces: () => Promise<TraceSummary[]>;
  onInspectTrace: (traceId: string) => void;
  onFetchDiagnostics: (service: string) => Promise<Record<string, unknown> | null>;
}

export const TopologyTracesView: React.FC<TopologyTracesViewProps> = ({
  topology,
  activeIncident,
  onFetchTraces,
  onInspectTrace,
  onFetchDiagnostics,
}) => {
  const [selectedService, setSelectedService] = useState<string>('db-proxy');
  const [diagnostics, setDiagnostics] = useState<Record<string, unknown> | null>(null);
  const [diagLoading, setDiagLoading] = useState(false);
  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [tracesLoading, setTracesLoading] = useState(false);

  const loadTraces = async () => {
    setTracesLoading(true);
    try {
      const list = await onFetchTraces();
      setTraces(list);
    } finally {
      setTracesLoading(false);
    }
  };

  const loadDiag = async (svc: string) => {
    if (!svc || svc === 'ALL') return;
    setDiagLoading(true);
    try {
      const data = await onFetchDiagnostics(svc);
      setDiagnostics(data);
    } finally {
      setDiagLoading(false);
    }
  };

  useEffect(() => {
    void loadTraces();
    const timer = setInterval(() => void loadTraces(), 4000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (selectedService && selectedService !== 'ALL') {
      void loadDiag(selectedService);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedService]);

  const diffObj = diagnostics?.recent_deploy_diff as
    | { sha?: string; summary?: string; diff_lines?: string[] }
    | null
    | undefined;

  return (
    <div className="flex-1 min-h-0 p-3 grid grid-cols-1 lg:grid-cols-12 gap-3 overflow-hidden">
      {/* Top/Left: Full Interactive Topology Map + Live Runtime Diagnostics */}
      <div className="lg:col-span-8 flex flex-col gap-3 min-h-0">
        <div className="flex-1 min-h-0 flex flex-col bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
          <div className="shrink-0 px-3.5 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Network className="w-3.5 h-3.5 text-[#10B981]" />
              <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
                LIVE SERVICE DEPENDENCY DAG (CLICK NODE TO PROBE RUNTIME)
              </span>
            </div>
            <span className="tabular-mono text-[10px] text-[#8B95A5]">
              7 SERVICES · 7 EDGES
            </span>
          </div>

          <div className="flex-1 min-h-0">
            <TopologyMap
              topology={topology}
              selectedService={selectedService}
              blastRadius={activeIncident?.rca?.blast_radius}
              rootCauseService={activeIncident?.rca?.root_cause_service}
              onSelectService={(svc) => setSelectedService(svc === 'ALL' ? 'api-gateway' : svc)}
            />
          </div>
        </div>

        {/* Live Node Runtime Inspector */}
        <div className="shrink-0 h-52 flex flex-col bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
          <div className="shrink-0 px-3.5 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Server className="w-3.5 h-3.5 text-[#F59E0B]" />
              <span className="tabular-mono text-xs font-semibold text-[#E2E8F0]">
                RUNTIME PROBE: {selectedService}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void loadDiag(selectedService)}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[10px] text-[#8B95A5] hover:text-[#E2E8F0]"
            >
              <RefreshCw className={`w-3 h-3 ${diagLoading ? 'animate-spin' : ''}`} />
              Re-probe
            </button>
          </div>

          <div className="flex-1 min-h-0 overflow-y-auto p-3 grid grid-cols-1 md:grid-cols-2 gap-3 bg-[#0B0E11]">
            {diagnostics ? (
              <>
                <div className="space-y-1.5">
                  <div className="flex items-center gap-1.5 tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    <Cpu className="w-3 h-3" />
                    Container Diagnostics (/diagnostics)
                  </div>
                  <pre className="p-2.5 rounded-sm bg-[#12161C] border border-[#1E242D] tabular-mono text-[10.5px] text-[#CBD5E1] overflow-x-auto leading-relaxed">
                    {JSON.stringify(
                      Object.fromEntries(
                        Object.entries(diagnostics).filter(([k]) => k !== 'recent_deploy_diff'),
                      ),
                      null,
                      2,
                    )}
                  </pre>
                </div>

                <div className="space-y-1.5">
                  <div className="tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    Recent Deploy Diff
                  </div>
                  {diffObj && diffObj.diff_lines ? (
                    <div className="p-2.5 rounded-sm bg-[#12161C] border border-[#F59E0B]/40 space-y-1">
                      <div className="tabular-mono text-[11px] text-[#F59E0B] font-semibold">
                        #{diffObj.sha} — {diffObj.summary}
                      </div>
                      <pre className="tabular-mono text-[10px] overflow-x-auto leading-snug">
                        {diffObj.diff_lines.map((line, i) => (
                          <div
                            key={i}
                            className={
                              line.startsWith('+') && !line.startsWith('+++')
                                ? 'text-[#10B981]'
                                : line.startsWith('-') && !line.startsWith('---')
                                  ? 'text-[#EF4444]'
                                  : 'text-[#8B95A5]'
                            }
                          >
                            {line}
                          </div>
                        ))}
                      </pre>
                    </div>
                  ) : (
                    <div className="p-3 rounded-sm bg-[#12161C] border border-[#1E242D] tabular-mono text-[11px] text-[#5C6675]">
                      No recent code or configuration diff on {selectedService}.
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="tabular-mono text-xs text-[#5C6675]">
                Click any node in the topology map to inspect live container diagnostics.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Right: Distributed Traces List */}
      <div className="lg:col-span-4 flex flex-col min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
        <div className="shrink-0 px-3.5 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <GitBranch className="w-3.5 h-3.5 text-[#F59E0B]" />
            <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
              DISTRIBUTED TRACES
            </span>
          </div>
          <button
            type="button"
            onClick={() => void loadTraces()}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[10px] text-[#8B95A5]"
          >
            <RefreshCw className={`w-3 h-3 ${tracesLoading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-[#1E242D]/60 bg-[#0B0E11]">
          {traces.length === 0 ? (
            <div className="p-6 text-center tabular-mono text-xs text-[#5C6675]">
              Collecting multi-hop traces...
            </div>
          ) : (
            traces.map((tr) => (
              <button
                key={tr.trace_id}
                type="button"
                onClick={() => onInspectTrace(tr.trace_id)}
                className="w-full text-left px-3 py-2.5 hover:bg-[#171C24] transition-colors space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span
                      className={`w-2 h-2 rounded-full shrink-0 ${
                        tr.has_error ? 'bg-[#EF4444]' : 'bg-[#10B981]'
                      }`}
                    />
                    <span className="tabular-mono text-xs font-semibold text-[#E2E8F0] truncate">
                      {tr.trace_id}
                    </span>
                    {tr.has_canary && (
                      <span className="px-1 py-0 rounded-sm bg-[#F59E0B]/20 border border-[#F59E0B]/60 tabular-mono text-[9px] text-[#F59E0B]">
                        CANARY
                      </span>
                    )}
                  </div>
                  <span
                    className={`tabular-mono text-xs font-semibold shrink-0 ${
                      tr.has_error
                        ? 'text-[#EF4444]'
                        : tr.duration_ms >= 250
                          ? 'text-[#F59E0B]'
                          : 'text-[#10B981]'
                    }`}
                  >
                    {tr.duration_ms.toFixed(0)}ms
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2 tabular-mono text-[10px] text-[#8B95A5]">
                  <span className="truncate">{tr.services.join(' → ')}</span>
                  <span className="shrink-0">{tr.span_count} spans</span>
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
