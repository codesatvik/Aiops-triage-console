import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  Database,
  History,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Zap,
} from 'lucide-react';
import { ChaosScenario, IncidentRecord } from '../types';

interface CommandHeaderProps {
  connected: boolean;
  cluster: string;
  storageMode: string;
  logsPerSec: number;
  gateSuppressedCount: number;
  activeScenario: ChaosScenario | null;
  activeIncident: IncidentRecord | null;
  incidentCount: number;
  busyAction: string | null;
  activeTab: 'console' | 'history';
  onTabChange: (tab: 'console' | 'history') => void;
  onTriggerChaos: (scenario: ChaosScenario) => void;
  onRecoverAll: () => void;
}

const CHAOS_SCENARIOS: { id: ChaosScenario; label: string; tone: 'crit' | 'warn' }[] = [
  { id: 'db_pool_exhaustion', label: 'DB Pool', tone: 'crit' },
  { id: 'oom_memory_leak', label: 'OOM Leak', tone: 'crit' },
  { id: 'upstream_502_cascade', label: '502 Cascade', tone: 'crit' },
  { id: 'noisy_warn_decoy', label: 'Warn Decoy', tone: 'warn' },
];

export const CommandHeader: React.FC<CommandHeaderProps> = ({
  connected,
  cluster,
  storageMode,
  logsPerSec,
  gateSuppressedCount,
  activeScenario,
  activeIncident,
  incidentCount,
  busyAction,
  activeTab,
  onTabChange,
  onTriggerChaos,
  onRecoverAll,
}) => {
  const [pulseSuppressed, setPulseSuppressed] = useState(false);
  const prevSuppressedRef = useRef(gateSuppressedCount);

  useEffect(() => {
    if (gateSuppressedCount > prevSuppressedRef.current) {
      setPulseSuppressed(true);
      const timer = setTimeout(() => setPulseSuppressed(false), 700);
      prevSuppressedRef.current = gateSuppressedCount;
      return () => clearTimeout(timer);
    }
    prevSuppressedRef.current = gateSuppressedCount;
  }, [gateSuppressedCount]);

  const severity = activeIncident?.rca?.severity ?? 'SEV-1';
  const isAck = activeIncident?.status === 'ACKNOWLEDGED';
  const isOpen = activeIncident?.status === 'OPEN';

  return (
    <header className="shrink-0 bg-[#12161C] border-b border-[#1E242D]">
      {/* Primary Ops Bar */}
      <div className="px-4 h-14 flex items-center justify-between gap-3">
        {/* Left: Brand, Live Posture LED, Cluster, Telemetry */}
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-2 pr-3 border-r border-[#1E242D]">
            <div className="w-6 h-6 rounded-sm bg-[#171C24] border border-[#1E242D] flex items-center justify-center">
              <Terminal className="w-3.5 h-3.5 text-[#E2E8F0]" />
            </div>
            <div className="leading-none">
              <div className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
                SENTINEL
              </div>
              <div className="tabular-mono text-[10px] text-[#8B95A5] tracking-wide">
                AIOPS ON-CALL
              </div>
            </div>
          </div>

          {/* System Posture LED */}
          {isOpen ? (
            <div
              data-testid="posture-badge"
              className="flex items-center gap-2 px-2.5 py-1 rounded-sm bg-[#EF4444]/15 border border-[#EF4444]/60"
            >
              <span className="w-2 h-2 rounded-full bg-[#EF4444] animate-pulse" />
              <span className="tabular-mono text-xs font-semibold text-[#EF4444] tracking-wide">
                ACTIVE {severity}
              </span>
            </div>
          ) : isAck ? (
            <div
              data-testid="posture-badge"
              className="flex items-center gap-2 px-2.5 py-1 rounded-sm bg-[#64748B]/20 border border-[#64748B]/60"
            >
              <span className="w-2 h-2 rounded-full bg-[#64748B]" />
              <span className="tabular-mono text-xs font-semibold text-[#E2E8F0] tracking-wide">
                ACK {severity}
              </span>
            </div>
          ) : (
            <div
              data-testid="posture-badge"
              className="flex items-center gap-2 px-2.5 py-1 rounded-sm bg-[#10B981]/10 border border-[#10B981]/40"
            >
              <span className="w-2 h-2 rounded-full bg-[#10B981]" />
              <span className="tabular-mono text-xs font-semibold text-[#10B981] tracking-wide">
                OPERATIONAL
              </span>
            </div>
          )}

          {/* Cluster & Storage Badges */}
          <div className="hidden lg:flex items-center gap-1.5 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
            <span className="tabular-mono text-[11px] text-[#8B95A5]">{cluster}</span>
          </div>

          <div
            className="hidden xl:flex items-center gap-1.5 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D]"
            title={`Incident memory store: ${storageMode}`}
          >
            <Database
              className={`w-3 h-3 ${
                storageMode === 'atlas' ? 'text-[#10B981]' : 'text-[#F59E0B]'
              }`}
            />
            <span className="tabular-mono text-[11px] text-[#8B95A5] uppercase">
              {storageMode === 'atlas' ? 'ATLAS' : 'MEM'}
            </span>
          </div>

          {/* Live Logs/Sec Counter */}
          <div className="flex items-center gap-1.5 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
            <Activity className="w-3 h-3 text-[#8B95A5]" />
            <span className="tabular-mono text-[11px] text-[#E2E8F0]">
              {logsPerSec.toFixed(1)}
            </span>
            <span className="tabular-mono text-[10px] text-[#8B95A5]">logs/s</span>
          </div>

          {/* Gate Noise Suppressed Counter */}
          <div
            data-testid="noise-suppressed-badge"
            className={`flex items-center gap-1.5 px-2.5 py-1 rounded-sm border transition-colors ${
              pulseSuppressed
                ? 'bg-[#F59E0B]/20 border-[#F59E0B] text-[#F59E0B]'
                : gateSuppressedCount > 0
                  ? 'bg-[#F59E0B]/10 border-[#F59E0B]/40 text-[#F59E0B]'
                  : 'bg-[#0B0E11] border-[#1E242D] text-[#8B95A5]'
            }`}
            title="Benign WARN bursts suppressed by deterministic gate (0 LLM calls)"
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            <span className="tabular-mono text-[11px] font-medium">
              NOISE SUPPRESSED: {gateSuppressedCount}
            </span>
          </div>
        </div>

        {/* Right: Compact Chaos Injector Bar */}
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="hidden 2xl:inline-flex items-center gap-1 tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5] mr-1">
            <Zap className="w-3 h-3 text-[#F59E0B]" />
            CHAOS
          </span>

          {CHAOS_SCENARIOS.map((sc) => {
            const isActive = activeScenario === sc.id;
            const activeClass =
              sc.tone === 'warn'
                ? 'bg-[#F59E0B]/15 border-[#F59E0B] text-[#F59E0B]'
                : 'bg-[#EF4444]/15 border-[#EF4444] text-[#EF4444]';
            return (
              <button
                key={sc.id}
                type="button"
                disabled={busyAction !== null}
                onClick={() => onTriggerChaos(sc.id)}
                className={`px-2 py-1 rounded-sm border tabular-mono text-[11px] font-medium transition-colors disabled:opacity-50 ${
                  isActive
                    ? activeClass
                    : 'bg-[#171C24] border-[#1E242D] text-[#E2E8F0] hover:border-[#8B95A5]/60 hover:bg-[#1C222C]'
                }`}
              >
                <span className="text-[#8B95A5] mr-1">[SIM]</span>
                {sc.label}
              </button>
            );
          })}

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={onRecoverAll}
            className="ml-1 inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-[#EF4444]/60 bg-[#EF4444]/10 text-[#EF4444] hover:bg-[#EF4444]/20 tabular-mono text-[11px] font-semibold transition-colors disabled:opacity-50"
          >
            <RotateCcw className="w-3 h-3" />
            Recover All
          </button>
        </div>
      </div>

      {/* Sub-navigation bar: Console vs Incident History + SSE Live indicator */}
      <div className="px-4 h-9 bg-[#0B0E11] border-t border-[#1E242D] flex items-center justify-between">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => onTabChange('console')}
            className={`inline-flex items-center gap-1.5 px-3 h-9 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'console'
                ? 'border-[#E2E8F0] text-[#E2E8F0]'
                : 'border-transparent text-[#8B95A5] hover:text-[#E2E8F0]'
            }`}
          >
            <ShieldAlert className="w-3.5 h-3.5" />
            Live Triage Console
          </button>
          <button
            type="button"
            onClick={() => onTabChange('history')}
            className={`inline-flex items-center gap-1.5 px-3 h-9 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'history'
                ? 'border-[#E2E8F0] text-[#E2E8F0]'
                : 'border-transparent text-[#8B95A5] hover:text-[#E2E8F0]'
            }`}
          >
            <History className="w-3.5 h-3.5" />
            Incident History
            <span className="tabular-mono text-[10px] px-1.5 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] text-[#8B95A5]">
              {incidentCount}
            </span>
          </button>
        </div>

        <div className="flex items-center gap-2 tabular-mono text-[11px] text-[#8B95A5]">
          <span
            className={`w-1.5 h-1.5 rounded-full ${
              connected ? 'bg-[#10B981]' : 'bg-[#F59E0B]'
            }`}
          />
          <span>{connected ? 'SSE STREAM LIVE' : 'RECONNECTING...'}</span>
        </div>
      </div>
    </header>
  );
};
