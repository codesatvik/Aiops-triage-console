import { useState } from 'react';
import { CommandHeader } from './components/CommandHeader';
import { IncidentHistoryView } from './components/IncidentHistoryView';
import { IncidentTriagePanel } from './components/IncidentTriagePanel';
import { LogTailConsole } from './components/LogTailConsole';
import { PostmortemDrawer } from './components/PostmortemDrawer';
import { ServiceHealthStrip } from './components/ServiceHealthStrip';
import { useAIOpsStream } from './hooks/useAIOpsStream';
import { IncidentRecord } from './types';

export default function App() {
  const {
    connected,
    logs,
    services,
    activeIncident,
    incidents,
    logsPerSec,
    gateSuppressedCount,
    activeScenario,
    storageMode,
    cluster,
    geminiModel,
    busyAction,
    triggerChaos,
    recoverAll,
    ackIncident,
    resolveIncident,
    fetchIncidents,
  } = useAIOpsStream();

  const [activeTab, setActiveTab] = useState<'console' | 'history'>('console');
  const [serviceFilter, setServiceFilter] = useState<string>('ALL');
  const [highlightedTraceId, setHighlightedTraceId] = useState<string | null>(null);
  const [focusedLogId, setFocusedLogId] = useState<string | null>(null);
  const [postmortemIncident, setPostmortemIncident] = useState<IncidentRecord | null>(null);

  const handleFocusLogId = (logId: string) => {
    setServiceFilter('ALL');
    setFocusedLogId(logId);
    setTimeout(() => {
      setFocusedLogId((curr) => (curr === logId ? null : curr));
    }, 3000);
  };

  const handleTabChange = (tab: 'console' | 'history') => {
    setActiveTab(tab);
    if (tab === 'history') {
      void fetchIncidents();
    }
  };

  return (
    <div className="h-screen w-screen flex flex-col bg-[#0B0E11] text-[#E2E8F0] overflow-hidden">
      <CommandHeader
        connected={connected}
        cluster={cluster}
        storageMode={storageMode}
        logsPerSec={logsPerSec}
        gateSuppressedCount={gateSuppressedCount}
        activeScenario={activeScenario}
        activeIncident={activeIncident}
        incidentCount={incidents.length}
        busyAction={busyAction}
        activeTab={activeTab}
        onTabChange={handleTabChange}
        onTriggerChaos={triggerChaos}
        onRecoverAll={recoverAll}
      />

      {activeTab === 'console' ? (
        <>
          <ServiceHealthStrip
            services={services}
            selectedServiceFilter={serviceFilter}
            onSelectService={setServiceFilter}
          />

          <main className="flex-1 min-h-0 p-3 grid grid-cols-1 lg:grid-cols-12 gap-3 overflow-hidden">
            <div className="lg:col-span-7 min-h-0 h-full">
              <LogTailConsole
                logs={logs}
                serviceFilter={serviceFilter}
                onServiceFilterChange={setServiceFilter}
                evidenceLogIds={activeIncident?.rca?.evidence_log_ids ?? []}
                highlightedTraceId={highlightedTraceId}
                onSelectTraceId={setHighlightedTraceId}
                focusedLogId={focusedLogId}
              />
            </div>

            <div className="lg:col-span-5 min-h-0 h-full">
              <IncidentTriagePanel
                incident={activeIncident}
                gateSuppressedCount={gateSuppressedCount}
                geminiModel={geminiModel}
                busyAction={busyAction}
                onAck={ackIncident}
                onResolve={resolveIncident}
                onOpenPostmortem={setPostmortemIncident}
                onFocusLogId={handleFocusLogId}
              />
            </div>
          </main>
        </>
      ) : (
        <IncidentHistoryView
          incidents={incidents}
          storageMode={storageMode}
          onRefresh={fetchIncidents}
          onOpenPostmortem={setPostmortemIncident}
        />
      )}

      <PostmortemDrawer
        incident={postmortemIncident}
        onClose={() => setPostmortemIncident(null)}
      />
    </div>
  );
}
