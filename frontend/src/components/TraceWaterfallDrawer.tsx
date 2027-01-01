import React from 'react';
import { AlertTriangle, Clock, GitBranch, Layers, X } from 'lucide-react';
import { TraceDetail } from '../types';

interface TraceWaterfallDrawerProps {
  trace: TraceDetail | null;
  loading: boolean;
  onClose: () => void;
  onFocusLogId?: (logId: string) => void;
}

export const TraceWaterfallDrawer: React.FC<TraceWaterfallDrawerProps> = ({
  trace,
  loading,
  onClose,
  onFocusLogId,
}) => {
  if (!trace && !loading) return null;

  const totalMs = Math.max(trace?.total_duration_ms ?? 1, 1);

  return (
    <div
      data-testid="trace-waterfall-drawer"
      className="fixed inset-0 z-50 flex justify-end bg-black/70"
      role="dialog"
      aria-modal="true"
      aria-label="Distributed Trace Waterfall"
    >
      <div className="w-full max-w-3xl h-full bg-[#12161C] border-l border-[#1E242D] flex flex-col">
        {/* Header */}
        <div className="shrink-0 px-5 py-3.5 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <GitBranch className="w-4 h-4 text-[#F59E0B] shrink-0" />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="tabular-mono text-sm font-semibold text-[#E2E8F0] truncate">
                  {trace ? trace.trace_id : 'Loading trace...'}
                </span>
                {trace?.has_error && (
                  <span className="px-1.5 py-0.5 rounded-sm bg-[#EF4444]/15 border border-[#EF4444]/60 tabular-mono text-[10px] font-semibold text-[#EF4444]">
                    ERROR TRACE
                  </span>
                )}
              </div>
              {trace && (
                <div className="tabular-mono text-[11px] text-[#8B95A5] flex items-center gap-3 mt-0.5">
                  <span>{trace.spans.length} spans</span>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    {trace.total_duration_ms.toFixed(1)}ms total
                  </span>
                  <span>root: {trace.root_service}</span>
                </div>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close trace drawer"
            className="p-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] text-[#8B95A5] hover:text-[#E2E8F0]"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {loading || !trace ? (
            <div className="p-8 text-center tabular-mono text-xs text-[#8B95A5]">
              Reconstructing distributed span waterfall...
            </div>
          ) : (
            <>
              {/* Waterfall Timeline Card */}
              <div className="bg-[#0B0E11] border border-[#1E242D] rounded-sm overflow-hidden">
                {/* Ruler header */}
                <div className="px-3 py-2 bg-[#171C24] border-b border-[#1E242D] grid grid-cols-12 gap-2 tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  <div className="col-span-5">Service &amp; Operation</div>
                  <div className="col-span-7 flex justify-between">
                    <span>0ms</span>
                    <span>{(totalMs * 0.25).toFixed(0)}ms</span>
                    <span>{(totalMs * 0.5).toFixed(0)}ms</span>
                    <span>{(totalMs * 0.75).toFixed(0)}ms</span>
                    <span>{totalMs.toFixed(0)}ms</span>
                  </div>
                </div>

                {/* Spans */}
                <div className="divide-y divide-[#1E242D]/60">
                  {trace.spans.map((span) => {
                    const leftPct = Math.min(96, Math.max(0, (span.start_offset_ms / totalMs) * 100));
                    const widthPct = Math.min(
                      100 - leftPct,
                      Math.max(2.5, (span.duration_ms / totalMs) * 100),
                    );
                    const isErr = span.level === 'ERROR' || span.http_status >= 500;
                    const isWarn = !isErr && (span.level === 'WARN' || span.duration_ms >= 250);
                    const barColor = isErr ? '#EF4444' : isWarn ? '#F59E0B' : '#10B981';

                    return (
                      <div
                        key={span.span_id}
                        className={`px-3 py-2.5 grid grid-cols-12 gap-2 items-center ${
                          isErr ? 'bg-[#EF4444]/[0.05]' : ''
                        }`}
                      >
                        <div className="col-span-5 min-w-0 pr-2">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span
                              className="w-2 h-2 rounded-full shrink-0"
                              style={{ backgroundColor: barColor }}
                            />
                            <span className="tabular-mono text-xs font-semibold text-[#E2E8F0]">
                              {span.service}
                            </span>
                            {span.is_canary && (
                              <span className="px-1 py-0 rounded-sm bg-[#F59E0B]/20 border border-[#F59E0B]/60 tabular-mono text-[9px] font-bold text-[#F59E0B]">
                                CANARY
                              </span>
                            )}
                            {span.retries > 0 && (
                              <span className="px-1 py-0 rounded-sm bg-[#EF4444]/15 border border-[#EF4444]/50 tabular-mono text-[9px] text-[#EF4444]">
                                {span.retries} retries
                              </span>
                            )}
                          </div>
                          <div className="tabular-mono text-[10px] text-[#8B95A5] truncate mt-0.5">
                            {span.operation} · #{span.deploy_sha} · {span.pod_name}
                          </div>
                        </div>

                        <div className="col-span-7">
                          <div className="relative h-6 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
                            <div
                              style={{
                                left: `${leftPct}%`,
                                width: `${widthPct}%`,
                                backgroundColor: barColor,
                              }}
                              className="absolute top-1 bottom-1 rounded-[2px] opacity-85"
                            />
                            <span className="absolute right-1.5 top-0.5 tabular-mono text-[10px] font-semibold text-[#E2E8F0] drop-shadow">
                              {span.http_status} · {span.duration_ms.toFixed(1)}ms
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Correlated Raw Logs */}
              <div className="space-y-2">
                <div className="flex items-center gap-1.5 tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  <Layers className="w-3.5 h-3.5" />
                  Span Log Payloads ({trace.logs.length})
                </div>
                <div className="space-y-1.5">
                  {trace.logs.map((lg) => {
                    const isErr = lg.level === 'ERROR' || lg.http_status >= 500;
                    return (
                      <div
                        key={lg.log_id}
                        className="p-2.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-1"
                      >
                        <div className="flex items-center justify-between gap-2 tabular-mono text-[10px]">
                          <div className="flex items-center gap-2">
                            <span
                              className={
                                isErr
                                  ? 'text-[#EF4444] font-semibold'
                                  : lg.level === 'WARN'
                                    ? 'text-[#F59E0B] font-semibold'
                                    : 'text-[#10B981]'
                              }
                            >
                              {lg.level}
                            </span>
                            <span className="text-[#E2E8F0] font-semibold">{lg.service}</span>
                            <span className="text-[#5C6675]">{lg.log_id}</span>
                          </div>
                          {onFocusLogId && (
                            <button
                              type="button"
                              onClick={() => {
                                onFocusLogId(lg.log_id);
                                onClose();
                              }}
                              className="px-1.5 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#8B95A5]/60 text-[#8B95A5] hover:text-[#E2E8F0]"
                            >
                              Locate in Tail
                            </button>
                          )}
                        </div>
                        <div className="tabular-mono text-[11px] text-[#CBD5E1] break-words">
                          {isErr && (
                            <AlertTriangle className="w-3 h-3 text-[#EF4444] inline mr-1.5 -mt-0.5" />
                          )}
                          {lg.message}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
