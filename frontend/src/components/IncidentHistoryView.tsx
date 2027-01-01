import React, { useEffect, useState } from 'react';
import { ArrowRight, Database, FileText, RefreshCw, Wrench } from 'lucide-react';
import { IncidentRecord } from '../types';

interface IncidentHistoryViewProps {
  incidents: IncidentRecord[];
  storageMode: string;
  onRefresh: () => Promise<void>;
  onOpenPostmortem: (incident: IncidentRecord) => void;
}

export const IncidentHistoryView: React.FC<IncidentHistoryViewProps> = ({
  incidents,
  storageMode,
  onRefresh,
  onOpenPostmortem,
}) => {
  const [selectedId, setSelectedId] = useState<string | null>(
    incidents[0]?.incident_id ?? null,
  );
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (!selectedId && incidents.length > 0) {
      setSelectedId(incidents[0].incident_id);
    }
  }, [incidents, selectedId]);

  const selected =
    incidents.find((item) => item.incident_id === selectedId) ?? incidents[0] ?? null;

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await onRefresh();
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="flex-1 min-h-0 p-4 grid grid-cols-1 lg:grid-cols-12 gap-3 overflow-hidden">
      {/* Left Table */}
      <div className="lg:col-span-7 flex flex-col min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
        <div className="shrink-0 px-3.5 py-2.5 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Database className="w-3.5 h-3.5 text-[#10B981]" />
            <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
              INCIDENT MEMORY ({storageMode === 'atlas' ? 'MONGODB ATLAS' : 'LOCAL MEMORY'})
            </span>
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[11px] text-[#8B95A5] hover:text-[#E2E8F0]"
          >
            <RefreshCw className={`w-3 h-3 ${refreshing ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          {incidents.length === 0 ? (
            <div className="p-8 text-center tabular-mono text-xs text-[#5C6675]">
              No historical incidents recorded yet.
            </div>
          ) : (
            <table className="w-full text-left border-collapse">
              <thead className="sticky top-0 bg-[#0B0E11] border-b border-[#1E242D] tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                <tr>
                  <th className="py-2 px-3">ID</th>
                  <th className="py-2 px-3">Status</th>
                  <th className="py-2 px-3">Root Cause</th>
                  <th className="py-2 px-3">MTTD</th>
                  <th className="py-2 px-3">MTTR</th>
                  <th className="py-2 px-3">Opened (UTC)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1E242D]/60 text-xs">
                {incidents.map((inc) => {
                  const isSel = selected?.incident_id === inc.incident_id;
                  const statusColor =
                    inc.status === 'RESOLVED'
                      ? 'text-[#10B981] bg-[#10B981]/10 border-[#10B981]/40'
                      : inc.status === 'ACKNOWLEDGED'
                        ? 'text-[#E2E8F0] bg-[#64748B]/20 border-[#64748B]/60'
                        : 'text-[#EF4444] bg-[#EF4444]/15 border-[#EF4444]/60';
                  return (
                    <tr
                      key={inc.incident_id}
                      onClick={() => setSelectedId(inc.incident_id)}
                      className={`cursor-pointer transition-colors ${
                        isSel ? 'bg-[#171C24]' : 'hover:bg-[#171C24]/50'
                      }`}
                    >
                      <td className="py-2.5 px-3 tabular-mono font-semibold text-[#E2E8F0]">
                        {inc.incident_id}
                      </td>
                      <td className="py-2.5 px-3">
                        <span
                          className={`px-1.5 py-0.5 rounded-sm border tabular-mono text-[10px] font-semibold ${statusColor}`}
                        >
                          {inc.status}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 tabular-mono text-[#E2E8F0]">
                        {inc.rca?.root_cause_service ?? inc.trigger_service}
                        {inc.rca?.is_canary_fault && (
                          <span className="ml-1.5 px-1 py-0 rounded-sm bg-[#F59E0B]/20 text-[#F59E0B] text-[9px]">
                            CANARY
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 px-3 tabular-mono text-[#8B95A5]">
                        {(inc.mttd_ms / 1000).toFixed(2)}s
                      </td>
                      <td className="py-2.5 px-3 tabular-mono text-[#10B981]">
                        {inc.mttr_ms ? `${(inc.mttr_ms / 1000).toFixed(1)}s` : '—'}
                      </td>
                      <td className="py-2.5 px-3 tabular-mono text-[11px] text-[#8B95A5]">
                        {inc.opened_at.replace('T', ' ').slice(0, 19)}Z
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Right Inspector */}
      <div className="lg:col-span-5 flex flex-col min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
        <div className="shrink-0 px-3.5 py-2.5 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
          <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
            {selected ? `${selected.incident_id} DETAIL` : 'INSPECTOR'}
          </span>
          {selected?.rca && (
            <button
              type="button"
              onClick={() => onOpenPostmortem(selected)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 text-[11px] text-[#E2E8F0]"
            >
              <FileText className="w-3 h-3" />
              View Postmortem
            </button>
          )}
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-3.5">
          {!selected ? (
            <div className="text-xs text-[#5C6675]">
              Select an incident to inspect RCA, investigation trace, and remediation audit.
            </div>
          ) : (
            <>
              {selected.resolution_note && (
                <div className="p-3 rounded-sm bg-[#10B981]/10 border border-[#10B981]/40">
                  <div className="tabular-mono text-[10px] uppercase tracking-wider text-[#10B981] mb-1">
                    Operator Resolution Note (Runbook Memory)
                  </div>
                  <p className="text-xs text-[#E2E8F0]">{selected.resolution_note}</p>
                </div>
              )}

              {selected.remediations && selected.remediations.length > 0 && (
                <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-1.5">
                  <div className="tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    Executed Remediations ({selected.remediations.length})
                  </div>
                  {selected.remediations.map((rem) => (
                    <div
                      key={rem.exec_id}
                      className="p-2 rounded-sm bg-[#12161C] border border-[#1E242D] tabular-mono text-[10.5px] space-y-0.5"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-[#E2E8F0] font-semibold">
                          {rem.action_type} → {rem.target_service}
                        </span>
                        <span
                          className={
                            rem.status === 'VERIFIED_RECOVERED'
                              ? 'text-[#10B981]'
                              : 'text-[#F59E0B]'
                          }
                        >
                          {rem.status}
                        </span>
                      </div>
                      <div className="text-[#8B95A5]">{rem.output_message}</div>
                    </div>
                  ))}
                </div>
              )}

              {selected.investigation_steps && selected.investigation_steps.length > 0 && (
                <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-1.5">
                  <div className="flex items-center gap-1.5 tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    <Wrench className="w-3 h-3 text-[#F59E0B]" />
                    Investigation Trace ({selected.investigation_steps.length} tool calls)
                  </div>
                  {selected.investigation_steps.map((st) => (
                    <div
                      key={st.step_index}
                      className="tabular-mono text-[10px] text-[#CBD5E1]"
                    >
                      <span className="text-[#F59E0B]">{st.tool_name}</span>(
                      {st.arguments_summary}) → {st.finding_summary}
                    </div>
                  ))}
                </div>
              )}

              {selected.rca && (
                <>
                  <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1.5">
                      Blast Radius
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {selected.rca.blast_radius.map((svc, idx) => (
                        <React.Fragment key={`${svc}-${idx}`}>
                          <span className="px-2 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] tabular-mono text-xs text-[#E2E8F0]">
                            {svc}
                          </span>
                          {idx < selected.rca!.blast_radius.length - 1 && (
                            <ArrowRight className="w-3 h-3 text-[#5C6675]" />
                          )}
                        </React.Fragment>
                      ))}
                    </div>
                  </div>

                  <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-1.5">
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      RCA Brief ({selected.rca_model})
                    </div>
                    <p className="text-xs text-[#CBD5E1] leading-relaxed">
                      {selected.rca.summary}
                    </p>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
