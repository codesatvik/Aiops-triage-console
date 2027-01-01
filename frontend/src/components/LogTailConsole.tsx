import React, { useEffect, useMemo, useRef, useState } from 'react';
import { GitBranch, Pause, Play, Search, X } from 'lucide-react';
import { LogEntry, LogLevel } from '../types';

interface LogTailConsoleProps {
  logs: LogEntry[];
  serviceFilter: string;
  onServiceFilterChange: (svc: string) => void;
  evidenceLogIds: string[];
  highlightedTraceId: string | null;
  onSelectTraceId: (traceId: string | null) => void;
  onInspectTrace: (traceId: string) => void;
  focusedLogId: string | null;
  searchInputRef?: React.RefObject<HTMLInputElement>;
}

const LEVELS: ('ALL' | LogLevel)[] = ['ALL', 'INFO', 'WARN', 'ERROR'];

function formatUtcTime(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toISOString().slice(11, 23);
  } catch {
    return iso.slice(11, 23);
  }
}

/** Parse structured SRE query tokens like service:db-proxy status:>=500 latency:>400 canary:true */
function matchesQuery(lg: LogEntry, rawQuery: string): boolean {
  const q = rawQuery.trim();
  if (!q) return true;
  const tokens = q.split(/\s+/);
  for (const tok of tokens) {
    const lower = tok.toLowerCase();
    if (lower.startsWith('service:') || lower.startsWith('svc:')) {
      const val = lower.split(':')[1];
      if (!lg.service.toLowerCase().includes(val)) return false;
    } else if (lower.startsWith('level:') || lower.startsWith('lvl:')) {
      const val = lower.split(':')[1];
      if (lg.level.toLowerCase() !== val) return false;
    } else if (lower.startsWith('trace:')) {
      const val = lower.split(':')[1];
      if (!lg.trace_id.toLowerCase().includes(val)) return false;
    } else if (lower.startsWith('sha:')) {
      const val = lower.split(':')[1];
      if (!lg.deploy_sha.toLowerCase().includes(val)) return false;
    } else if (lower.startsWith('canary:')) {
      const val = lower.split(':')[1];
      const want = val === 'true' || val === '1' || val === 'yes';
      if (Boolean(lg.is_canary) !== want) return false;
    } else if (lower.startsWith('status:')) {
      const expr = lower.slice('status:'.length);
      if (expr.startsWith('>=')) {
        if (!(lg.http_status >= Number(expr.slice(2)))) return false;
      } else if (expr.startsWith('>')) {
        if (!(lg.http_status > Number(expr.slice(1)))) return false;
      } else if (expr.startsWith('<=')) {
        if (!(lg.http_status <= Number(expr.slice(2)))) return false;
      } else if (expr.startsWith('<')) {
        if (!(lg.http_status < Number(expr.slice(1)))) return false;
      } else {
        if (lg.http_status !== Number(expr)) return false;
      }
    } else if (lower.startsWith('latency:')) {
      const expr = lower.slice('latency:'.length).replace(/ms$/, '');
      if (expr.startsWith('>=')) {
        if (!(lg.latency_ms >= Number(expr.slice(2)))) return false;
      } else if (expr.startsWith('>')) {
        if (!(lg.latency_ms > Number(expr.slice(1)))) return false;
      } else if (expr.startsWith('<')) {
        if (!(lg.latency_ms < Number(expr.slice(1)))) return false;
      }
    } else {
      const hay = `${lg.service} ${lg.message} ${lg.trace_id} ${lg.log_id} ${lg.deploy_sha} ${lg.pod_name ?? ''}`.toLowerCase();
      if (!hay.includes(lower)) return false;
    }
  }
  return true;
}

export const LogTailConsole: React.FC<LogTailConsoleProps> = ({
  logs,
  serviceFilter,
  onServiceFilterChange,
  evidenceLogIds,
  highlightedTraceId,
  onSelectTraceId,
  onInspectTrace,
  focusedLogId,
  searchInputRef,
}) => {
  const [paused, setPaused] = useState(false);
  const [levelFilter, setLevelFilter] = useState<'ALL' | LogLevel>('ALL');
  const [queryText, setQueryText] = useState('');
  const [selectedBucket, setSelectedBucket] = useState<number | null>(null);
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

  // Build 24-bucket volume histogram (INFO / WARN / ERROR)
  const histogram = useMemo(() => {
    const BUCKETS = 24;
    const buckets = Array.from({ length: BUCKETS }, () => ({
      info: 0,
      warn: 0,
      error: 0,
      startIdx: 0,
      endIdx: 0,
    }));
    if (activeLogs.length === 0) return { buckets, maxTotal: 1 };
    const chunkSize = Math.max(1, Math.ceil(activeLogs.length / BUCKETS));
    for (let i = 0; i < BUCKETS; i++) {
      const start = i * chunkSize;
      const end = Math.min(activeLogs.length, start + chunkSize);
      buckets[i].startIdx = start;
      buckets[i].endIdx = end;
      for (let j = start; j < end; j++) {
        const lvl = activeLogs[j].level;
        if (lvl === 'ERROR') buckets[i].error += 1;
        else if (lvl === 'WARN') buckets[i].warn += 1;
        else buckets[i].info += 1;
      }
    }
    const maxTotal = Math.max(
      1,
      ...buckets.map((b) => b.info + b.warn + b.error),
    );
    return { buckets, maxTotal };
  }, [activeLogs]);

  const filteredLogs = useMemo(() => {
    let source = activeLogs;
    if (selectedBucket !== null && histogram.buckets[selectedBucket]) {
      const b = histogram.buckets[selectedBucket];
      source = activeLogs.slice(b.startIdx, b.endIdx);
    }
    return source.filter((lg) => {
      if (serviceFilter !== 'ALL' && lg.service !== serviceFilter) return false;
      if (levelFilter !== 'ALL' && lg.level !== levelFilter) return false;
      if (queryText.trim() && !matchesQuery(lg, queryText)) return false;
      return true;
    });
  }, [activeLogs, serviceFilter, levelFilter, queryText, selectedBucket, histogram.buckets]);

  useEffect(() => {
    if (!paused && !focusedLogId && selectedBucket === null && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [filteredLogs, paused, focusedLogId, selectedBucket]);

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
      {/* Toolbar Row 1: Title, Pause, Query Input, Level Filters */}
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

          {serviceFilter !== 'ALL' && (
            <button
              type="button"
              onClick={() => onServiceFilterChange('ALL')}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#0B0E11] border border-[#E2E8F0]/40 tabular-mono text-[10px] text-[#E2E8F0]"
            >
              svc:{serviceFilter}
              <X className="w-3 h-3" />
            </button>
          )}

          {highlightedTraceId && (
            <button
              type="button"
              onClick={() => onSelectTraceId(null)}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#F59E0B]/15 border border-[#F59E0B]/60 tabular-mono text-[10px] text-[#F59E0B]"
            >
              trace:{highlightedTraceId}
              <X className="w-3 h-3" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-2">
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
          <span className="tabular-mono text-[10px] text-[#5C6675]">
            {filteredLogs.length}/{activeLogs.length}
          </span>
        </div>
      </div>

      {/* Structured Search Query Bar + Volume Histogram */}
      <div className="shrink-0 px-3 py-1.5 bg-[#0B0E11] border-b border-[#1E242D] flex items-center gap-3">
        <div className="flex-1 flex items-center gap-1.5 px-2 py-1 rounded-sm bg-[#12161C] border border-[#1E242D] focus-within:border-[#8B95A5]">
          <Search className="w-3.5 h-3.5 text-[#5C6675] shrink-0" />
          <input
            ref={searchInputRef}
            id="log-query-input"
            name="log_query"
            type="text"
            value={queryText}
            onChange={(e) => setQueryText(e.target.value)}
            placeholder="Filter logs: service:db-proxy status:>=500 latency:>400 canary:true (press /)"
            className="flex-1 bg-transparent text-xs tabular-mono text-[#E2E8F0] placeholder:text-[#5C6675] focus:outline-none"
          />
          {queryText && (
            <button
              type="button"
              onClick={() => setQueryText('')}
              className="text-[#5C6675] hover:text-[#E2E8F0]"
            >
              <X className="w-3 h-3" />
            </button>
          )}
        </div>

        {/* Clickable 24-bucket stacked log volume histogram */}
        <div
          className="hidden sm:flex items-end gap-[2px] h-7 px-1.5 py-0.5 bg-[#12161C] border border-[#1E242D] rounded-sm shrink-0"
          title="Log volume histogram (click bucket to slice time window)"
        >
          {histogram.buckets.map((b, idx) => {
            const total = b.info + b.warn + b.error;
            const errH = Math.round((b.error / histogram.maxTotal) * 20);
            const warnH = Math.round((b.warn / histogram.maxTotal) * 20);
            const infoH = Math.max(total > 0 ? 2 : 0, Math.round((b.info / histogram.maxTotal) * 20));
            const isSel = selectedBucket === idx;
            return (
              <button
                key={idx}
                type="button"
                onClick={() => setSelectedBucket(isSel ? null : idx)}
                className={`w-1.5 h-full flex flex-col justify-end rounded-[1px] transition-opacity ${
                  selectedBucket !== null && !isSel ? 'opacity-35' : 'opacity-100'
                }`}
              >
                {errH > 0 && <div style={{ height: `${errH}px` }} className="w-full bg-[#EF4444]" />}
                {warnH > 0 && <div style={{ height: `${warnH}px` }} className="w-full bg-[#F59E0B]" />}
                {infoH > 0 && <div style={{ height: `${infoH}px` }} className="w-full bg-[#10B981]/60" />}
              </button>
            );
          })}
          {selectedBucket !== null && (
            <button
              type="button"
              onClick={() => setSelectedBucket(null)}
              className="ml-1 text-[#F59E0B] hover:text-[#E2E8F0]"
              title="Clear bucket slice"
            >
              <X className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {/* Column Header */}
      <div className="shrink-0 px-3 py-1 bg-[#0B0E11] border-b border-[#1E242D] flex items-center gap-2.5 tabular-mono text-[10px] uppercase tracking-wider text-[#5C6675]">
        <span className="w-[82px] shrink-0">UTC</span>
        <span className="w-[40px] shrink-0">LVL</span>
        <span className="w-[94px] shrink-0">SERVICE</span>
        <span className="w-[108px] shrink-0">TRACE (WATERFALL)</span>
        <span className="w-[78px] shrink-0 text-right">STAT / MS</span>
        <span className="flex-1 min-w-0 pl-2">MESSAGE</span>
      </div>

      {/* Log Stream Well */}
      <div
        ref={scrollRef}
        className="flex-1 min-h-0 overflow-y-auto bg-[#0B0E11] divide-y divide-[#1E242D]/50"
      >
        {filteredLogs.length === 0 ? (
          <div className="h-full flex items-center justify-center tabular-mono text-xs text-[#5C6675]">
            {activeLogs.length === 0 ? 'Awaiting telemetry stream...' : 'No logs match current query.'}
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
                className={`px-2.5 py-1.5 flex items-start gap-2.5 tabular-mono text-[11px] leading-snug transition-colors ${rowBg}`}
              >
                <span className="w-[82px] shrink-0 text-[#5C6675]">
                  {formatUtcTime(lg.timestamp)}
                </span>

                <span className={`w-[40px] shrink-0 font-semibold ${levelColor}`}>
                  {lg.level}
                </span>

                <span className="w-[94px] shrink-0 text-[#E2E8F0] truncate">
                  {lg.service}
                </span>

                <button
                  type="button"
                  onClick={() => {
                    onSelectTraceId(lg.trace_id);
                    onInspectTrace(lg.trace_id);
                  }}
                  title="Open distributed trace waterfall & highlight correlated spans"
                  className={`w-[108px] shrink-0 inline-flex items-center gap-1 text-left truncate px-1 rounded-sm transition-colors ${
                    isTraceMatch
                      ? 'bg-[#F59E0B]/25 text-[#F59E0B] font-semibold'
                      : 'text-[#8B95A5] hover:text-[#E2E8F0] hover:bg-[#171C24]'
                  }`}
                >
                  <GitBranch className="w-2.5 h-2.5 shrink-0 opacity-70" />
                  <span className="truncate">{lg.trace_id}</span>
                </button>

                <span
                  className={`w-[78px] shrink-0 text-right ${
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
                  {lg.is_canary && (
                    <span className="inline-block mr-1.5 px-1 py-0 rounded-sm bg-[#F59E0B]/15 border border-[#F59E0B]/50 text-[#F59E0B] text-[9.5px] font-semibold align-middle">
                      CANARY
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
