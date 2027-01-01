import { useCallback, useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Network } from 'lucide-react';
import { CommandHeader } from './components/CommandHeader';
import { IncidentHistoryView } from './components/IncidentHistoryView';
import { IncidentTriagePanel } from './components/IncidentTriagePanel';
import { LogTailConsole } from './components/LogTailConsole';
import { PostmortemDrawer } from './components/PostmortemDrawer';
import { ServiceHealthStrip } from './components/ServiceHealthStrip';
import { TopologyMap } from './components/TopologyMap';
import { TopologyTracesView } from './components/TopologyTracesView';
import { TraceWaterfallDrawer } from './components/TraceWaterfallDrawer';
import { useAIOpsStream } from './hooks/useAIOpsStream';
import { IncidentRecord, TraceDetail } from './types';

export default function App() {
  const {
    connected,
    logs,
    services,
    topology,
    activeIncident,
    incidents,
    liveSteps,
    logsPerSec,
    gateSuppressedCount,
    activeScenario,
    autonomyMode,
    storageMode,
    cluster,
    geminiModel,
    busyAction,
    triggerChaos,
    triggerCustomChaos,
    recoverAll,
    setAutonomyMode,
    ackIncident,
    resolveIncident,
    dryRunRemediation,
    executeRemediation,
    askFollowUp,
    fetchIncidents,
    fetchTrace,
    fetchTraces,
    fetchServiceDiagnostics,
  } = useAIOpsStream();

  const [activeTab, setActiveTab] = useState<'console' | 'topology' | 'history'>('console');
  const [showCompactTopology, setShowCompactTopology] = useState(true);
  const [serviceFilter, setServiceFilter] = useState<string>('ALL');
  const [highlightedTraceId, setHighlightedTraceId] = useState<string | null>(null);
  const [focusedLogId, setFocusedLogId] = useState<string | null>(null);
  const [postmortemIncident, setPostmortemIncident] = useState<IncidentRecord | null>(null);
  const [traceDetail, setTraceDetail] = useState<TraceDetail | null>(null);
  const [traceLoading, setTraceLoading] = useState(false);

  const searchInputRef = useRef<HTMLInputElement>(null);

  const handleFocusLogId = useCallback((logId: string) => {
    setActiveTab('console');
    setServiceFilter('ALL');
    setFocusedLogId(logId);
    setTimeout(() => {
      setFocusedLogId((curr) => (curr === logId ? null : curr));
    }, 3000);
  }, []);

  const handleInspectTrace = useCallback(
    async (traceId: string) => {
      setTraceLoading(true);
      setTraceDetail(null);
      try {
        const detail = await fetchTrace(traceId);
        setTraceDetail(detail);
      } finally {
        setTraceLoading(false);
      }
    },
    [fetchTrace],
  );

  const handleTabChange = (tab: 'console' | 'topology' | 'history') => {
    setActiveTab(tab);
    if (tab === 'history') {
      void fetchIncidents();
    }
  };

  // On-call keyboard shortcuts: / query, t topology toggle, a ack, p postmortem, Esc close drawers
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target?.tagName === 'INPUT' ||
        target?.tagName === 'TEXTAREA' ||
        target?.tagName === 'SELECT';

      if (e.key === 'Escape') {
        setPostmortemIncident(null);
        setTraceDetail(null);
        setTraceLoading(false);
        return;
      }
      if (inInput) return;

      if (e.key === '/') {
        e.preventDefault();
        setActiveTab('console');
        searchInputRef.current?.focus();
      } else if (e.key === 't') {
        setShowCompactTopology((v) => !v);
      } else if (e.key === 'a' && activeIncident && activeIncident.status === 'OPEN') {
        void ackIncident(activeIncident.incident_id);
      } else if (e.key === 'p' && activeIncident?.rca) {
        setPostmortemIncident(activeIncident);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeIncident, ackIncident]);

  const activeLiveSteps = activeIncident ? (liveSteps[activeIncident.incident_id] ?? []) : [];

  return (
    <div className="h-screen w-screen flex flex-col bg-[#0B0E11] text-[#E2E8F0] overflow-hidden">
      <CommandHeader
        connected={connected}
        cluster={cluster}
        storageMode={storageMode}
        logsPerSec={logsPerSec}
        gateSuppressedCount={gateSuppressedCount}
        activeScenario={activeScenario}
        autonomyMode={autonomyMode}
        activeIncident={activeIncident}
        incidentCount={incidents.length}
        busyAction={busyAction}
        activeTab={activeTab}
        onTabChange={handleTabChange}
        onTriggerChaos={triggerChaos}
        onTriggerCustomChaos={triggerCustomChaos}
        onRecoverAll={recoverAll}
        onSetAutonomy={setAutonomyMode}
      />

      {activeTab === 'console' && (
        <>
          <ServiceHealthStrip
            services={services}
            selectedServiceFilter={serviceFilter}
            onSelectService={setServiceFilter}
          />

          <main className="flex-1 min-h-0 p-3 grid grid-cols-1 lg:grid-cols-12 gap-3 overflow-hidden">
            {/* Left 7 Cols: Collapsible Live Topology Strip + Structured Log Tail */}
            <div className="lg:col-span-7 min-h-0 h-full flex flex-col gap-2.5">
              <div className="shrink-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
                <button
                  type="button"
                  onClick={() => setShowCompactTopology((v) => !v)}
                  className="w-full px-3 py-1.5 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between text-left"
                >
                  <div className="flex items-center gap-2">
                    <Network className="w-3.5 h-3.5 text-[#10B981]" />
                    <span className="tabular-mono text-[11px] font-semibold tracking-wider text-[#E2E8F0]">
                      SERVICE DEPENDENCY DAG
                    </span>
                    <span className="tabular-mono text-[10px] text-[#5C6675]">
                      (click node to filter · press t to toggle)
                    </span>
                  </div>
                  {showCompactTopology ? (
                    <ChevronUp className="w-3.5 h-3.5 text-[#8B95A5]" />
                  ) : (
                    <ChevronDown className="w-3.5 h-3.5 text-[#8B95A5]" />
                  )}
                </button>
                {showCompactTopology && (
                  <TopologyMap
                    topology={topology}
                    selectedService={serviceFilter}
                    blastRadius={activeIncident?.rca?.blast_radius}
                    rootCauseService={activeIncident?.rca?.root_cause_service}
                    compact
                    onSelectService={setServiceFilter}
                  />
                )}
              </div>

              <div className="flex-1 min-h-0">
                <LogTailConsole
                  logs={logs}
                  serviceFilter={serviceFilter}
                  onServiceFilterChange={setServiceFilter}
                  evidenceLogIds={activeIncident?.rca?.evidence_log_ids ?? []}
                  highlightedTraceId={highlightedTraceId}
                  onSelectTraceId={setHighlightedTraceId}
                  onInspectTrace={handleInspectTrace}
                  focusedLogId={focusedLogId}
                  searchInputRef={searchInputRef}
                />
              </div>
            </div>

            {/* Right 5 Cols: Agentic Triage & Closed-Loop Remediation Panel */}
            <div className="lg:col-span-5 min-h-0 h-full">
              <IncidentTriagePanel
                incident={activeIncident}
                liveSteps={activeLiveSteps}
                gateSuppressedCount={gateSuppressedCount}
                geminiModel={geminiModel}
                autonomyMode={autonomyMode}
                busyAction={busyAction}
                onAck={ackIncident}
                onResolve={resolveIncident}
                onDryRun={dryRunRemediation}
                onExecuteRemediation={executeRemediation}
                onAskFollowUp={askFollowUp}
                onOpenPostmortem={setPostmortemIncident}
                onFocusLogId={handleFocusLogId}
                onInspectTrace={handleInspectTrace}
              />
            </div>
          </main>
        </>
      )}

      {activeTab === 'topology' && (
        <TopologyTracesView
          topology={topology}
          activeIncident={activeIncident}
          onFetchTraces={fetchTraces}
          onInspectTrace={handleInspectTrace}
          onFetchDiagnostics={fetchServiceDiagnostics}
        />
      )}

      {activeTab === 'history' && (
        <IncidentHistoryView
          incidents={incidents}
          storageMode={storageMode}
          onRefresh={fetchIncidents}
          onOpenPostmortem={setPostmortemIncident}
        />
      )}

      <TraceWaterfallDrawer
        trace={traceDetail}
        loading={traceLoading}
        onClose={() => {
          setTraceDetail(null);
          setTraceLoading(false);
        }}
        onFocusLogId={handleFocusLogId}
      />

      <PostmortemDrawer
        incident={postmortemIncident}
        onClose={() => setPostmortemIncident(null)}
      />
    </div>
  );
}
