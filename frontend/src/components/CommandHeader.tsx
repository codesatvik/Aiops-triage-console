import React, { useEffect, useRef, useState } from 'react';
import {
  Activity,
  ChevronDown,
  Database,
  History,
  Network,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Terminal,
  Zap,
} from 'lucide-react';
import { AutonomyMode, ChaosScenario, IncidentRecord } from '../types';

interface CommandHeaderProps {
  connected: boolean;
  cluster: string;
  storageMode: string;
  logsPerSec: number;
  gateSuppressedCount: number;
  activeScenario: string | null;
  autonomyMode: AutonomyMode;
  activeIncident: IncidentRecord | null;
  incidentCount: number;
  busyAction: string | null;
  activeTab: 'console' | 'topology' | 'history';
  onTabChange: (tab: 'console' | 'topology' | 'history') => void;
  onTriggerChaos: (scenario: ChaosScenario) => void;
  onTriggerCustomChaos: (payload: {
    target_service: string;
    fault_mode: string;
    intensity_pct: number;
    canary_pct: number;
  }) => Promise<void>;
  onRecoverAll: () => void;
  onSetAutonomy: (mode: AutonomyMode) => void;
}

const CHAOS_SCENARIOS: {
  id: ChaosScenario;
  label: string;
  tag: string;
  desc: string;
  tone: 'crit' | 'warn';
}[] = [
  {
    id: 'cache_stampede',
    label: 'Cache Stampede',
    tag: 'DECEPTIVE',
    desc: 'redis-cache bad TTL floods db-proxy with 5x QPS',
    tone: 'crit',
  },
  {
    id: 'canary_bad_deploy',
    label: 'Bad Canary 35%',
    tag: 'CANARY',
    desc: 'payments-svc canary SHA throws 500s while stable is healthy',
    tone: 'crit',
  },
  {
    id: 'retry_storm_cascade',
    label: 'Retry Storm',
    tag: 'AMPLIFY',
    desc: 'checkout-svc 6x unthrottled retries melt inventory + db-proxy',
    tone: 'crit',
  },
  {
    id: 'db_pool_exhaustion',
    label: 'DB Pool Leak',
    tag: 'SHARED DB',
    desc: 'db-proxy pool shrinks to 24 & leaks slots across callers',
    tone: 'crit',
  },
  {
    id: 'oom_memory_leak',
    label: 'OOM Leak',
    tag: 'EXIT 137',
    desc: 'payments-svc unbounded buffer hits cgroup OOMKilled',
    tone: 'crit',
  },
  {
    id: 'upstream_502_cascade',
    label: 'Auth JWKS Lock',
    tag: '502 EDGE',
    desc: 'auth-svc mutex deadlock blocks api-gateway ingress',
    tone: 'crit',
  },
  {
    id: 'noisy_warn_decoy',
    label: 'Warn Decoy',
    tag: '0 TOKENS',
    desc: 'Benign WARN bursts blocked by deterministic gate',
    tone: 'warn',
  },
];

const SERVICES = [
  'api-gateway',
  'auth-svc',
  'checkout-svc',
  'redis-cache',
  'payments-svc',
  'inventory-svc',
  'db-proxy',
];

const CUSTOM_FAULTS = [
  { id: 'error_injection', label: 'HTTP 5xx Error Injection' },
  { id: 'latency_injection', label: 'Tail Latency Injection' },
  { id: 'canary_bad_deploy', label: 'Canary Release Regression' },
  { id: 'cache_stampede', label: 'Cache Stampede (redis-cache)' },
  { id: 'db_pool_exhaustion', label: 'DB Pool Exhaustion (db-proxy)' },
  { id: 'retry_storm_cascade', label: 'Retry Storm (checkout-svc)' },
  { id: 'oom_memory_leak', label: 'OOM Memory Leak (payments-svc)' },
];

export const CommandHeader: React.FC<CommandHeaderProps> = ({
  connected,
  cluster,
  storageMode,
  logsPerSec,
  gateSuppressedCount,
  activeScenario,
  autonomyMode,
  activeIncident,
  incidentCount,
  busyAction,
  activeTab,
  onTabChange,
  onTriggerChaos,
  onTriggerCustomChaos,
  onRecoverAll,
  onSetAutonomy,
}) => {
  const [pulseSuppressed, setPulseSuppressed] = useState(false);
  const [chaosMenuOpen, setChaosMenuOpen] = useState(false);
  const [customOpen, setCustomOpen] = useState(false);
  const [customService, setCustomService] = useState('payments-svc');
  const [customFault, setCustomFault] = useState('error_injection');
  const [customIntensity, setCustomIntensity] = useState(80);
  const [customCanaryPct, setCustomCanaryPct] = useState(35);

  const prevSuppressedRef = useRef(gateSuppressedCount);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (gateSuppressedCount > prevSuppressedRef.current) {
      setPulseSuppressed(true);
      const timer = setTimeout(() => setPulseSuppressed(false), 700);
      prevSuppressedRef.current = gateSuppressedCount;
      return () => clearTimeout(timer);
    }
    prevSuppressedRef.current = gateSuppressedCount;
  }, [gateSuppressedCount]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setChaosMenuOpen(false);
        setCustomOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  const severity = activeIncident?.rca?.severity ?? 'SEV-1';
  const isAck = activeIncident?.status === 'ACKNOWLEDGED';
  const isOpen = activeIncident?.status === 'OPEN';

  const handleCustomSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await onTriggerCustomChaos({
      target_service: customService,
      fault_mode: customFault,
      intensity_pct: customIntensity,
      canary_pct: customCanaryPct,
    });
    setCustomOpen(false);
  };

  return (
    <header className="shrink-0 bg-[#12161C] border-b border-[#1E242D]">
      {/* Primary Ops Bar */}
      <div className="px-4 h-13 py-2 flex items-center justify-between gap-3">
        {/* Left: Brand, Live Posture LED, Telemetry */}
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="flex items-center gap-2 pr-3 border-r border-[#1E242D]">
            <div className="w-6 h-6 rounded-sm bg-[#171C24] border border-[#1E242D] flex items-center justify-center">
              <Terminal className="w-3.5 h-3.5 text-[#E2E8F0]" />
            </div>
            <div className="leading-none">
              <div className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
                SENTINEL <span className="text-[#10B981]">V2</span>
              </div>
              <div className="tabular-mono text-[10px] text-[#8B95A5] tracking-wide">
                AGENTIC AIOPS SRE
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

          <div className="flex items-center gap-1.5 px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
            <Activity className="w-3 h-3 text-[#8B95A5]" />
            <span className="tabular-mono text-[11px] text-[#E2E8F0]">
              {logsPerSec.toFixed(1)}
            </span>
            <span className="tabular-mono text-[10px] text-[#8B95A5]">logs/s</span>
          </div>

          <div
            data-testid="noise-suppressed-badge"
            className={`flex items-center gap-1.5 px-2 py-1 rounded-sm border transition-colors ${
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
              SUPPRESSED: {gateSuppressedCount}
            </span>
          </div>
        </div>

        {/* Right: Chaos Scenarios, Custom Composer, Autonomy Mode, Recover */}
        <div ref={menuRef} className="flex items-center gap-1.5 shrink-0 relative">
          {/* Quick-fire featured scenarios */}
          {(['cache_stampede', 'canary_bad_deploy', 'retry_storm_cascade', 'noisy_warn_decoy'] as ChaosScenario[]).map(
            (id) => {
              const sc = CHAOS_SCENARIOS.find((s) => s.id === id)!;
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
                  title={sc.desc}
                  className={`hidden 2xl:inline-flex items-center px-2 py-1 rounded-sm border tabular-mono text-[11px] font-medium transition-colors disabled:opacity-50 ${
                    isActive
                      ? activeClass
                      : 'bg-[#171C24] border-[#1E242D] text-[#E2E8F0] hover:border-[#8B95A5]/60'
                  }`}
                >
                  <span className="text-[#8B95A5] mr-1">[SIM]</span>
                  {sc.label}
                </button>
              );
            },
          )}

          {/* All 7 Chaos Scenarios Dropdown */}
          <div className="relative">
            <button
              type="button"
              data-testid="chaos-menu-btn"
              disabled={busyAction !== null}
              onClick={() => {
                setChaosMenuOpen((v) => !v);
                setCustomOpen(false);
              }}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-sm border tabular-mono text-[11px] font-medium transition-colors ${
                activeScenario
                  ? 'bg-[#EF4444]/15 border-[#EF4444]/70 text-[#EF4444]'
                  : 'bg-[#171C24] border-[#1E242D] text-[#E2E8F0] hover:border-[#8B95A5]/60'
              }`}
            >
              <Zap className="w-3 h-3 text-[#F59E0B]" />
              <span>{activeScenario ? `CHAOS: ${activeScenario}` : 'Chaos Scenarios (7)'}</span>
              <ChevronDown className="w-3 h-3 text-[#8B95A5]" />
            </button>

            {chaosMenuOpen && (
              <div className="absolute right-0 mt-1.5 w-80 bg-[#12161C] border border-[#1E242D] rounded-sm shadow-2xl z-50 divide-y divide-[#1E242D]">
                <div className="px-3 py-2 bg-[#171C24] flex items-center justify-between">
                  <span className="tabular-mono text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    Fault Injection Library (7-Service DAG)
                  </span>
                </div>
                <div className="p-1.5 space-y-1">
                  {CHAOS_SCENARIOS.map((sc) => {
                    const isActive = activeScenario === sc.id;
                    return (
                      <button
                        key={sc.id}
                        type="button"
                        onClick={() => {
                          onTriggerChaos(sc.id);
                          setChaosMenuOpen(false);
                        }}
                        className={`w-full text-left px-2.5 py-2 rounded-sm border transition-colors ${
                          isActive
                            ? 'bg-[#EF4444]/10 border-[#EF4444]/60'
                            : 'bg-[#0B0E11] border-[#1E242D] hover:bg-[#171C24]'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="tabular-mono text-xs font-semibold text-[#E2E8F0]">
                            {sc.label}
                          </span>
                          <span
                            className={`px-1.5 py-0.5 rounded-sm tabular-mono text-[9px] font-bold ${
                              sc.tone === 'warn'
                                ? 'bg-[#F59E0B]/20 text-[#F59E0B]'
                                : 'bg-[#EF4444]/20 text-[#EF4444]'
                            }`}
                          >
                            {sc.tag}
                          </span>
                        </div>
                        <div className="text-[11px] text-[#8B95A5] mt-0.5">{sc.desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Custom Chaos Composer */}
          <div className="relative">
            <button
              type="button"
              onClick={() => {
                setCustomOpen((v) => !v);
                setChaosMenuOpen(false);
              }}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[11px] text-[#E2E8F0]"
              title="Custom Fault & Canary Composer"
            >
              <Sliders className="w-3 h-3 text-[#8B95A5]" />
              <span className="hidden md:inline">Custom</span>
            </button>

            {customOpen && (
              <form
                onSubmit={handleCustomSubmit}
                className="absolute right-0 mt-1.5 w-72 p-3 bg-[#12161C] border border-[#1E242D] rounded-sm shadow-2xl z-50 space-y-2.5"
              >
                <div className="tabular-mono text-[10px] uppercase tracking-wider text-[#F59E0B]">
                  Custom Fault Composer
                </div>
                <div>
                  <label className="block text-[10px] text-[#8B95A5] mb-1">Target Service</label>
                  <select
                    value={customService}
                    onChange={(e) => setCustomService(e.target.value)}
                    className="w-full px-2 py-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] tabular-mono text-xs text-[#E2E8F0]"
                  >
                    {SERVICES.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[10px] text-[#8B95A5] mb-1">Fault Mode</label>
                  <select
                    value={customFault}
                    onChange={(e) => setCustomFault(e.target.value)}
                    className="w-full px-2 py-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] tabular-mono text-xs text-[#E2E8F0]"
                  >
                    {CUSTOM_FAULTS.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-[#8B95A5] mb-1">
                      Intensity: {customIntensity}%
                    </label>
                    <input
                      type="range"
                      min={10}
                      max={100}
                      step={10}
                      value={customIntensity}
                      onChange={(e) => setCustomIntensity(Number(e.target.value))}
                      className="w-full accent-[#EF4444]"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-[#8B95A5] mb-1">
                      Canary Split: {customCanaryPct}%
                    </label>
                    <input
                      type="range"
                      min={10}
                      max={90}
                      step={5}
                      value={customCanaryPct}
                      onChange={(e) => setCustomCanaryPct(Number(e.target.value))}
                      className="w-full accent-[#F59E0B]"
                    />
                  </div>
                </div>
                <button
                  type="submit"
                  className="w-full py-1.5 rounded-sm bg-[#EF4444]/15 border border-[#EF4444] hover:bg-[#EF4444]/25 tabular-mono text-xs font-semibold text-[#EF4444]"
                >
                  Inject Custom Fault
                </button>
              </form>
            )}
          </div>

          <button
            type="button"
            disabled={busyAction !== null}
            onClick={onRecoverAll}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-sm border border-[#EF4444]/60 bg-[#EF4444]/10 text-[#EF4444] hover:bg-[#EF4444]/20 tabular-mono text-[11px] font-semibold transition-colors disabled:opacity-50"
          >
            <RotateCcw className="w-3 h-3" />
            Recover All
          </button>
        </div>
      </div>

      {/* Sub-navigation bar: Tabs + Autonomy Mode Switcher + SSE Live indicator */}
      <div className="px-4 h-9 bg-[#0B0E11] border-t border-[#1E242D] flex items-center justify-between gap-2">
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
            onClick={() => onTabChange('topology')}
            className={`inline-flex items-center gap-1.5 px-3 h-9 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'topology'
                ? 'border-[#E2E8F0] text-[#E2E8F0]'
                : 'border-transparent text-[#8B95A5] hover:text-[#E2E8F0]'
            }`}
          >
            <Network className="w-3.5 h-3.5" />
            Topology &amp; Traces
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

        <div className="flex items-center gap-3">
          {/* Remediation Autonomy Mode */}
          <div className="hidden md:flex items-center gap-1.5">
            <span className="tabular-mono text-[10px] uppercase tracking-wider text-[#5C6675]">
              REMEDIATION:
            </span>
            <div className="flex items-center bg-[#12161C] border border-[#1E242D] rounded-sm p-0.5">
              {(
                [
                  { id: 'MANUAL', label: 'MANUAL' },
                  { id: 'APPROVE_TO_RUN', label: 'APPROVE' },
                  { id: 'AUTO_SAFE', label: 'AUTO-SAFE' },
                ] as { id: AutonomyMode; label: string }[]
              ).map((mode) => (
                <button
                  key={mode.id}
                  type="button"
                  onClick={() => onSetAutonomy(mode.id)}
                  className={`px-2 py-0.5 rounded-sm tabular-mono text-[10px] transition-colors ${
                    autonomyMode === mode.id
                      ? mode.id === 'AUTO_SAFE'
                        ? 'bg-[#10B981]/20 text-[#10B981] font-semibold'
                        : 'bg-[#171C24] text-[#E2E8F0] font-semibold'
                      : 'text-[#8B95A5] hover:text-[#E2E8F0]'
                  }`}
                >
                  {mode.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2 tabular-mono text-[11px] text-[#8B95A5]">
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                connected ? 'bg-[#10B981]' : 'bg-[#F59E0B]'
              }`}
            />
            <span>{connected ? 'SSE LIVE' : 'RECONNECTING...'}</span>
          </div>
        </div>
      </div>
    </header>
  );
};
