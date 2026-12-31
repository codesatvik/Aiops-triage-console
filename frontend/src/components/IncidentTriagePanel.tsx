import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  FileText,
  History,
  ShieldCheck,
  Terminal,
} from 'lucide-react';
import { IncidentRecord } from '../types';

interface IncidentTriagePanelProps {
  incident: IncidentRecord | null;
  gateSuppressedCount: number;
  geminiModel: string;
  busyAction: string | null;
  onAck: (incidentId: string) => void;
  onResolve: (incidentId: string, note: string) => Promise<void>;
  onOpenPostmortem: (incident: IncidentRecord) => void;
  onFocusLogId: (logId: string) => void;
}

function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

export const IncidentTriagePanel: React.FC<IncidentTriagePanelProps> = ({
  incident,
  gateSuppressedCount,
  geminiModel,
  busyAction,
  onAck,
  onResolve,
  onOpenPostmortem,
  onFocusLogId,
}) => {
  const [elapsedSec, setElapsedSec] = useState(0);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const [resolutionNote, setResolutionNote] = useState('');
  const [showResolveInput, setShowResolveInput] = useState(false);

  useEffect(() => {
    if (!incident) {
      setElapsedSec(0);
      setShowResolveInput(false);
      setResolutionNote('');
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
  }, [incident]);

  const handleCopyCommand = async (cmd: string, idx: number) => {
    try {
      await navigator.clipboard.writeText(cmd);
    } catch {
      // Clipboard API may be unavailable on non-HTTPS origins; still give feedback
    }
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx((curr) => (curr === idx ? null : curr)), 1600);
  };

  const handleResolveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!incident) return;
    await onResolve(
      incident.incident_id,
      resolutionNote.trim() || 'Mitigated via SRE runbook and verified fleet recovery.',
    );
    setResolutionNote('');
    setShowResolveInput(false);
  };

  if (!incident) {
    return (
      <div className="flex flex-col h-full min-h-0 bg-[#12161C] border border-[#1E242D] rounded-sm overflow-hidden">
        <div className="shrink-0 px-3.5 py-2 bg-[#171C24] border-b border-[#1E242D] flex items-center justify-between">
          <span className="tabular-mono text-xs font-semibold tracking-wider text-[#E2E8F0]">
            INCIDENT TRIAGE &amp; RUNBOOK
          </span>
          <span className="tabular-mono text-[10px] text-[#10B981]">STANDBY</span>
        </div>

        <div className="flex-1 p-5 flex flex-col justify-between overflow-y-auto">
          <div className="space-y-4">
            <div className="p-4 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
              <div className="flex items-center gap-2 text-[#10B981] mb-2">
                <ShieldCheck className="w-4 h-4" />
                <span className="tabular-mono text-xs font-semibold tracking-wide">
                  ALL SERVICES WITHIN SLO
                </span>
              </div>
              <p className="text-xs text-[#8B95A5] leading-relaxed">
                The deterministic anomaly gate is monitoring 30-second sliding windows across{' '}
                <code className="tabular-mono text-[#E2E8F0]">auth-svc</code>,{' '}
                <code className="tabular-mono text-[#E2E8F0]">payments-svc</code>, and{' '}
                <code className="tabular-mono text-[#E2E8F0]">db-proxy</code>. Gemini RCA is
                gated behind hard threshold breaches so benign warning bursts consume zero LLM
                tokens.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Hard Trigger Gate
                </div>
                <div className="tabular-mono text-xs text-[#E2E8F0]">
                  Err &gt; 15% (n&ge;5) OR p95 z &gt; 3.0
                </div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Noise Suppressed
                </div>
                <div className="tabular-mono text-xs text-[#F59E0B] font-semibold">
                  {gateSuppressedCount} benign WARN logs blocked
                </div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  RCA Engine Model
                </div>
                <div className="tabular-mono text-xs text-[#E2E8F0]">{geminiModel}</div>
              </div>

              <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
                <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1">
                  Cooldown Guard
                </div>
                <div className="tabular-mono text-xs text-[#E2E8F0]">
                  45s dedupe · 1 RCA / outage
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-[#1E242D] text-[11px] text-[#8B95A5]">
            Use the <span className="tabular-mono text-[#E2E8F0]">[SIM]</span> controls in
            the top bar to inject a live fault or test{' '}
            <span className="tabular-mono text-[#F59E0B]">[SIM] Warn Decoy</span> suppression.
          </div>
        </div>
      </div>
    );
  }

  const rca = incident.rca;
  const severity = rca?.severity ?? 'SEV-1';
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
              incident.status === 'ACKNOWLEDGED' ? 'text-[#64748B]' : 'text-[#EF4444]'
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
        </div>

        <div className="flex items-center gap-3 tabular-mono text-[11px] text-[#8B95A5]">
          <span title="Mean Time To Detect (first anomalous log to gate trigger)">
            MTTD <strong className="text-[#E2E8F0]">{(incident.mttd_ms / 1000).toFixed(2)}s</strong>
          </span>
          <span className="inline-flex items-center gap-1">
            <Clock className="w-3 h-3" />
            {formatDuration(elapsedSec)}
          </span>
          {rca && (
            <span className="px-1.5 py-0.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] text-[#10B981]">
              {rca.confidence}% CONF
            </span>
          )}
        </div>
      </div>

      {/* Scrollable Triage Body */}
      <div className="flex-1 min-h-0 overflow-y-auto p-3.5 space-y-3.5">
        {/* Trigger Gate Context */}
        <div className="px-3 py-2 rounded-sm bg-[#0B0E11] border border-[#1E242D] flex items-center justify-between gap-2 text-[11px]">
          <div className="tabular-mono text-[#8B95A5] truncate">
            GATE TRIGGER:{' '}
            <span className="text-[#E2E8F0]">{incident.trigger_service}</span> ·{' '}
            <span className="text-[#F59E0B]">{incident.trigger_reason}</span>
          </div>
          {incident.rca_latency_ms !== null && (
            <span className="tabular-mono text-[10px] text-[#5C6675] shrink-0">
              {incident.rca_model} · {(incident.rca_latency_ms / 1000).toFixed(1)}s
            </span>
          )}
        </div>

        {incident.rca_status === 'PENDING' || !rca ? (
          <div className="p-4 rounded-sm bg-[#0B0E11] border border-[#F59E0B]/40 space-y-2">
            <div className="flex items-center gap-2 tabular-mono text-xs text-[#F59E0B]">
              <span className="w-2 h-2 rounded-full bg-[#F59E0B] animate-pulse" />
              ANALYZING CORRELATED TRACE SLICE ({incident.rca_model || geminiModel})...
            </div>
            <p className="text-xs text-[#8B95A5]">
              Collecting cross-service <code className="tabular-mono text-[#E2E8F0]">trace_id</code>{' '}
              logs, deploy SHAs, and past MongoDB Atlas runbook memory to synthesize root cause
              and executable mitigation commands.
            </p>
          </div>
        ) : (
          <>
            {/* Blast Radius Chain */}
            <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D]">
              <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-2">
                Blast Radius Chain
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
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-sm border tabular-mono text-xs font-medium ${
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

            {/* Root Cause Executive Brief & Evidence Chips */}
            <div className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                  Root Cause Summary
                </span>
                {incident.rca_status === 'FALLBACK' && (
                  <span className="tabular-mono text-[10px] text-[#F59E0B]">
                    DETERMINISTIC FALLBACK
                  </span>
                )}
              </div>
              <p className="text-xs text-[#E2E8F0] leading-relaxed">{rca.summary}</p>

              {rca.evidence_log_ids.length > 0 && (
                <div className="pt-2 border-t border-[#1E242D]">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B95A5] mb-1.5">
                    Cited Evidence Logs (Click to locate in tail)
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {rca.evidence_log_ids.map((lid) => (
                      <button
                        key={lid}
                        type="button"
                        onClick={() => onFocusLogId(lid)}
                        className="px-2 py-0.5 rounded-sm bg-[#F59E0B]/10 border border-[#F59E0B]/50 hover:bg-[#F59E0B]/20 tabular-mono text-[10px] text-[#F59E0B] transition-colors"
                      >
                        {lid}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {incident.similar_incident_ids.length > 0 && (
                <div className="pt-2 border-t border-[#1E242D] flex items-center gap-1.5 text-[11px] text-[#8B95A5]">
                  <History className="w-3.5 h-3.5 text-[#10B981] shrink-0" />
                  <span>
                    Atlas Runbook Memory matched:{' '}
                    <span className="tabular-mono text-[#E2E8F0]">
                      {incident.similar_incident_ids.join(', ')}
                    </span>
                  </span>
                </div>
              )}
            </div>

            {/* Executable Runbook Steps */}
            <div className="space-y-2">
              <div className="text-[10px] uppercase tracking-wider text-[#8B95A5]">
                Executable Mitigation Runbook
              </div>
              {rca.mitigation_steps.map((step, idx) => (
                <div
                  key={`${step.step_title}-${idx}`}
                  className="p-3 rounded-sm bg-[#0B0E11] border border-[#1E242D] space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="tabular-mono text-[10px] font-semibold px-1.5 py-0.5 rounded-sm bg-[#171C24] border border-[#1E242D] text-[#8B95A5]">
                        {String(idx + 1).padStart(2, '0')}
                      </span>
                      <span className="text-xs font-semibold text-[#E2E8F0]">
                        {step.step_title}
                      </span>
                    </div>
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
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      {/* Operator Controls Footer */}
      <div className="shrink-0 p-3 bg-[#171C24] border-t border-[#1E242D] space-y-2.5">
        {showResolveInput && (
          <form onSubmit={handleResolveSubmit} className="space-y-2">
            <label htmlFor="resolution-note-input" className="block text-[11px] text-[#8B95A5]">
              Resolution Note (stored in MongoDB Atlas as future runbook memory)
            </label>
            <div className="flex gap-2">
              <input
                id="resolution-note-input"
                name="resolution_note"
                type="text"
                value={resolutionNote}
                onChange={(e) => setResolutionNote(e.target.value)}
                placeholder="e.g. Rolled back deploy #c8f1a92 and recycled PgBouncer pool"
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
              Resolve
            </button>
          </div>

          <button
            type="button"
            disabled={!rca}
            onClick={() => onOpenPostmortem(incident)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-sm bg-[#0B0E11] border border-[#1E242D] hover:border-[#8B95A5]/60 text-xs font-medium text-[#E2E8F0] disabled:opacity-40"
          >
            <FileText className="w-3.5 h-3.5 text-[#8B95A5]" />
            View Postmortem
          </button>
        </div>
      </div>
    </div>
  );
};
