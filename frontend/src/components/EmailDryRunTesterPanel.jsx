import React, { useState, useEffect, useCallback } from 'react';
import {
  Mail,
  ShieldCheck,
  RefreshCw,
  Eye,
  Trash2,
  CalendarDays,
  Trophy,
  Inbox,
  CheckCircle2,
  AlertCircle,
  Users,
} from 'lucide-react';
import { fetchEmailPreviewSimulation, clearEmailPreviewOutbox } from '../api';
import EmailPreviewModal from './EmailPreviewModal';

const TRIGGER_LABELS = {
  stay_24h_reminder: 'Rappel séjour J-1 (24 h avant)',
  last_place_leaderboard_reminder: 'Relance dernier au classement',
  task_assigned: 'Tâche assignée',
  task_creation_pending: 'Nouvelle proposition de tâche',
  task_completion_pending: 'Demande de validation de tâche',
  task_taken_over_claim: 'Reprise de tâche sur place',
  task_taken_over_complete: 'Reprise & complétion de tâche',
  task_taken_over_finalized: 'Clôture de tâche reprise',
  task_chat_activity: 'Message dans une tâche',
  mention: 'Mention dans un fil',
  mention_all: 'Mention familiale (@tous)',
};

function formatDateTimeFr(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString('fr-FR', {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

function formatPts(v) {
  const n = Number(v || 0);
  if (!Number.isFinite(n)) return '0';
  const r = Math.round(n * 100) / 100;
  return Math.abs(r - Math.round(r)) < 1e-6
    ? String(Math.round(r))
    : r.toFixed(2).replace(/0+$/, '').replace(/\.$/, '').replace('.', ',');
}

export default function EmailDryRunTesterPanel({ compact = false, onViewEmail = null }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState(null);
  const [activeTab, setActiveTab] = useState('leaderboard'); // 'leaderboard' | 'stay' | 'outbox'
  const [includeNextStay, setIncludeNextStay] = useState(true);
  const [ignoreGuards, setIgnoreGuards] = useState(false);
  const [localPreviewEmail, setLocalPreviewEmail] = useState(null);

  const loadSimulation = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const res = await fetchEmailPreviewSimulation({
        includeNextStay,
        ignoreGuards,
        limit: 30,
      });
      setData(res);
    } catch (err) {
      setError(err.message || 'Impossible de charger la simulation e-mails.');
    } finally {
      setLoading(false);
    }
  }, [includeNextStay, ignoreGuards]);

  useEffect(() => {
    loadSimulation();
  }, [loadSimulation]);

  const handleOpenPreview = (emailObj) => {
    if (!emailObj) return;
    if (typeof onViewEmail === 'function') {
      onViewEmail(emailObj);
    } else {
      setLocalPreviewEmail(emailObj);
    }
  };

  const handleClearOutbox = async () => {
    if (clearing) return;
    try {
      setClearing(true);
      await clearEmailPreviewOutbox();
      await loadSimulation();
    } catch (err) {
      setError(err.message || 'Erreur lors de la purge du journal de test.');
    } finally {
      setClearing(false);
    }
  };

  const staySim = data?.stay_24h_simulation || {};
  const lpSim = data?.last_place_simulation || {};
  const outbox = Array.isArray(data?.intercepted_outbox) ? data.intercepted_outbox : [];
  const parentsPolicy = data?.parents_policy || {};
  const lpSent = Array.isArray(lpSim.sent) ? lpSim.sent : [];
  const lpSnapshot = Array.isArray(lpSim.leaderboard_snapshot) ? lpSim.leaderboard_snapshot : [];
  const lpExcluded = Array.isArray(lpSim.excluded_optional) ? lpSim.excluded_optional : [];
  const stayReminders = Array.isArray(staySim.reminders) ? staySim.reminders : [];
  const staySkipped = Array.isArray(staySim.skipped) ? staySim.skipped : [];

  return (
    <div className={`bg-[#FCFBF8] border border-[#DDD5C7] rounded-[10px] ${compact ? 'p-4 sm:p-5' : 'p-5 sm:p-7'} space-y-5 text-[#1C2320]`}>
      {/* En-tête éditorial sobre */}
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 pb-4 border-b border-[#DDD5C7]">
        <div className="space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-[6px] text-[11px] font-semibold bg-[#E6EFEA] text-[#1E4D3E] border border-[#C6DCD0]">
              <ShieldCheck className="w-3.5 h-3.5" />
              {data?.preview_only_mode !== false
                ? 'Mode prévisualisation actif · 0 e-mail réel envoyé'
                : 'Envois réels activés'}
            </span>
            {parentsPolicy.all_parents_optional && (
              <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-[6px] text-[11px] font-semibold bg-[#F6EFE0] text-[#9A7026] border border-[#E5D5B2]">
                <Users className="w-3.5 h-3.5" />
                Parents facultatifs · 0 relance
              </span>
            )}
          </div>
          <h3 className="text-lg font-semibold tracking-tight text-[#1C2320]" style={{ fontFamily: 'Fraunces, Georgia, serif' }}>
            {data?.preview_only_mode === false
              ? 'Supervision & Aperçu des E-mails (Mode Live Actif)'
              : 'Centre de test & aperçu des e-mails (Dry-Run)'}
          </h3>
          <p className="text-xs text-[#535B55] leading-relaxed max-w-2xl">
            {data?.preview_only_mode === false
              ? 'Les notifications e-mail automatiques sont actives en production. Vous pouvez toujours prévisualiser les règles d’éligibilité ici sans déclencher d’envoi.'
              : 'Vérifiez ici quels e-mails seraient envoyés (relance du dernier au classement, rappel séjour 24 h avant, actions en direct sur les tâches) sans jamais spammer la famille.'}
          </p>
        </div>

        <button
          type="button"
          onClick={loadSimulation}
          disabled={loading}
          className="self-start inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold bg-[#F6F2EA] hover:bg-[#EDE7DB] text-[#1C2320] border border-[#DDD5C7] transition-colors cursor-pointer disabled:opacity-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>Actualiser</span>
        </button>
      </div>

      {/* Erreur éventuelle */}
      {error && (
        <div className="p-3 rounded-[6px] bg-[#F8EAE5] border border-[#E6B8A9] text-[#8E351F] text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Bandeau synthèse des garde-fous actifs */}
      {data && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
          <div className="p-3 rounded-[6px] bg-[#F6F2EA] border border-[#DDD5C7]">
            <div className="text-[11px] text-[#7A827B] font-medium">Expédition Resend (tâches &amp; relances)</div>
            <div className="font-semibold text-[#1E4D3E] mt-0.5">
              {data.preview_only_mode ? 'Bloquée (dry-run uniquement)' : 'Active'}
            </div>
          </div>
          <div className="p-3 rounded-[6px] bg-[#F6F2EA] border border-[#DDD5C7]">
            <div className="text-[11px] text-[#7A827B] font-medium">Parents (Élisabeth &amp; Frédéric)</div>
            <div className="font-semibold text-[#1C2320] mt-0.5">
              {parentsPolicy.all_parents_optional
                ? 'Facultatifs · 0 e-mail de relance'
                : 'Réglage personnalisé actif'}
            </div>
          </div>
          <div className="p-3 rounded-[6px] bg-[#F6F2EA] border border-[#DDD5C7]">
            <div className="text-[11px] text-[#7A827B] font-medium">Appel de fonds mensuel</div>
            <div className="font-semibold text-[#1C2320] mt-0.5">
              Strictement séparé · 0 tâche incluse
            </div>
          </div>
        </div>
      )}

      {/* Onglets sobres */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#DDD5C7] pb-3">
        <button
          type="button"
          onClick={() => setActiveTab('leaderboard')}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold transition-colors cursor-pointer border ${
            activeTab === 'leaderboard'
              ? 'bg-[#1E4D3E] text-white border-[#1E4D3E]'
              : 'bg-[#F6F2EA] text-[#535B55] border-[#DDD5C7] hover:text-[#1C2320]'
          }`}
        >
          <Trophy className="w-3.5 h-3.5" />
          <span>Relance classement ({lpSent.length})</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('stay')}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold transition-colors cursor-pointer border ${
            activeTab === 'stay'
              ? 'bg-[#1E4D3E] text-white border-[#1E4D3E]'
              : 'bg-[#F6F2EA] text-[#535B55] border-[#DDD5C7] hover:text-[#1C2320]'
          }`}
        >
          <CalendarDays className="w-3.5 h-3.5" />
          <span>Rappel séjour J-1 ({stayReminders.length})</span>
        </button>

        <button
          type="button"
          onClick={() => setActiveTab('outbox')}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold transition-colors cursor-pointer border ${
            activeTab === 'outbox'
              ? 'bg-[#1E4D3E] text-white border-[#1E4D3E]'
              : 'bg-[#F6F2EA] text-[#535B55] border-[#DDD5C7] hover:text-[#1C2320]'
          }`}
        >
          <Inbox className="w-3.5 h-3.5" />
          <span>Journal tests en direct ({outbox.length})</span>
        </button>
      </div>

      {/* Chargement initial */}
      {loading && !data ? (
        <div className="py-8 text-center text-xs text-[#7A827B] flex items-center justify-center gap-2">
          <RefreshCw className="w-4 h-4 animate-spin text-[#1E4D3E]" />
          <span>Calcul de la simulation en cours...</span>
        </div>
      ) : (
        <>
          {/* ONGLET 1 : RELANCE DERNIER AU CLASSEMENT */}
          {activeTab === 'leaderboard' && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="text-xs text-[#535B55]">
                  Tâches libres au Magasin : <strong className="font-mono text-[#1C2320]">{lpSim.free_tasks_count ?? 0}</strong>
                  {' · '}
                  Moyenne des classés : <strong className="font-mono text-[#1C2320]">{formatPts(lpSim.family_avg_points)} pts</strong>
                </div>
                <label className="inline-flex items-center gap-2 text-xs text-[#535B55] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={ignoreGuards}
                    onChange={(e) => setIgnoreGuards(e.target.checked)}
                    className="rounded border-[#B9AD98] text-[#1E4D3E] focus:ring-[#1E4D3E]"
                  />
                  <span>Forcer l&apos;aperçu HTML même si un garde-fou bloque l&apos;envoi</span>
                </label>
              </div>

              {/* Aperçus prêts à inspecter */}
              {lpSent.length > 0 ? (
                <div className="space-y-2.5">
                  {lpSent.map((item, idx) => (
                    <div
                      key={`${item.member_id}-${idx}`}
                      className="p-3.5 rounded-[6px] bg-[#F6EFE0]/60 border border-[#DFCCA3] flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <Mail className="w-4 h-4 text-[#9A7026] shrink-0" />
                          <span className="text-sm font-semibold text-[#1C2320]">{item.member_name}</span>
                          <span className="text-[11px] font-mono text-[#7A827B] truncate">{item.member_email}</span>
                        </div>
                        <p className="text-xs text-[#535B55]">
                          {item.simulated_without_guards
                            ? `Aperçu forcé (${item.bypassed_guard_reason})`
                            : item.is_monthly_followup
                            ? 'Rappel mensuel prévu (resté dernier au classement)'
                            : 'Relance immédiate prévue (passage dernier au classement)'}
                          {' · '}
                          <span className="font-mono">{formatPts(item.member_points)} pts</span> vs moyenne <span className="font-mono">{formatPts(item.family_avg_points)} pts</span>
                          {' · '}
                          {item.free_tasks_suggested} tâche(s) proposée(s)
                        </p>
                      </div>

                      {item.email_preview && (
                        <button
                          type="button"
                          onClick={() => handleOpenPreview(item.email_preview)}
                          className="shrink-0 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold bg-[#1E4D3E] hover:bg-[#15392E] text-white transition-colors cursor-pointer"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Voir l&apos;e-mail</span>
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="p-3.5 rounded-[6px] bg-[#E6EFEA]/70 border border-[#C6DCD0] text-xs text-[#1E4D3E] flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>
                    Aucun e-mail de relance classement ne partirait aujourd&apos;hui (tous les garde-fous anti-spam filtrent proprement). Cochez la case ci-dessus pour prévisualiser le rendu HTML malgré tout.
                  </span>
                </div>
              )}

              {/* Détail des 5 associés classés */}
              <div className="space-y-1.5">
                <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7A827B]">
                  Décision par associé inclus dans le classement ({lpSnapshot.length})
                </div>
                <div className="divide-y divide-[#EDE7DB] border border-[#DDD5C7] rounded-[6px] bg-white overflow-hidden">
                  {lpSnapshot.map((row) => (
                    <div key={row.member_id} className="px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 text-xs">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="font-semibold text-[#1C2320]">{row.member_name}</span>
                        <span className="font-mono text-[11px] text-[#7A827B]">
                          {formatPts(row.points)} pts · {row.active_tasks_count} en cours
                        </span>
                      </div>
                      <span className={`text-[11px] font-medium ${
                        row.decision === 'would_send'
                          ? 'text-[#B44D32] font-semibold'
                          : 'text-[#535B55]'
                      }`}>
                        {row.reason}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Vérification explicite des parents exclus */}
              {lpExcluded.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7A827B]">
                    Associés facultatifs — strictement exclus des relances ({lpExcluded.length})
                  </div>
                  <div className="divide-y divide-[#EDE7DB] border border-[#DDD5C7] rounded-[6px] bg-[#F6F2EA]/70 overflow-hidden">
                    {lpExcluded.map((p) => (
                      <div key={p.member_id} className="px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[#1C2320]">{p.member_name}</span>
                          <span className="text-[11px] font-mono text-[#7A827B]">{formatPts(p.member_points)} pts volontaires</span>
                        </div>
                        <span className="text-[11px] font-semibold text-[#1E4D3E]">
                          {p.reason_label || 'Participation facultative — 0 e-mail de relance'}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ONGLET 2 : RAPPEL SÉJOUR J-1 */}
          {activeTab === 'stay' && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="text-xs text-[#535B55]">
                  Tâches sur place libres au Magasin : <strong className="font-mono text-[#1C2320]">{staySim.available_onsite_count ?? 0}</strong>
                </div>
                <label className="inline-flex items-center gap-2 text-xs text-[#535B55] cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={includeNextStay}
                    onChange={(e) => setIncludeNextStay(e.target.checked)}
                    className="rounded border-[#B9AD98] text-[#1E4D3E] focus:ring-[#1E4D3E]"
                  />
                  <span>Simuler aussi le prochain séjour confirmé à venir (&gt; 25 h)</span>
                </label>
              </div>

              {stayReminders.length > 0 ? (
                <div className="space-y-2.5">
                  {stayReminders.map((rem, idx) => (
                    <div
                      key={`${rem.reservation_id}-${rem.member_id}-${idx}`}
                      className="p-3.5 rounded-[6px] bg-white border border-[#DDD5C7] flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-sm font-semibold text-[#1C2320]">{rem.member_name}</span>
                          <span className="text-[11px] px-2 py-0.5 rounded-[6px] bg-[#E8EFF3] text-[#35586C] font-medium">
                            {rem.scenario === 'within_24h_window'
                              ? `Dans la fenêtre J-1 (${rem.hours_until_arrival} h)`
                              : `Prochain séjour (dans ${Math.round(Number(rem.hours_until_arrival || 0) / 24)} j)`}
                          </span>
                        </div>
                        <p className="text-xs text-[#535B55]">
                          {rem.property_name} · arrivée le <span className="font-mono">{rem.start_date}</span> à <span className="font-mono">{rem.arrival_time}</span>
                          {' · '}
                          {rem.assigned_onsite_count} tâche(s) déjà prise(s) · {Math.min(5, rem.available_onsite_count || 0)} suggérée(s)
                        </p>
                      </div>

                      {rem.email_preview && (
                        <button
                          type="button"
                          onClick={() => handleOpenPreview(rem.email_preview)}
                          className="shrink-0 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold bg-[#1E4D3E] hover:bg-[#15392E] text-white transition-colors cursor-pointer"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Voir l&apos;e-mail</span>
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="p-4 rounded-[6px] bg-[#F6F2EA] border border-[#DDD5C7] text-xs text-[#535B55]">
                  Aucun séjour confirmé éligible (hors parents facultatifs) détecté dans cette fenêtre.
                </div>
              )}

              {staySkipped.length > 0 && (
                <div className="space-y-1.5">
                  <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7A827B]">
                    Séjours ignorés / exclus ({staySkipped.length})
                  </div>
                  <div className="divide-y divide-[#EDE7DB] border border-[#DDD5C7] rounded-[6px] bg-[#F6F2EA]/70 overflow-hidden">
                    {staySkipped.map((sk, idx) => (
                      <div key={idx} className="px-3.5 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs">
                        <span className="font-medium text-[#1C2320]">
                          {sk.member_name || `Séjour #${sk.reservation_id}`} {sk.start_date ? `(${sk.start_date})` : ''}
                        </span>
                        <span className="text-[11px] text-[#1E4D3E] font-medium">
                          {sk.reason_label || sk.reason}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* ONGLET 3 : JOURNAL DES E-MAILS INTERCEPTÉS EN DIRECT */}
          {activeTab === 'outbox' && (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <p className="text-xs text-[#535B55]">
                  Chaque action que vous testez sur le site (prendre/valider une tâche, proposer, commenter) qui déclencherait un e-mail apparaît ici sans rien envoyer.
                </p>
                {outbox.length > 0 && (
                  <button
                    type="button"
                    onClick={handleClearOutbox}
                    disabled={clearing}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[6px] text-xs font-semibold text-[#8E351F] bg-[#F8EAE5] hover:bg-[#F1D8CF] border border-[#E6B8A9] transition-colors cursor-pointer disabled:opacity-50"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Vider le journal</span>
                  </button>
                )}
              </div>

              {outbox.length === 0 ? (
                <div className="p-5 rounded-[6px] bg-[#F6F2EA] border border-[#DDD5C7] text-center text-xs text-[#535B55]">
                  Aucun e-mail intercepté pour le moment. Testez une action sur une tâche puis cliquez sur Actualiser pour voir apparaître ici les e-mails qui auraient été envoyés.
                </div>
              ) : (
                <div className="divide-y divide-[#EDE7DB] border border-[#DDD5C7] rounded-[6px] bg-white overflow-hidden">
                  {outbox.map((item) => (
                    <div key={item.id} className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-[11px] font-semibold px-2 py-0.5 rounded-[6px] bg-[#F6EFE0] text-[#9A7026] border border-[#E5D5B2]">
                            {TRIGGER_LABELS[item.trigger_action] || item.trigger_action}
                          </span>
                          <span className="text-[11px] font-mono text-[#7A827B]">
                            {formatDateTimeFr(item.created_at)}
                          </span>
                        </div>
                        <div className="text-sm font-semibold text-[#1C2320] truncate">
                          {item.subject}
                        </div>
                        <div className="text-xs text-[#535B55]">
                          Destinataire(s) prévu(s) :{' '}
                          <strong className="text-[#1C2320]">
                            {(item.recipients_names && item.recipients_names.length > 0
                              ? item.recipients_names
                              : item.recipients || []
                            ).join(', ') || '—'}
                          </strong>
                          {item.recipients && item.recipients.length > 0 && (
                            <span className="text-[#7A827B] font-mono text-[11px]"> ({item.recipients.join(', ')})</span>
                          )}
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => handleOpenPreview(item)}
                        className="shrink-0 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-[6px] text-xs font-semibold bg-[#1E4D3E] hover:bg-[#15392E] text-white transition-colors cursor-pointer"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>Voir le mail</span>
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* Modale d'aperçu HTML autonome (si le parent ne fournit pas onViewEmail) */}
      {!onViewEmail && (
        <EmailPreviewModal
          isOpen={Boolean(localPreviewEmail)}
          email={localPreviewEmail}
          onClose={() => setLocalPreviewEmail(null)}
        />
      )}
    </div>
  );
}
