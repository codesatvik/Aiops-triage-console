import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Pause, Play, X } from 'lucide-react';
import { LogEntry, LogLevel } from '../types';

interface LogTailConsoleProps {
  logs: LogEntry[];
  serviceFilter: string;
  onServiceFilterChange: (svc: string) => void;
  evidenceLogIds: string[];
  highlightedTraceId: string | null;
  onSelectTraceId: (traceId: string | null) => void;
  focusedLogId: string | null;
}

const SERVICES = ['ALL', 'auth-svc', 'payments-svc', 'db-proxy'];
const LEVELS: ('ALL' | LogLevel)[] = ['ALL', 'INFO', 'WARN', 'ERROR'];

function formatUtcTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toISOString().slice(11, 23);
  } catch {
    return iso.slice(11, 23);
  }
}

export const LogTailConsole: React.FC<LogTailConsoleProps> = ({
  logs,
  serviceFilter,
  onServiceFilterChange,
  evidenceLogIds,
  highlightedTraceId,
  onSelectTraceId,
  focusedLogId,
}) => {
  const [paused, setPaused] = useState(false);
  const [levelFilter, setLevelFilter] = useState<'ALL' | LogLevel>('ALL');
  const [frozenLogs, setFrozenLogs] = useState<LogEntry[]>([]);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const rowRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const evidenceSet = useMemo(() => new Set(evidenceLogIds), [evidenceLogIds]);

  const togglePause = () => {
    if (!paused) {
      setFrozenLogs(logs);
      setPaused(true);
    } else {
      setPaused(false);
    }
  };

  const activeLogs = paused ? frozenLogs : logs;

  const filteredLogs = useMemo(() => {
    return activeLogs.filter((lg) => {
      if (serviceFilter !== 'ALL' && lg.service !== serviceFilter) return false;
      if (levelFilter !== 'ALL' && lg.level !== levelFilter) return false;
      return true;
    });
  }, [activeLogs, serviceFilter, levelFilter]);

  useEffect(() => {
    if (!paused && !focusedLogId && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [filteredLogs, paused, focusedLogId]);

  useEffect(() => {
    if (focusedLogId && rowRefs.current[focusedLogId]) {
      rowRefs.current[focusedLogId]?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      });
    }
  }, [focusedLogId]);

  return (
    <div className="flex flex-col h-full min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
      {/* Toolbar */}
      <div className="shrink-0 px-3 py-2 bg-[#171C24] border-b border-[#1E242D] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
            LIVE LOG TAIL
          </span>
          <button
            type="button"
            onClick={togglePause}
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-sm border tabular-mono text-[11px] transition-colors ${
              paused
                ? 'bg-[#F59E0B]/15 border-[#F59E0B] text-[#F59E0B]'
                : 'bg-[#0B0E11] border-[#1E242D] text-[#8B95A5] hover:text-[#E2E8F0]'
            }`}
          >
            {paused ? <Play className="w-3 h-3" /> : <Pause className="w-3 h-3" />}
            {paused ? 'Resume' : 'Pause'}
          </button>

          {highlightedTraceId && (
            <button
              type="button"
              onClick={() => onSelectTraceId(null)}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#F59E0B]/15 border border-[#F59E0B]/60 tabular-mono text-[11px] text-[#F59E0B]"
            >
              trace: {highlightedTraceId}
              <X className="w-3 h-3" />
            </button>
          )}
        </div>

        {/* Service & Level Filter Pills */}
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-[#0B0E11] border border-[#1E242D] rounded-sm p-0.5">
            {SERVICES.map((svc) => (
              <button
                key={svc}
                type="button"
                onClick={() => onServiceFilterChange(svc)}
                className={`px-2 py-0.5 rounded-sm tabular-mono text-[10px] transition-colors ${
                  serviceFilter === svc
                    ? 'bg-[#171C24] text-[#E2E8F0] font-semibold'
                    : 'text-[#8B95A5] hover:text-[#E2E8F0]'
                }`}
              >
                {svc}
              </button>
            ))}
          </div>

          <div className="flex items-center bg-[#0B0E11] border border-[#1E242D] rounded-sm p-0.5">
            {LEVELS.map((lvl) => (
              <button
                key={lvl}
                type="button"
                onClick={() => setLevelFilter(lvl)}
                className={`px-2 py-0.5 rounded-sm tabular-mono text-[10px] transition-colors ${
                  levelFilter === lvl
                    ? 'bg-[#171C24] text-[#E2E8F0] font-semibold'
                    : 'text-[#8B95A5] hover:text-[#E2E8F0]'
                }`}
              >
                {lvl}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Column Header */}
      <div className="shrink-0 px-3 py-1 bg-[#0B0E11] border-b border-[#1E242D] flex items-center gap-2 tabular-mono text-[10px] uppercase tracking-wider text-[#5C6675]">
        <span className="w-[74px] shrink-0">UTC</span>
        <span className="w-[42px] shrink-0">LVL</span>
        <span className="w-[92px] shrink-0">SERVICE</span>
        <span className="w-[108px] shrink-0">TRACE_ID</span>
        <span className="w-[82px] shrink-0 text-right">STAT / MS</span>
        <span className="flex-1 min-w-0 pl-2">MESSAGE</span>
      </div>

      {/* Log Stream Well */}
      <div
        ref={scrollRef}
        className="flex-1 min-h-0 overflow-y-auto bg-[#0B0E11] divide-y divide-[#1E242D]/50"
      >
        {filteredLogs.length === 0 ? (
          <div className="h-full flex items-center justify-center tabular-mono text-xs text-[#5C6675]">
            Awaiting telemetry stream...
          </div>
        ) : (
          filteredLogs.map((lg) => {
            const isEvidence = evidenceSet.has(lg.log_id);
            const isTraceMatch = highlightedTraceId === lg.trace_id;
            const isFocused = focusedLogId === lg.log_id;

            const gutterColor =
              lg.level === 'ERROR'
                ? '#EF4444'
                : lg.level === 'WARN'
                  ? '#F59E0B'
                  : '#10B981';

            const levelColor =
              lg.level === 'ERROR'
                ? 'text-[#EF4444]'
                : lg.level === 'WARN'
                  ? 'text-[#F59E0B]'
                  : 'text-[#10B981]';

            let rowBg = 'hover:bg-[#12161C]';
            if (isFocused) {
              rowBg = 'bg-[#F59E0B]/20';
            } else if (isEvidence) {
              rowBg = 'bg-[#F59E0B]/10 hover:bg-[#F59E0B]/15';
            } else if (isTraceMatch) {
              rowBg = 'bg-[#171C24] ring-1 ring-inset ring-[#F59E0B]/50';
            } else if (lg.level === 'ERROR') {
              rowBg = 'bg-[#EF4444]/[0.04] hover:bg-[#EF4444]/[0.08]';
            }

            return (
              <div
                key={lg.log_id}
                ref={(el) => {
                  rowRefs.current[lg.log_id] = el;
                }}
                style={{ borderLeft: `3px solid ${gutterColor}` }}
                className={`px-2.5 py-1.5 flex items-start gap-2 tabular-mono text-[11px] leading-snug transition-colors ${rowBg}`}
              >
                <span className="w-[74px] shrink-0 text-[#5C6675]">
                  {formatUtcTime(lg.timestamp)}
                </span>

                <span className={`w-[42px] shrink-0 font-semibold ${levelColor}`}>
                  {lg.level}
                </span>

                <span className="w-[92px] shrink-0 text-[#E2E8F0] truncate">
                  {lg.service}
                </span>

                <button
                  type="button"
                  onClick={() =>
                    onSelectTraceId(isTraceMatch ? null : lg.trace_id)
                  }
                  title="Click to cross-highlight this trace across all services"
                  className={`w-[108px] shrink-0 text-left truncate px-1 rounded-sm transition-colors ${
                    isTraceMatch
                      ? 'bg-[#F59E0B]/25 text-[#F59E0B] font-semibold'
                      : 'text-[#8B95A5] hover:text-[#E2E8F0] hover:bg-[#171C24]'
                  }`}
                >
                  {lg.trace_id}
                </button>

                <span
                  className={`w-[82px] shrink-0 text-right ${
                    lg.http_status >= 500
                      ? 'text-[#EF4444]'
                      : lg.latency_ms >= 250
                        ? 'text-[#F59E0B]'
                        : 'text-[#8B95A5]'
                  }`}
                >
                  {lg.http_status}·{lg.latency_ms.toFixed(0)}ms
                </span>

                <div className="flex-1 min-w-0 pl-2 text-[#E2E8F0] break-words">
                  {isEvidence && (
                    <span
                      data-testid="rca-evidence-tag"
                      className="inline-block mr-1.5 px-1.5 py-0 rounded-sm bg-[#F59E0B]/20 border border-[#F59E0B]/70 text-[#F59E0B] text-[10px] font-semibold align-middle"
                    >
                      [RCA EVIDENCE]
                    </span>
                  )}
                  <span className={lg.level === 'INFO' ? 'text-[#CBD5E1]' : 'text-[#E2E8F0]'}>
                    {lg.message}
                  </span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
