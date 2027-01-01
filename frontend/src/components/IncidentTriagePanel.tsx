import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  FileCode2,
  FileText,
  GitBranch,
  History,
  Play,
  Send,
  ShieldCheck,
  Terminal,
  Wrench,
  XCircle,
} from 'lucide-react';
import {
  AutonomyMode,
  DryRunPreview,
  IncidentRecord,
  InvestigationStep,
} from '../types';

interface IncidentTriagePanelProps {
  incident: IncidentRecord | null;
  liveSteps: InvestigationStep[];
  gateSuppressedCount: number;
  geminiModel: string;
  autonomyMode: AutonomyMode;
  busyAction: string | null;
  onAck: (incidentId: string) => void;
  onResolve: (incidentId: string, note: string) => Promise<void>;
  onDryRun: (
    incidentId: string,
    actionType: string,
    targetService: string,
    stepTitle: string,
  ) => Promise<DryRunPreview | null>;
  onExecuteRemediation: (
    incidentId: string,
    actionType: string,
    targetService: string,
    stepTitle: string,
  ) => Promise<unknown>;
  onAskFollowUp: (incidentId: string, question: string) => Promise<unknown>;
  onOpenPostmortem: (incident: IncidentRecord) => void;
  onFocusLogId: (logId: string) => void;
  onInspectTrace: (traceId: string) => void;
}

function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

export const IncidentTriagePanel: React.FC<IncidentTriagePanelProps> = ({
  incident,
  liveSteps,
  gateSuppressedCount,
  geminiModel,
  autonomyMode,
  busyAction,
  onAck,
  onResolve,
  onDryRun,
  onExecuteRemediation,
  onAskFollowUp,
  onOpenPostmortem,
  onFocusLogId,
  onInspectTrace,
}) => {
  const [elapsedSec, setElapsedSec] = useState(0);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const [resolutionNote, setResolutionNote] = useState('');
  const [showResolveInput, setShowResolveInput] = useState(false);
  const [stepsExpanded, setStepsExpanded] = useState(true);
  const [diffExpanded, setDiffExpanded] = useState(true);
  const [dryRunState, setDryRunState] = useState<{
    stepIdx: number;
    preview: DryRunPreview;
  } | null>(null);
  const [questionText, setQuestionText] = useState('');

  useEffect(() => {
    if (!incident) {
      setElapsedSec(0);
      setShowResolveInput(false);
      setResolutionNote('');
      setDryRunState(null);
      setQuestionText('');
      return;
    }
    const update = () => {
      const openedMs = Date.parse(incident.opened_at);
      if (!Number.isNaN(openedMs)) {
        setElapsedSec((Date.now() - openedMs) / 1000);
      }
    };
    update();
    const id = setInterval(update, 1000);
    return () => clearInterval(id);
  }, [incident?.incident_id, incident?.opened_at]);

  const handleCopyCommand = async (cmd: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(cmd);
    } catch {
      // Clipboard may be unavailable on non-HTTPS origins
    }
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx((curr) => (curr === idx ? null : curr)), 1600);
  };

  const handleResolveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    await onResolve(
      incident.incident_id,
      resolutionNote.trim() || 'Mitigated via Sentinel V2 closed-loop runbook and verified recovery.',
    );
    setResolutionNote('');
    setShowResolveInput(false);
  };

  const handleDryRunClick = async (
    idx: number,
    actionType: string,
    targetService: string,
    stepTitle: string,
  ) => {
    if (!incident) return;
    if (dryRunState?.stepIdx === idx) {
      setDryRunState(null);
      return;
    }
    const preview = await onDryRun(incident.incident_id, actionType, targetService, stepTitle);
    if (preview) {
      setDryRunState({ stepIdx: idx, preview });
    }
  };

  const handleExecuteClick = async (
    actionType: string,
    targetService: string,
    stepTitle: string,
  ) => {
    if (!incident) return;
    setDryRunState(null);
    await onExecuteRemediation(incident.incident_id, actionType, targetService, stepTitle);
  };

  const handleAskSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident || questionText.trim().length < 3) return;
    const q = questionText.trim();
    setQuestionText('');
    await onAskFollowUp(incident.incident_id, q);
  };

  if (!incident) {
    return (
      <div className="flex flex-col h-full min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
        <div className="shrink-0 px-3.5 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
          <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
            AGENTIC TRIAGE &amp; REMEDIATION
          </span>
          <span className="tabular-mono text-[10px] text-[#10B981]">STANDBY</span>
        </div>

        <div className="flex-1 p-5 flex flex-col justify-between overflow-y-auto">
          <div className="space-y-4">
            <div className="p-4 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
              <div className="flex items-center gap-2 text-[#10B981] mb-2">
                <ShieldCheck className="w-4 h-4" />
                <span className="tabular-mono text-xs font-semibold tracking-wide">
                  ALL 7 SERVICES WITHIN SLO
                </span>
              </div>
              <p className="text-xs text-[#8B95A5] leading-relaxed">
                Deterministic anomaly gate is monitoring 30-second sliding windows across the
                7-service DAG (<code className="tabular-mono text-[#E2E8F0]">api-gateway</code> →{' '}
                <code className="tabular-mono text-[#E2E8F0]">auth-svc</code>,{' '}
                <code className="tabular-mono text-[#E2E8F0]">checkout-svc</code> →{' '}
                <code className="tabular-mono text-[#E2E8F0]">redis-cache</code>,{' '}
                <code className="tabular-mono text-[#E2E8F0]">payments-svc</code>,{' '}
                <code className="tabular-mono text-[#E2E8F0]">inventory-svc</code> →{' '}
                <code className="tabular-mono text-[#E2E8F0]">db-proxy</code>). Agentic tool-calling
                RCA only fires on hard threshold breaches.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Diagnostic Toolset
                </div>
                <div className="tabular-mono text-xs text-[#E2E8F0]">
                  5 tools · trace + runtime + diff
                </div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Noise Suppressed
                </div>
                <div className="tabular-mono text-xs text-[#F59E0B] font-semibold">
                  {gateSuppressedCount} benign WARNs (0 tokens)
                </div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Primary Agent Model
                </div>
                <div className="tabular-mono text-xs text-[#E2E8F0]">{geminiModel}</div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Remediation Mode
                </div>
                <div className="tabular-mono text-xs text-[#10B981] font-semibold">
                  {autonomyMode}
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-[#1E242D] text-[11px] text-[#8B95A5]">
            Try <span className="tabular-mono text-[#EF4444]">Cache Stampede</span>,{' '}
            <span className="tabular-mono text-[#F59E0B]">Bad Canary 35%</span>, or{' '}
            <span className="tabular-mono text-[#EF4444]">Retry Storm</span> from{' '}
            <span className="tabular-mono text-[#E2E8F0]">Chaos Scenarios (7)</span> above to watch
            the multi-step agent investigate and execute verified recovery.
          </div>
        </div>
      </div>
    );
  }

  const rca = incident.rca;
  const severity = rca?.severity ?? 'SEV-1';
  const investigationSteps =
    (incident.investigation_steps && incident.investigation_steps.length > 0
      ? incident.investigation_steps
      : liveSteps) ?? [];
  const remediations = incident.remediations ?? [];
  const followups = incident.followups ?? [];
  const verifiedRecovery = remediations.find((r) => r.status === 'VERIFIED_RECOVERED');

  const sevStyle =
    severity === 'SEV-1'
      ? 'bg-[#EF4444]/15 border-[#EF4444]/70 text-[#EF4444]'
      : severity === 'SEV-2'
        ? 'bg-[#F59E0B]/15 border-[#F59E0B]/70 text-[#F59E0B]'
        : 'bg-[#64748B]/20 border-[#64748B]/70 text-[#E2E8F0]';

  const statusStyle =
    incident.status === 'ACKNOWLEDGED'
      ? 'bg-[#64748B]/20 border-[#64748B]/70 text-[#E2E8F0]'
      : 'bg-[#EF4444]/15 border-[#EF4444]/60 text-[#EF4444]';

  return (
    <div className="flex flex-col h-full min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
      {/* Top Incident Strip */}
      <div className="shrink-0 px-3.5 py-2.5 bg-[#171C24] border-b border-[#1E242D] flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertTriangle
            className={`w-4 h-4 ${
              verifiedRecovery
                ? 'text-[#10B981]'
                : incident.status === 'ACKNOWLEDGED'
                  ? 'text-[#64748B]'
                  : 'text-[#EF4444]'
            }`}
          />
          <span
            data-testid="active-incident-id"
            className="tabular-mono text-sm font-bold text-[#E2E8F0]"
          >
            {incident.incident_id}
          </span>
          <span
            className={`px-1.5 py-0.5 rounded-sm border tabular-mono text-[10px] font-semibold ${sevStyle}`}
          >
            {severity}
          </span>
          <span
            className={`px-1.5 py-0.5 rounded-sm border tabular-mono text-[10px] font-semibold ${statusStyle}`}
          >
            {incident.status}
          </span>
          {rca?.is_canary_fault && (
            <span className="px-1.5 py-0.5 rounded-sm bg-[#F59E0B]/20 border border-[#F59E0B]/70 tabular-mono text-[10px] font-bold text-[#F59E0B]">
              CANARY FAULT
            </span>
          )}
        </div>

        <div className="flex items-center gap-2.5 tabular-mono text-[11px] text-[#8B95A5]">
          <span title="Mean Time To Detect">
            MTTD <strong className="text-[#E2E8F0]">{(incident.mttd_ms / 1000).toFixed(2)}s</strong>
          </span>
          {incident.mttr_ms && (
            <span title="Mean Time To Recover (verified)" className="text-[#10B981]">
              MTTR <strong>{(incident.mttr_ms / 1000).toFixed(1)}s</strong>
            </span>
          )}
          <span className="inline-flex items-center gap-1">
            <Clock className="w-3 h-3" />
            {formatDuration(elapsedSec)}
          </span>
          {rca && (
            <span className="px-1.5 py-0.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] text-[#10B981]">
              {rca.confidence}%
            </span>
          )}
        </div>
      </div>

      {/* Scrollable Triage Body */}
      <div className="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3">
        {/* Gate Trigger Context */}
        <div className="px-3 py-2 rounded-sm bg-[#0B0E11] border border-[#1E242D] flex items-center justify-between gap-2 text-[11px]">
          <div className="tabular-mono text-[#8B95A5] truncate">
            GATE: <span className="text-[#E2E8F0]">{incident.trigger_service}</span> ·{' '}
            <span className="text-[#F59E0B]">{incident.trigger_reason}</span>
          </div>
          {incident.rca_latency_ms !== null && (
            <span className="tabular-mono text-[10px] text-[#5C6675] shrink-0">
              {incident.rca_model} · {(incident.rca_latency_ms / 1000).toFixed(1)}s
            </span>
          )}
        </div>

        {/* Live Agent Investigation Feed (streams in during INVESTIGATING and persists after COMPLETE) */}
        {(investigationSteps.length > 0 ||
          incident.rca_status === 'PENDING' ||
          incident.rca_status === 'INVESTIGATING') && (
          <div
            data-testid="investigation-trace"
            className="rounded-sm bg-[#0B0E11] border border-[#1E242D] overflow-hidden"
          >
            <button
              type="button"
              onClick={() => setStepsExpanded((v) => !v)}
              className="w-full px-3 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between text-left"
            >
              <div className="flex items-center gap-2">
                {stepsExpanded ? (
                  <ChevronDown className="w-3.5 h-3.5 text-[#8B95A5]" />
                ) : (
                  <ChevronRight className="w-3.5 h-3.5 text-[#8B95A5]" />
                )}
                <Wrench className="w-3.5 h-3.5 text-[#F59E0B]" />
                <span className="tabular-mono text-[11px] font-semibold text-[#E2E8F0]">
                  AGENT INVESTIGATION TRACE ({investigationSteps.length} TOOL CALLS)
                </span>
              </div>
              {(incident.rca_status === 'PENDING' || incident.rca_status === 'INVESTIGATING') && (
                <span className="inline-flex items-center gap-1.5 tabular-mono text-[10px] text-[#F59E0B]">
                  <span className="w-1.5 h-1.5 rounded-full bg-[#F59E0B] animate-pulse" />
                  PROBING FLEET...
                </span>
              )}
            </button>

            {stepsExpanded && (
              <div className="p-2.5 space-y-1.5 max-h-56 overflow-y-auto">
                {investigationSteps.length === 0 ? (
                  <div className="tabular-mono text-[11px] text-[#8B95A5] px-1">
                    Dispatching diagnostic tools ({incident.rca_model || geminiModel})...
                  </div>
                ) : (
                  investigationSteps.map((st) => (
                    <div
                      key={`${st.step_index}-${st.tool_name}`}
                      className="px-2.5 py-1.5 rounded-sm bg-[#12161C] border border-[#1E242D] tabular-mono text-[10.5px] space-y-0.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="truncate">
                          <span className="text-[#5C6675] mr-1.5">
                            #{String(st.step_index).padStart(2, '0')}
                          </span>
                          <span className="text-[#F59E0B] font-semibold">{st.tool_name}</span>
                          <span className="text-[#8B95A5]">({st.arguments_summary})</span>
                        </div>
                        <span className="text-[9.5px] text-[#5C6675] shrink-0">
                          {st.duration_ms.toFixed(0)}ms
                        </span>
                      </div>
                      <div className="text-[#CBD5E1] pl-5 break-words">→ {st.finding_summary}</div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}

        {/* Active / Completed Remediation Verification Banner */}
        {remediations.length > 0 && (
          <div className="space-y-2">
            {remediations.map((rem) => {
              const isVerified = rem.status === 'VERIFIED_RECOVERED';
              const isFailed = rem.status === 'VERIFICATION_FAILED' || rem.status === 'ERROR';
              const borderClr = isVerified
                ? 'border-[#10B981]/60 bg-[#10B981]/10'
                : isFailed
                  ? 'border-[#EF4444]/60 bg-[#EF4444]/10'
                  : 'border-[#F59E0B]/60 bg-[#F59E0B]/10';
              const labelClr = isVerified
                ? 'text-[#10B981]'
                : isFailed
                  ? 'text-[#EF4444]'
                  : 'text-[#F59E0B]';

              return (
                <div
                  key={rem.exec_id}
                  data-testid="remediation-status-card"
                  className={`p-3 rounded-sm border ${borderClr} space-y-2`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className={`tabular-mono text-[11px] font-bold ${labelClr}`}>
                        {rem.status === 'VERIFYING'
                          ? 'VERIFYING POST-ACTION SLO RECOVERY...'
                          : rem.status.replace('_', ' ')}
                      </span>
                      <span className="px-1.5 py-0 rounded-sm bg-[#0B0E11] border border-[#1E242D] tabular-mono text-[9.5px] text-[#8B95A5]">
                        {rem.initiated_by}
                      </span>
                    </div>
                    {rem.mttr_ms && (
                      <span className="tabular-mono text-[11px] font-semibold text-[#10B981]">
                        MTTR {(rem.mttr_ms / 1000).toFixed(1)}s
                      </span>
                    )}
                  </div>

                  <div className="tabular-mono text-[11px] text-[#E2E8F0] break-words">
                    [{rem.target_service}] {rem.action_type}: {rem.output_message}
                  </div>

                  {rem.after_metrics.length > 0 && (
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5 pt-1">
                      {rem.after_metrics.map((after) => {
                        const before = rem.before_metrics.find((b) => b.service === after.service);
                        return (
                          <div
                            key={after.service}
                            className="px-2 py-1 rounded-sm bg-[#0B0E11] border border-[#1E242D] tabular-mono text-[10px]"
                          >
                            <div className="text-[#E2E8F0] font-semibold truncate">
                              {after.service}
                            </div>
                            <div className="text-[#8B95A5]">
                              err: {before ? `${before.error_rate_pct.toFixed(0)}%` : '—'} →{' '}
                              <span
                                className={
                                  after.error_rate_pct > 5 ? 'text-[#EF4444]' : 'text-[#10B981]'
                                }
                              >
                                {after.error_rate_pct.toFixed(1)}%
                              </span>
                            </div>
                            <div className="text-[#8B95A5]">
                              p95: {before ? `${before.p95_ms.toFixed(0)}` : '—'} →{' '}
                              <span className="text-[#E2E8F0]">{after.p95_ms.toFixed(0)}ms</span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {rca && (
          <>
            {/* Blast Radius Chain */}
            <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  Blast Radius Chain
                </span>
                {rca.triggering_deploy_sha && rca.triggering_deploy_sha !== 'none' && (
                  <span className="tabular-mono text-[10px] px-1.5 py-0.5 rounded-sm bg-[#EF4444]/15 border border-[#EF4444]/50 text-[#EF4444]">
                    TRIGGER SHA #{rca.triggering_deploy_sha}
                  </span>
                )}
              </div>
              <div
                data-testid="blast-radius-chain"
                className="flex flex-wrap items-center gap-1.5"
              >
                {rca.blast_radius.map((svc, idx) => {
                  const isOrigin = idx === 0 || svc === rca.root_cause_service;
                  return (
                    <React.Fragment key={`${svc}-${idx}`}>
                      <div
                        className={`inline-flex items-center gap-1.5 px-2 py-1 rounded-sm border tabular-mono text-xs font-medium ${
                          isOrigin
                            ? 'bg-[#EF4444]/15 border-[#EF4444]/70 text-[#E2E8F0]'
                            : 'bg-[#F59E0B]/10 border-[#F59E0B]/50 text-[#E2E8F0]'
                        }`}
                      >
                        <span
                          className={`text-[9px] font-bold px-1 py-0.5 rounded-sm ${
                            isOrigin
                              ? 'bg-[#EF4444] text-[#0B0E11]'
                              : 'bg-[#F59E0B]/30 text-[#F59E0B]'
                          }`}
                        >
                          {isOrigin ? 'ROOT' : 'IMPACT'}
                        </span>
                        <span>{svc}</span>
                      </div>
                      {idx < rca.blast_radius.length - 1 && (
                        <ArrowRight className="w-3.5 h-3.5 text-[#5C6675]" />
                      )}
                    </React.Fragment>
                  );
                })}
              </div>
            </div>

            {/* Root Cause Summary + Evidence + Traces */}
            <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  Root Cause Summary
                </span>
                {incident.rca_status === 'FALLBACK' && (
                  <span className="tabular-mono text-[10px] text-[#F59E0B]">
                    HEURISTIC FALLBACK
                  </span>
                )}
              </div>
              <p className="text-xs text-[#E2E8F0] leading-relaxed">{rca.summary}</p>

              {/* Hypotheses Evaluated (Confirmed vs Ruled Out) */}
              {rca.hypotheses && rca.hypotheses.length > 0 && (
                <div className="pt-2 border-t border-[#1E242D] space-y-1.5">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                    Evaluated Hypotheses
                  </div>
                  {rca.hypotheses.map((h, i) => {
                    const confirmed = h.verdict === 'CONFIRMED';
                    return (
                      <div
                        key={i}
                        className="px-2.5 py-1.5 rounded-sm bg-[#12161C] border border-[#1E242D] text-[11px] space-y-0.5"
                      >
                        <div className="flex items-center gap-2">
                          {confirmed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-[#10B981] shrink-0" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5 text-[#64748B] shrink-0" />
                          )}
                          <span
                            className={`tabular-mono text-[10px] font-bold ${
                              confirmed ? 'text-[#10B981]' : 'text-[#64748B]'
                            }`}
                          >
                            {h.verdict}
                          </span>
                          <span className="tabular-mono text-xs font-semibold text-[#E2E8F0] whitespace-nowrap shrink-0">
                            {h.service}
                          </span>
                          <span className="text-[#8B95A5] truncate">— {h.hypothesis}</span>
                        </div>
                        <div className="text-[10.5px] text-[#8B95A5] pl-5">
                          {h.evidence_summary}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Triggering Deploy Diff */}
              {incident.deploy_diff && incident.deploy_diff.diff_lines.length > 0 && (
                <div className="pt-2 border-t border-[#1E242D]">
                  <button
                    type="button"
                    onClick={() => setDiffExpanded((v) => !v)}
                    className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-[#F59E0B] mb-1.5"
                  >
                    <FileCode2 className="w-3.5 h-3.5" />
                    <span>
                      Deploy Diff: {incident.deploy_diff.service} (#{incident.deploy_diff.sha} ← #
                      {incident.deploy_diff.previous_sha})
                    </span>
                  </button>
                  {diffExpanded && (
                    <pre className="p-2.5 rounded-sm bg-[#12161C] border border-[#1E242D] tabular-mono text-[10px] overflow-x-auto leading-snug">
                      {incident.deploy_diff.diff_lines.map((line, i) => (
                        <div
                          key={i}
                          className={
                            line.startsWith('+') && !line.startsWith('+++')
                              ? 'text-[#10B981] bg-[#10B981]/5'
                              : line.startsWith('-') && !line.startsWith('---')
                                ? 'text-[#EF4444] bg-[#EF4444]/5'
                                : 'text-[#8B95A5]'
                          }
                        >
                          {line}
                        </div>
                      ))}
                    </pre>
                  )}
                </div>
              )}

              {/* Evidence Log Chips + Key Trace Chips */}
              <div className="pt-2 border-t border-[#1E242D] flex flex-wrap gap-3">
                {rca.evidence_log_ids.length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      Cited Evidence Logs
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {rca.evidence_log_ids.map((lid) => (
                        <button
                          key={lid}
                          type="button"
                          onClick={() => onFocusLogId(lid)}
                          className="px-2 py-0.5 rounded-sm bg-[#F59E0B]/10 border border-[#F59E0B]/50 hover:bg-[#F59E0B]/20 tabular-mono text-[10px] text-[#F59E0B]"
                        >
                          {lid}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {rca.key_trace_ids && rca.key_trace_ids.length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                      Key Traces (Open Waterfall)
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {rca.key_trace_ids.map((tid) => (
                        <button
                          key={tid}
                          type="button"
                          onClick={() => onInspectTrace(tid)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#E2E8F0]/50 tabular-mono text-[10px] text-[#E2E8F0]"
                        >
                          <GitBranch className="w-2.5 h-2.5 text-[#F59E0B]" />
                          {tid}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {incident.similar_incident_ids.length > 0 && (
                <div className="pt-2 border-t border-[#1E242D] flex items-center gap-1.5 text-[11px] text-[#8B95A5]">
                  <History className="w-3.5 h-3.5 text-[#10B981] shrink-0" />
                  <span>
                    Atlas Memory matched:{' '}
                    <span className="tabular-mono text-[#E2E8F0]">
                      {incident.similar_incident_ids.join(', ')}
                    </span>
                  </span>
                </div>
              )}
            </div>

            {/* Executable Closed-Loop Mitigation Runbook */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  Executable Mitigation Runbook
                </span>
                <span className="tabular-mono text-[10px] text-[#5C6675]">
                  MODE: {autonomyMode}
                </span>
              </div>

              {rca.mitigation_steps.map((step, idx) => {
                const canExecute =
                  Boolean(step.action_type) &&
                  step.action_type !== 'manual_only' &&
                  Boolean(step.target_service);
                const riskColor =
                  step.risk_level === 'HIGH'
                    ? 'text-[#EF4444] border-[#EF4444]/50'
                    : step.risk_level === 'LOW'
                      ? 'text-[#10B981] border-[#10B981]/50'
                      : 'text-[#F59E0B] border-[#F59E0B]/50';

                return (
                  <div
                    key={`${step.step_title}-${idx}`}
                    className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="tabular-mono text-[10px] font-semibold px-1.5 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] text-[#8B95A5]">
                          {String(idx + 1).padStart(2, '0')}
                        </span>
                        <span className="text-xs font-semibold text-[#E2E8F0]">
                          {step.step_title}
                        </span>
                      </div>

                      {canExecute && (
                        <span
                          className={`shrink-0 px-1.5 py-0 rounded-sm border tabular-mono text-[9px] font-semibold ${riskColor}`}
                        >
                          {step.risk_level ?? 'MED'} RISK
                        </span>
                      )}
                    </div>

                    <div className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-sm bg-[#12161C] border border-[#1E242D]">
                      <div className="flex items-center gap-2 min-w-0">
                        <Terminal className="w-3 h-3 text-[#5C6675] shrink-0" />
                        <code className="tabular-mono text-[11px] text-[#10B981] break-all">
                          {step.command}
                        </code>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleCopyCommand(step.command, idx)}
                        className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[10px] text-[#E2E8F0]"
                      >
                        {copiedIdx === idx ? (
                          <>
                            <Check className="w-3 h-3 text-[#10B981]" />
                            Copied
                          </>
                        ) : (
                          <>
                            <Copy className="w-3 h-3 text-[#8B95A5]" />
                            Copy
                          </>
                        )}
                      </button>
                    </div>

                    <p className="text-[11px] text-[#8B95A5] leading-snug">{step.rationale}</p>

                    {canExecute && autonomyMode !== 'MANUAL' && (
                      <div className="pt-1 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            void handleDryRunClick(
                              idx,
                              step.action_type!,
                              step.target_service!,
                              step.step_title,
                            )
                          }
                          className="px-2.5 py-1 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[10.5px] text-[#E2E8F0]"
                        >
                          {dryRunState?.stepIdx === idx ? 'Hide Dry Run' : 'Dry Run Diff'}
                        </button>

                        <button
                          type="button"
                          data-testid={`execute-remediation-${idx}`}
                          disabled={busyAction !== null}
                          onClick={() =>
                            void handleExecuteClick(
                              step.action_type!,
                              step.target_service!,
                              step.step_title,
                            )
                          }
                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-sm bg-[#10B981]/15 border border-[#10B981]/70 hover:bg-[#10B981]/25 tabular-mono text-[10.5px] font-semibold text-[#10B981] disabled:opacity-50"
                        >
                          <Play className="w-3 h-3" />
                          Execute on {step.target_service}
                        </button>
                      </div>
                    )}

                    {/* Inline Dry-Run Preview Box */}
                    {dryRunState?.stepIdx === idx && (
                      <div className="p-2.5 rounded-sm bg-[#12161C] border border-[#F59E0B]/50 space-y-2">
                        <div className="flex items-center justify-between tabular-mono text-[10px]">
                          <span className="text-[#F59E0B] font-semibold">
                            DRY-RUN PREVIEW: {dryRunState.preview.label} →{' '}
                            {dryRunState.preview.target_service}
                          </span>
                          <span className="text-[#8B95A5]">{dryRunState.preview.risk_level}</span>
                        </div>
                        <div className="space-y-1">
                          {dryRunState.preview.changes.map((c, ci) => (
                            <div
                              key={ci}
                              className="flex items-center gap-2 tabular-mono text-[10.5px]"
                            >
                              <span className="text-[#8B95A5] w-36 shrink-0">{c.field}:</span>
                              <span className="text-[#EF4444] line-through">{c.before}</span>
                              <ArrowRight className="w-3 h-3 text-[#5C6675]" />
                              <span className="text-[#10B981] font-semibold">{c.after}</span>
                            </div>
                          ))}
                        </div>
                        <div className="flex justify-end pt-1">
                          <button
                            type="button"
                            disabled={busyAction !== null}
                            onClick={() =>
                              void handleExecuteClick(
                                step.action_type!,
                                step.target_service!,
                                step.step_title,
                              )
                            }
                            className="inline-flex items-center gap-1 px-3 py-1 rounded-sm bg-[#10B981] text-[#0B0E11] tabular-mono text-[10.5px] font-bold hover:bg-[#10B981]/90"
                          >
                            Approve &amp; Execute Now
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Structured SRE Follow-Up Diagnostic Console (NO chat bubbles!) */}
            <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-2.5">
              <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                Interactive Telemetry Query (Tool-Enabled SRE Follow-Up)
              </div>

              {followups.length > 0 && (
                <div className="space-y-2">
                  {followups.map((qa) => (
                    <div
                      key={qa.qa_id}
                      className="p-2.5 rounded-sm bg-[#12161C] border border-[#1E242D] space-y-1.5"
                    >
                      <div className="tabular-mono text-[11px] text-[#F59E0B]">
                        &gt; {qa.question}
                      </div>
                      <p className="text-xs text-[#E2E8F0] leading-relaxed">{qa.answer}</p>
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 tabular-mono text-[10px] text-[#5C6675]">
                        <div className="flex flex-wrap gap-1">
                          {qa.cited_log_ids.map((lid) => (
                            <button
                              key={lid}
                              type="button"
                              onClick={() => onFocusLogId(lid)}
                              className="px-1.5 py-0 rounded-sm bg-[#F59E0B]/10 border border-[#F59E0B]/40 text-[#F59E0B]"
                            >
                              {lid}
                            </button>
                          ))}
                          {qa.cited_trace_ids.map((tid) => (
                            <button
                              key={tid}
                              type="button"
                              onClick={() => onInspectTrace(tid)}
                              className="px-1.5 py-0 rounded-sm bg-[#171C24] border border-[#1E242D] text-[#E2E8F0]"
                            >
                              {tid}
                            </button>
                          ))}
                        </div>
                        <span>
                          {qa.model_used} · {(qa.latency_ms / 1000).toFixed(1)}s
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <form onSubmit={handleAskSubmit} className="flex gap-2">
                <input
                  id="followup-query-input"
                  name="followup_query"
                  type="text"
                  value={questionText}
                  onChange={(e) => setQuestionText(e.target.value)}
                  placeholder="> e.g. Are stable pods healthy or only canary? Check redis hit rate..."
                  className="flex-1 px-2.5 py-1.5 rounded-sm bg-[#12161C] border border-[#1E242D] focus:border-[#F59E0B] focus:outline-none tabular-mono text-[11px] text-[#E2E8F0] placeholder:text-[#5C6675]"
                />
                <button
                  type="submit"
                  disabled={busyAction === 'ask' || questionText.trim().length < 3}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm bg-[#171C24] border border-[#1E242D] hover:border-[#8B95A5]/60 tabular-mono text-[11px] text-[#E2E8F0] disabled:opacity-40"
                >
                  <Send className="w-3 h-3" />
                  {busyAction === 'ask' ? 'Probing...' : 'Run Query'}
                </button>
              </form>
            </div>
          </>
        )}
      </div>

      {/* Operator Controls Footer */}
      <div className="shrink-0 p-3 bg-[#171C24] border-t border-[#1E242D] space-y-2.5">
        {showResolveInput && (
          <form onSubmit={handleResolveSubmit} className="space-y-2">
            <label htmlFor="resolution-note-input" className="block text-[11px] text-[#8B95A5]">
              Resolution Note (persisted to MongoDB Atlas as future runbook memory)
            </label>
            <div className="flex gap-2">
              <input
                id="resolution-note-input"
                name="resolution_note"
                type="text"
                value={resolutionNote}
                onChange={(e) => setResolutionNote(e.target.value)}
                placeholder="e.g. Executed canary rollback #e91b4c0; verified 0% 5xx recovery"
                className="flex-1 px-2.5 py-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] focus:border-[#10B981] focus:outline-none text-xs text-[#E2E8F0] placeholder:text-[#5C6675]"
              />
              <button
                type="submit"
                disabled={busyAction !== null}
                className="px-3 py-1.5 rounded-sm bg-[#10B981] text-[#0B0E11] hover:bg-[#10B981]/90 tabular-mono text-xs font-semibold disabled:opacity-50"
              >
                Confirm Resolve
              </button>
            </div>
          </form>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busyAction !== null || incident.status === 'ACKNOWLEDGED'}
              onClick={() => onAck(incident.incident_id)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-[#12161C] border border-[#64748B]/70 hover:bg-[#64748B]/20 text-xs font-medium text-[#E2E8F0] disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5 text-[#64748B]" />
              {incident.status === 'ACKNOWLEDGED' ? 'Acknowledged' : 'Acknowledge'}
            </button>

            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => setShowResolveInput((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-[#10B981]/15 border border-[#10B981]/60 hover:bg-[#10B981]/25 text-xs font-medium text-[#10B981] disabled:opacity-50"
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              {verifiedRecovery ? 'Resolve (Verified)' : 'Resolve'}
            </button>
          </div>

          <button
            type="button"
            disabled={!rca}
            onClick={() => onOpenPostmortem(incident)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 text-xs font-medium text-[#E2E8F0] disabled:opacity-40"
          >
            <FileText className="w-3.5 h-3.5 text-[#8B95A5]" />
            Postmortem
          </button>
        </div>
      </div>
    </div>
  );
};
