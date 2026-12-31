import { prepareFileForUpload, friendlyErrorMessage, uploadUniversalDocument, DIRECT_UPLOAD_THRESHOLD } from './utils/fileUpload';

const API_BASE = '/api';

/**
 * Normalise et extrait un message d'erreur textuel lisible à partir d'une réponse API ou exception.
 * Empêche formellement tout affichage '[object Object]'.
 */
export function parseApiError(err, fallback = 'Une erreur est survenue') {
  if (!err) return fallback;
  if (typeof err === 'string') {
    if (err.includes('[object Object]')) return fallback;
    return err;
  }
  if (err.detail) {
    if (typeof err.detail === 'string') return err.detail;
    if (typeof err.detail === 'object') {
      return err.detail.error || err.detail.message || JSON.stringify(err.detail);
    }
  }
  if (err.error) {
    if (typeof err.error === 'string') return err.error;
    if (typeof err.error === 'object') {
      return err.error.message || err.error.error || JSON.stringify(err.error);
    }
  }
  if (err.message && typeof err.message === 'string' && !err.message.includes('[object Object]')) {
    return err.message;
  }
  try {
    const serialized = JSON.stringify(err);
    if (serialized && serialized !== '{}') return serialized;
  } catch {}
  return fallback;
}

/**
 * Émetteur d'événements pour le centre d'alerte global fail-fast
 */
export function emitAppError(detail) {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(
      new CustomEvent('app-error', {
        detail: {
          url: detail.url || 'Inconnue',
          method: detail.method || 'GET',
          status: detail.status ?? 0,
          message: detail.message || 'Erreur API inconnue',
          timestamp: Date.now(),
        },
      })
    );
  }
}

/**
 * Émetteur d'événements pour le système de notification des e-mails simulés ou envoyés
 */
export function triggerEmailNotification(email) {
  if (typeof window !== 'undefined' && email) {
    window.dispatchEvent(
      new CustomEvent('email-dispatched', {
        detail: email,
      })
    );
  }
}

// Suivi du déchargement de page pour éviter les faux positifs HTTP 0 (reset sur pageshow pour bfcache mobile)
let isPageUnloading = false;
if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => { isPageUnloading = true; });
  window.addEventListener('pagehide', () => { isPageUnloading = true; });
  window.addEventListener('pageshow', () => { isPageUnloading = false; });
}

// Wrapper surveillé pour intercepter toutes les erreurs réseau et réponses HTTP non-ok (4xx, 5xx)
const _nativeFetch = (typeof window !== 'undefined' ? window.fetch.bind(window) : globalThis.fetch);

async function monitoredFetch(input, init = {}) {
  const method = (init && init.method) ? init.method.toUpperCase() : 'GET';
  const url = typeof input === 'string' ? input : (input?.url || (input?.toString ? input.toString() : ''));
  const silentError = Boolean(init?.silentError);

  let res;
  try {
    res = await _nativeFetch(input, init);
  } catch (netErr) {
    const isAbort = netErr?.name === 'AbortError' || netErr?.message?.includes('aborted');
    const isOffline = typeof navigator !== 'undefined' && navigator.onLine === false;
    const isHidden = typeof document !== 'undefined' && document.visibilityState === 'hidden';
    if (method === 'GET' && !isAbort && !isPageUnloading && !isOffline && !isHidden) {
      // Jusqu'à 2 retries doux (600 ms puis 1800 ms) pour absorber le réveil radio mobile (4G/Wi-Fi)
      for (const delayMs of [600, 1800]) {
        try {
          await new Promise((resolve) => setTimeout(resolve, delayMs));
          if (typeof navigator !== 'undefined' && navigator.onLine === false) break;
          res = await _nativeFetch(input, init);
          break;
        } catch (retryErr) {
          netErr = retryErr;
        }
      }
    }

    if (!res) {
      const errorMsg = netErr?.message || 'Erreur réseau (serveur inaccessible ou connexion interrompue)';
      const nowHidden = typeof document !== 'undefined' && document.visibilityState === 'hidden';
      const nowOffline = typeof navigator !== 'undefined' && navigator.onLine === false;
      const shouldMute = isPageUnloading || isAbort || silentError || nowHidden || nowOffline;
      if (!shouldMute) {
        emitAppError({
          url,
          method,
          status: 0,
          message: errorMsg,
        });
      }
      try {
        netErr._handledByGlobalAlert = true;
      } catch (_) {}
      throw netErr;
    }
  }

  // Interception du header HTTP X-Email-Dispatched si présent
  const emailDispatchedHeader = res.headers.get('x-email-dispatched') || res.headers.get('_email_dispatched');
  if (emailDispatchedHeader) {
    try {
      const parsedEmail = JSON.parse(emailDispatchedHeader);
      triggerEmailNotification(parsedEmail);
    } catch (_) {}
  }

  // Interception universelle des e-mails dispatchés lors de l'appel res.json()
  const origJson = res.json.bind(res);
  res.json = async () => {
    const data = await origJson();
    if (data && typeof data === 'object') {
      const emailDetail = data._email_dispatched || data.email_dispatched;
      if (emailDetail) {
        triggerEmailNotification(emailDetail);
      }
    }
    return data;
  };

  // Détection fail-fast si l'API retourne du HTML au lieu de JSON (ex: fallback SPA Vercel)
  const contentType = res.headers.get('content-type') || '';
  const isApiCall = typeof url === 'string' && (url.startsWith('/api') || url.includes('/api/'));
  if (isApiCall && contentType.includes('text/html')) {
    const errorMsg = "Réponse serveur invalide : l'API a retourné une page HTML au lieu de données JSON (Problème de routage Vercel / API hors ligne).";
    emitAppError({
      url,
      method,
      status: res.status,
      message: errorMsg,
    });
    const customErr = new Error(errorMsg);
    try {
      customErr._handledByGlobalAlert = true;
    } catch (_) {}
    throw customErr;
  }

  if (!res.ok) {
    let detailMsg = `HTTP ${res.status}${res.statusText ? ` (${res.statusText})` : ''}`;
    try {
      const clone = res.clone();
      if (contentType.includes('application/json')) {
        const json = await clone.json();
        if (json) {
          detailMsg = parseApiError(json, detailMsg);
        }
      } else {
        const text = await clone.text();
        if (text && text.trim()) {
          detailMsg = text.trim().slice(0, 500);
        }
      }
    } catch (_) {}

    if (!init?.silentError) {
      emitAppError({
        url,
        method,
        status: res.status,
        message: typeof detailMsg === 'object' ? JSON.stringify(detailMsg) : String(detailMsg),
      });
    }
  }

  return res;
}

// Shadow global fetch for all API calls in this module
const fetch = monitoredFetch;

// Helper to inject Authorization header if token exists in localStorage
function getAuthHeaders(extraHeaders = {}) {
  const token = localStorage.getItem('sci_token');
  const headers = { ...extraHeaders };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return headers;
}

function getAuthJsonHeaders(extraHeaders = {}) {
  return getAuthHeaders({ 'Content-Type': 'application/json', ...extraHeaders });
}

// ==================== CACHE STALE-WHILE-REVALIDATE (SWR) HYBRIDE MÉMOIRE + SESSIONSTORAGE ====================
// Offre un affichage immédiat (0 ms) des scrutins, tâches et données clés lors de la navigation
// tout en garantissant une revalidation automatique en arrière-plan et une invalidation chirurgicale sur mutation.

const memoryCache = new Map();
const inFlightRequests = new Map();

const SESSION_PREFIX = 'sci_swr_';

/**
 * Récupère une entrée en cache pour affichage instantané (Stale-While-Revalidate).
 * Priorité : Mémoire vive (< 1ms) puis sessionStorage (< 5ms).
 */
export function getCachedData(key) {
  if (!key) return null;

  // 1. Recherche en mémoire vive
  if (memoryCache.has(key)) {
    const entry = memoryCache.get(key);
    if (Date.now() - entry.timestamp < (entry.ttl || 300000)) {
      return entry.data;
    }
  }

  // 2. Recherche de secours en sessionStorage
  if (typeof window !== 'undefined' && window.sessionStorage) {
    try {
      const raw = sessionStorage.getItem(`${SESSION_PREFIX}${key}`);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Date.now() - parsed.timestamp < (parsed.ttl || 300000)) {
          memoryCache.set(key, parsed);
          return parsed.data;
        } else {
          sessionStorage.removeItem(`${SESSION_PREFIX}${key}`);
        }
      }
    } catch (_) {}
  }

  return null;
}

/**
 * Enregistre une donnée en cache (Mémoire + SessionStorage).
 */
export function setCachedData(key, data, ttlMs = 120000) {
  if (!key || data === undefined) return;
  const entry = { data, timestamp: Date.now(), ttl: ttlMs };
  memoryCache.set(key, entry);

  if (typeof window !== 'undefined' && window.sessionStorage) {
    try {
      sessionStorage.setItem(`${SESSION_PREFIX}${key}`, JSON.stringify(entry));
    } catch (_) {}
  }
}

/**
 * Invalide les requêtes en cours et purge le cache mémoire et session.
 * Appelé systématiquement lors des mutations (votes, création de tâche, etc.).
 */
export function invalidateApiCache(prefixOrKey = '') {
  if (!prefixOrKey) {
    inFlightRequests.clear();
    memoryCache.clear();
    if (typeof window !== 'undefined' && window.sessionStorage) {
      try {
        const keys = Object.keys(sessionStorage).filter(k => k.startsWith(SESSION_PREFIX));
        keys.forEach(k => sessionStorage.removeItem(k));
      } catch (_) {}
    }
    return;
  }

  // Normalisation pour matcher aussi bien '/api/projects', 'projects', 'projects/pending', etc.
  const normalizedKey = String(prefixOrKey).replace(/^\/api\//, '').replace(/^\//, '');
  const matchTargets = [prefixOrKey, normalizedKey];
  if (normalizedKey.includes('/')) {
    matchTargets.push(normalizedKey.split('/')[0]);
  }

  const matchesKey = (k) => {
    if (!k) return false;
    return matchTargets.some(target => k === target || k.startsWith(target) || k.includes(target) || target.includes(k));
  };

  // Nettoyage inFlight
  for (const k of inFlightRequests.keys()) {
    if (matchesKey(k)) {
      inFlightRequests.delete(k);
    }
  }

  // Nettoyage memoryCache
  for (const k of memoryCache.keys()) {
    if (matchesKey(k)) {
      memoryCache.delete(k);
    }
  }

  // Nettoyage sessionStorage
  if (typeof window !== 'undefined' && window.sessionStorage) {
    try {
      const keys = Object.keys(sessionStorage).filter(k => {
        const stripped = k.startsWith(SESSION_PREFIX) ? k.slice(SESSION_PREFIX.length) : k;
        return matchesKey(stripped) || matchTargets.some(target => k.includes(target));
      });
      keys.forEach(k => sessionStorage.removeItem(k));
    } catch (_) {}
  }
}

// Alias canoniques SWR
export const invalidateCache = invalidateApiCache;

export function mutate(key, data) {
  if (data !== undefined) {
    setCachedData(key, data);
  } else {
    invalidateApiCache(key);
  }
}

/**
 * Exécute un fetch avec déduplication des requêtes en vol et mise en cache SWR véritable.
 * Si les données sont en cache et qu'aucun forceRefresh n'est demandé :
 * - Retourne instantanément la donnée en cache (< 1ms).
 * - Déclenche une revalidation silencieuse en arrière-plan sans bloquer l'UI.
 */
export async function swrFetch(cacheKey, fetcher, options = {}) {
  const forceRefresh = options?.forceRefresh === true;
  const silentError = Boolean(options?.silentError);

  // 1. SWR instantané : si données en cache et pas de rafraîchissement forcé
  if (!forceRefresh) {
    const cached = getCachedData(cacheKey);
    if (cached !== null && cached !== undefined) {
      // Revalidation silencieuse en arrière-plan si aucune requête identique n'est déjà en vol
      if (!inFlightRequests.has(cacheKey)) {
        const bgPromise = (async () => {
          try {
            const fresh = await fetcher({ silentError: true });
            if (fresh !== undefined && fresh !== null) {
              setCachedData(cacheKey, fresh, options.ttl || 120000);
            }
            return fresh;
          } catch (_) {
            // Erreur silencieuse en arrière-plan, la donnée en cache reste valide
            return cached;
          } finally {
            inFlightRequests.delete(cacheKey);
          }
        })();
        inFlightRequests.set(cacheKey, bgPromise);
      }
      return cached;
    }
  }

  // 2. Déduplication : si une requête identique est déjà en vol AU MÊME INSTANT t, mutualiser la Promise
  if (inFlightRequests.has(cacheKey)) {
    return inFlightRequests.get(cacheKey);
  }

  const promise = (async () => {
    try {
      const freshData = await fetcher({ silentError });
      if (freshData !== undefined && freshData !== null) {
        setCachedData(cacheKey, freshData, options.ttl || 120000);
      }
      return freshData;
    } finally {
      inFlightRequests.delete(cacheKey);
    }
  })();

  inFlightRequests.set(cacheKey, promise);
  return promise;
}

// Auth & Users
export async function loginUser(prenom, password) {
  const cleanPrenom = (typeof prenom === 'string' && prenom.trim()) ? prenom.trim() : '';
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prenom: cleanPrenom, password: (password || '').trim() }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la connexion');
  }
  invalidateApiCache();
  return res.json();
}

export async function requestPasswordReset(prenom) {
  const cleanPrenom = (typeof prenom === 'string' && prenom.trim()) ? prenom.trim() : '';
  const res = await fetch(`${API_BASE}/auth/forgot-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prenom: cleanPrenom }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la réinitialisation du mot de passe');
  }
  return res.json();
}

export async function fetchUsers(options = {}) {
  return swrFetch('users', async () => {
    const res = await fetch(`${API_BASE}/users`, {
      headers: getAuthHeaders()
    });
    if (!res.ok) throw new Error('Erreur lors du chargement des utilisateurs');
    return res.json();
  }, { ttl: 300000, forceRefresh: options?.forceRefresh });
}

export async function fetchProperties(options = {}) {
  return swrFetch('properties', async () => {
    const res = await fetch(`${API_BASE}/properties`, {
      headers: getAuthHeaders()
    });
    if (!res.ok) throw new Error('Erreur lors du chargement des propriétés');
    return res.json();
  }, { ttl: 300000, forceRefresh: options?.forceRefresh });
}


// Issues
export async function fetchIssues(params = {}) {
  const query = new URLSearchParams();
  if (params.status && params.status !== 'Tous') query.append('status', params.status);
  if (params.priority && params.priority !== 'Toutes') query.append('priority', params.priority);
  if (params.category && params.category !== 'Toutes') query.append('category', params.category);
  if (params.property_id) query.append('property_id', params.property_id);

  const res = await fetch(`${API_BASE}/issues?${query.toString()}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des problèmes');
  return res.json();
}

export async function createIssue(data) {
  const res = await fetch(`${API_BASE}/issues`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création de l\'incident');
  }
  return res.json();
}

export async function uploadPhoto(file) {
  const preparedFile = await prepareFileForUpload(file);
  const formData = new FormData();
  formData.append('file', preparedFile);

  let res;
  try {
    res = await fetch(`${API_BASE}/issues/upload-photo`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData,
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function uploadPhotos(files) {
  const formData = new FormData();
  for (let i = 0; i < files.length; i++) {
    const prepared = await prepareFileForUpload(files[i]);
    formData.append('files', prepared);
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/issues/upload-photos`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData,
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function updateIssue(issueId, data) {
  const res = await fetch(`${API_BASE}/issues/${issueId}`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de la mise à jour de l\'incident');
  return res.json();
}

export async function addIssueComment(issueId, data) {
  const res = await fetch(`${API_BASE}/issues/${issueId}/comments`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de l\'ajout du commentaire');
  return res.json();
}


// Reservations
export async function fetchReservations(params = {}, options = {}) {
  const query = new URLSearchParams();
  if (params.property_id) query.append('property_id', params.property_id);
  if (params.year) query.append('year', params.year);
  if (params.status && params.status !== 'Tous') query.append('status', params.status);
  if (params.include_past) query.append('include_past', 'true');
  const qStr = query.toString();
  const cacheKey = `reservations${qStr ? `?${qStr}` : ''}`;

  return swrFetch(cacheKey, async ({ silentError } = {}) => {
    const res = await fetch(`${API_BASE}/reservations?${qStr}`, {
      headers: getAuthHeaders(),
      silentError: Boolean(silentError || options?.silentError),
    });
    if (!res.ok) throw new Error('Erreur lors de la récupération des réservations');
    return res.json();
  }, { ttl: 30000, forceRefresh: options?.forceRefresh, silentError: options?.silentError });
}

export async function createReservation(data) {
  const res = await fetch(`${API_BASE}/reservations`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la réservation');
  }
  invalidateApiCache('reservations');
  return res.json();
}

export async function updateReservation(resId, data) {
  const res = await fetch(`${API_BASE}/reservations/${resId}`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de la mise à jour de la réservation');
  invalidateApiCache('reservations');
  return res.json();
}

export async function deleteReservation(resId) {
  const res = await fetch(`${API_BASE}/reservations/${resId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression de la réservation');
  invalidateApiCache('reservations');
  return true;
}


// Projects & Voting System
export async function fetchProjects(params = {}, options = {}) {
  const query = new URLSearchParams();
  if (params.property_id) query.append('property_id', params.property_id);
  if (params.status && params.status !== 'Tous') query.append('status', params.status);
  const qStr = query.toString();
  const cacheKey = `projects${qStr ? `?${qStr}` : ''}`;

  return swrFetch(cacheKey, async ({ silentError } = {}) => {
    const res = await fetch(`${API_BASE}/projects?${qStr}`, {
      headers: getAuthHeaders(),
      silentError: Boolean(silentError || options?.silentError),
    });
    if (!res.ok) throw new Error('Erreur lors de la récupération des projets');
    return res.json();
  }, { ttl: 25000, forceRefresh: options?.forceRefresh, silentError: options?.silentError });
}

export async function createProject(data) {
  const res = await fetch(`${API_BASE}/projects`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création du projet');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function updateProject(projectId, data) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/review`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour du projet');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function reviewProject(projectId, data) {
  return updateProject(projectId, data);
}

export async function updateProjectCost(projectId, estimatedCost, coordinatorNotes) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/cost`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({
      estimated_cost: estimatedCost,
      coordinator_notes: coordinatorNotes
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour du coût estimé');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function uploadProjectDocuments(files) {
  const formData = new FormData();
  for (let i = 0; i < files.length; i++) {
    const prepared = await prepareFileForUpload(files[i]);
    formData.append('files', prepared);
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/projects/upload-documents`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData,
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function approveProjectByCoordinator(projectId, approvalData) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/approve`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(approvalData),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'approbation du projet par le coordinateur');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function castProjectVote(projectId, data) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/vote`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'enregistrement du vote');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function fetchProjectComments(projectId, options = {}) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/comments`, {
    headers: getAuthHeaders(),
    silentError: Boolean(options?.silentError),
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des commentaires du projet');
  return res.json();
}

export async function addProjectComment(projectId, data) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/comments`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'ajout du commentaire au projet');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function rejectAndReopenProject(projectId) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/reject-and-reopen`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la réouverture du scrutin');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return res.json();
}

export async function deleteProject(projectId) {
  const res = await fetch(`${API_BASE}/projects/${projectId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la suppression du projet');
  }
  invalidateApiCache('projects');
  invalidateApiCache('/api/projects');
  invalidateApiCache('/api/projects/pending');
  return true;
}




// Member Availabilities & Smart Match (Crossed Calendar)
export async function fetchAvailabilities(propertyId, year = 2026) {
  const res = await fetch(`${API_BASE}/availabilities?property_id=${propertyId}&year=${year}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des disponibilités');
  return res.json();
}

export async function setAvailability(data) {
  const res = await fetch(`${API_BASE}/availabilities`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de l\'enregistrement de la disponibilité');
  return res.json();
}

export async function setAvailabilitiesBatch(data) {
  const res = await fetch(`${API_BASE}/availabilities/batch`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de l\'enregistrement des disponibilités');
  return res.json();
}

export async function fetchSmartMatch(propertyId, year = 2026) {
  const res = await fetch(`${API_BASE}/availabilities/smart-match?property_id=${propertyId}&year=${year}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du calcul Smart Match');
  return res.json();
}


// Maintenance Tasks & Stay Checklist
export async function fetchMaintenanceTasks(propertyId) {
  const query = propertyId ? `?property_id=${propertyId}` : '';
  const res = await fetch(`${API_BASE}/maintenance-tasks${query}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des tâches de maintenance');
  return res.json();
}

export async function createMaintenanceTask(data) {
  const res = await fetch(`${API_BASE}/maintenance-tasks`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création de la tâche');
  }
  return res.json();
}

export async function deleteMaintenanceTask(taskId) {
  const res = await fetch(`${API_BASE}/maintenance-tasks/${taskId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression de la tâche');
  return true;
}

export async function fetchReservationTasks(reservationId) {
  const res = await fetch(`${API_BASE}/reservations/${reservationId}/tasks`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des tâches attribuées au séjour');
  return res.json();
}

export async function toggleStayTask(reservationId, assignmentId) {
  const res = await fetch(`${API_BASE}/reservations/${reservationId}/tasks/${assignmentId}/toggle`, {
    method: 'PATCH',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du changement d\'état de la tâche');
  return res.json();
}

export async function fetchTaskDocuments(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/documents`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des documents de la tâche');
  return res.json();
}

export async function attachDocumentsToTask(taskId, documentIds) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/documents/attach`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...getAuthHeaders(),
    },
    body: JSON.stringify({ document_ids: documentIds }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Erreur lors de l'association des documents à la tâche");
  }
  invalidateApiCache('tasks');
  return res.json();
}

export async function attachDocumentsToProject(projectId, documentIds) {
  const res = await fetch(`${API_BASE}/projects/${projectId}/documents/attach`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...getAuthHeaders(),
    },
    body: JSON.stringify({ document_ids: documentIds }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Erreur lors de l'association des documents au scrutin");
  }
  invalidateApiCache('projects');
  return res.json();
}

export async function uploadTaskDocuments(files, taskId = null) {
  const formData = new FormData();
  for (let i = 0; i < files.length; i++) {
    const prepared = await prepareFileForUpload(files[i]);
    formData.append('files', prepared);
  }
  if (taskId) {
    formData.append('task_id', String(taskId));
  }
  let res;
  try {
    res = await fetch(`${API_BASE}/tasks/upload-documents`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData,
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function submitTaskCompletion(assignmentId, completionData) {
  const res = await fetch(`${API_BASE}/tasks/${assignmentId}/complete`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(completionData),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la soumission de la tâche');
  }
  return res.json();
}

export async function validateTaskCompletion(assignmentId) {
  const res = await fetch(`${API_BASE}/tasks/${assignmentId}/validate-completion`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la validation de la finalisation');
  }
  return res.json();
}

export async function fetchAdminDocuments(params = {}) {
  const query = new URLSearchParams();
  if (params.category && params.category !== 'all' && params.category !== 'Toutes') query.append('category', params.category);
  const res = await fetch(`${API_BASE}/documents?${query.toString()}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des documents administratifs');
  return res.json();
}

export const fetchDocuments = fetchAdminDocuments;

export async function fetchDocumentCategories() {
  const res = await fetch(`${API_BASE}/documents/categories`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des catégories de documents');
  return res.json();
}

export async function createDocumentCategory(data) {
  const res = await fetch(`${API_BASE}/documents/categories`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création de la catégorie');
  }
  return res.json();
}

export async function updateDocumentCategory(id, data) {
  const res = await fetch(`${API_BASE}/documents/categories/${id}`, {
    method: 'PUT',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour de la catégorie');
  }
  return res.json();
}

export async function deleteDocumentCategory(id) {
  const res = await fetch(`${API_BASE}/documents/categories/${id}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la suppression de la catégorie');
  }
  return res.json();
}

export async function uploadDocument(formData) {
  if (formData instanceof FormData) {
    const file = formData.get('file');
    if (file && typeof file.size === 'number' && file.size > DIRECT_UPLOAD_THRESHOLD) {
      const metadata = {
        organisme: formData.get('organisme') || 'SCI',
        title: formData.get('title') || 'Document',
        category: formData.get('category'),
        tags: formData.get('tags'),
        task_id: formData.get('task_id'),
        project_id: formData.get('project_id'),
        uploaded_by: formData.get('uploaded_by') || 'Henri Jamet',
      };
      return uploadUniversalDocument(file, metadata);
    }
  }

  let res;
  try {
    res = await fetch(`${API_BASE}/documents/upload`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function createAccountingTransaction(formData) {
  let res;
  try {
    res = await fetch(`${API_BASE}/accounting/transactions`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function deleteAdminDocument(idOrFilename) {
  const res = await fetch(`${API_BASE}/documents/${encodeURIComponent(idOrFilename)}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression du document');
  return res.json();
}

export const deleteDocument = deleteAdminDocument;

export async function updateDocument(id, data) {
  const res = await fetch(`${API_BASE}/documents/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors du renommage du document');
  }
  return res.json();
}

export const renameDocument = updateDocument;

export async function fetchMemberCurrentStayTasks(userName) {
  const res = await fetch(`${API_BASE}/members/${encodeURIComponent(userName)}/current-stay-tasks`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement de la checklist du membre');
  return res.json();
}

export async function fetchTasks(params = {}, options = {}) {
  const query = new URLSearchParams();
  if (params.user_name) query.append('user_name', params.user_name);
  if (params.property_id) query.append('property_id', params.property_id);
  if (params.category) query.append('category', params.category);
  const qStr = query.toString();
  const cacheKey = `tasks${qStr ? `?${qStr}` : ''}`;

  return swrFetch(cacheKey, async ({ silentError } = {}) => {
    const res = await fetch(`${API_BASE}/tasks${qStr ? `?${qStr}` : ''}`, {
      headers: getAuthHeaders(),
      silentError: Boolean(silentError || options?.silentError),
    });
    if (!res.ok) throw new Error('Erreur lors du chargement des tâches');
    return res.json();
  }, { ttl: 20000, forceRefresh: options?.forceRefresh, silentError: options?.silentError });
}

export async function createTask(taskData) {
  const res = await fetch(`${API_BASE}/tasks`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(taskData),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création de la tâche');
  }
  invalidateApiCache('tasks');
  return res.json();
}



// Vademecum Centralisé
export async function fetchVademecum(params = {}) {
  const query = new URLSearchParams();
  if (params.property_id) query.append('property_id', params.property_id);
  if (params.category && params.category !== 'Toutes') query.append('category', params.category);

  const res = await fetch(`${API_BASE}/vademecum?${query.toString()}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des fiches Vademecum');
  return res.json();
}

export async function createVademecumItem(data) {
  const res = await fetch(`${API_BASE}/vademecum`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la création de la fiche Vademecum');
  }
  invalidateApiCache('vademecum');
  return res.json();
}

export async function updateVademecumItem(itemId, data) {
  const res = await fetch(`${API_BASE}/vademecum/${itemId}`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data),
  });
  if (!res.ok) throw new Error('Erreur lors de la mise à jour de la fiche Vademecum');
  invalidateApiCache('vademecum');
  return res.json();
}

export async function deleteVademecumItem(itemId) {
  const res = await fetch(`${API_BASE}/vademecum/${itemId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression de la fiche Vademecum');
  invalidateApiCache('vademecum');
  return true;
}


export async function fetchHeatingStatus(options = {}) {
  const liveRefresh = Boolean(options?.refresh || options?.liveRefresh);
  const bypassCache = Boolean(liveRefresh || options?.forceRefresh || options?.force);
  return swrFetch('heating_status', async () => {
    const query = liveRefresh ? '?refresh=true' : '';
    const res = await fetch(`${API_BASE}/heating/status${query}`, {
      headers: getAuthHeaders(),
      silentError: options?.silentError ?? true,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(parseApiError(err, `HTTP ${res.status} sur /api/heating/status`));
    }
    return res.json();
  }, { forceRefresh: bypassCache });
}

export async function fetchHeatingTelemetryHistory(days) {
  const res = await fetch(`${API_BASE}/heating/telemetry-history?days=${days}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, `HTTP ${res.status} sur /api/heating/telemetry-history`));
  }
  return res.json();
}

export async function setHeatingMode(mode) {
  const res = await fetch(`${API_BASE}/heating/mode`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ mode }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de mode de chauffage ViCare'));
  }
  invalidateApiCache('heating');
  invalidateApiCache('heating_status');
  return res.json();
}

export async function setHeatingTemperature(target_temperature) {
  const res = await fetch(`${API_BASE}/heating/temperature`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ target_temperature }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de température ViCare'));
  }
  invalidateApiCache('heating');
  invalidateApiCache('heating_status');
  return res.json();
}

export async function setDhwMode(is_active) {
  const res = await fetch(`${API_BASE}/heating/dhw/mode`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ is_active: Boolean(is_active) }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de mode ECS'));
  }
  invalidateApiCache('heating');
  invalidateApiCache('heating_status');
  return res.json();
}

export async function setDhwTemperature(target_temperature) {
  const res = await fetch(`${API_BASE}/heating/dhw/temperature`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ target_temperature: Number(target_temperature) }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de consigne ECS'));
  }
  invalidateApiCache('heating');
  invalidateApiCache('heating_status');
  return res.json();
}

// Dashboard Stats
export async function fetchStats() {
  const res = await fetch(`${API_BASE}/stats`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des statistiques');
  return res.json();
}

// Auth Current User
export async function fetchCurrentUser(options = {}) {
  return swrFetch('current_user', async ({ silentError } = {}) => {
    const res = await fetch(`${API_BASE}/auth/me`, {
      headers: getAuthHeaders(),
      silentError: Boolean(silentError || options?.silentError),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status} : Erreur lors de la récupération du profil`);
    return res.json();
  }, { ttl: 60000, forceRefresh: options?.forceRefresh, silentError: options?.silentError });
}

// Rooms
export async function fetchRooms() {
  const res = await fetch(`${API_BASE}/rooms`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des chambres');
  return res.json();
}

// Reservations Stay Balance
export async function fetchStayBalance(year = 2026) {
  const res = await fetch(`${API_BASE}/reservations/balance?year=${year}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération de l\'équilibre des séjours');
  return res.json();
}

// Unified Tasks API
export async function fetchTaskById(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Tâche introuvable');
  return res.json();
}

export async function updateTask(taskId, data) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour de la tâche');
  }
  invalidateApiCache('tasks');
  return res.json();
}

export async function closeTask(taskId, completionData) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/close`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(completionData)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la clôture de la tâche');
  }
  invalidateApiCache('tasks');
  return res.json();
}

export async function requestTaskValidation(taskId, data = {}) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/submit-completion`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la demande de validation');
  }
  invalidateApiCache('tasks');
  return res.json();
}


export async function reviewTask(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/review`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la revue coordinateur');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('/api/tasks');
  invalidateApiCache(`tasks/${taskId}`);
  invalidateApiCache('workload');
  return res.json();
}

export async function validateTask(taskId, data = null) {
  const hasBody = data && typeof data === 'object' && Object.keys(data).length > 0;
  const res = await fetch(`${API_BASE}/tasks/${taskId}/validate`, {
    method: 'POST',
    headers: hasBody ? getAuthJsonHeaders() : getAuthHeaders(),
    ...(hasBody ? { body: JSON.stringify(data) } : {}),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la validation de la tâche');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('workload');
  return res.json();
}

export async function invalidateTask(taskId, explanation = '') {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/invalidate`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ explanation })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'invalidation de la tâche');
  }
  invalidateApiCache('tasks');
  return res.json();
}

export async function fetchTaskRecommendations(params = {}) {
  const query = new URLSearchParams();
  if (params.subject) query.append('subject', params.subject);
  if (params.category) query.append('category', params.category);
  if (params.difficulty || params.complexity) query.append('complexity', params.difficulty || params.complexity);
  if (params.urgency || params.priority) query.append('urgency', params.urgency || params.priority);
  if (params.deadline) query.append('deadline', params.deadline);
  if (params.onsite_presence !== undefined && params.onsite_presence !== null) {
    query.append('onsite_presence', String(Boolean(params.onsite_presence)));
  }
  if (params.taskId || params.task_id) query.append('task_id', params.taskId || params.task_id);
  if (params.limit) query.append('limit', params.limit);
  const qs = query.toString();
  const url = `${API_BASE}/tasks/recommendations${qs ? `?${qs}` : ''}`;
  const res = await fetch(url, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors du calcul des recommandations');
  }
  return res.json();
}

export async function claimTask(taskId, data = { mode: 'claim' }) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/claim`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(data || { mode: 'claim' }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour depuis le Magasin de tâches');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('/api/tasks');
  invalidateApiCache(`tasks/${taskId}`);
  invalidateApiCache('workload');
  invalidateApiCache('notifications');
  return res.json();
}

export async function claimTaskOnsite(taskId, data = { mode: 'claim' }) {
  return claimTask(taskId, data);
}

export async function fetchTaskEquitySummary(period = 'all') {
  const res = await fetch(`${API_BASE}/tasks/equity-summary?period=${encodeURIComponent(period)}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || "Erreur lors du chargement de l'équilibre participatif");
  }
  return res.json();
}

export async function fetchMembersList() {
  const res = await fetch(`${API_BASE}/members`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors du chargement des associés');
  }
  return res.json();
}

export async function updateMemberLeaderboardSetting(memberId, includeInLeaderboard) {
  const res = await fetch(`${API_BASE}/members/${memberId}/leaderboard-settings`, {
    method: 'PATCH',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ include_in_leaderboard: Boolean(includeInLeaderboard) }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la mise à jour du réglage de classement');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('workload');
  return res.json();
}

export async function fetchEmailPreviewSimulation({
  includeNextStay = true,
  ignoreGuards = false,
  limit = 30,
} = {}) {
  const qs = new URLSearchParams({
    include_next_stay: String(Boolean(includeNextStay)),
    ignore_guards: String(Boolean(ignoreGuards)),
    limit: String(limit),
  });
  const res = await fetch(`${API_BASE}/admin/email-preview/status-and-simulation?${qs.toString()}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors du chargement de la prévisualisation des e-mails');
  }
  return res.json();
}

export async function clearEmailPreviewOutbox() {
  const res = await fetch(`${API_BASE}/admin/email-preview/outbox`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la réinitialisation du journal de test');
  }
  return res.json();
}

export async function acceptTask(taskId, data = {}) {
  const hasBody = data && Object.keys(data).length > 0;
  const res = await fetch(`${API_BASE}/tasks/${taskId}/accept`, {
    method: 'POST',
    headers: hasBody ? getAuthJsonHeaders() : getAuthHeaders(),
    body: hasBody ? JSON.stringify(data) : undefined,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'acceptation de la tâche');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('/api/tasks');
  invalidateApiCache(`tasks/${taskId}`);
  return res.json();
}

export async function rejectTask(taskId, reason = '') {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/reject`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ reason })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors du refus de la tâche');
  }
  invalidateApiCache('tasks');
  invalidateApiCache('/api/tasks');
  invalidateApiCache(`tasks/${taskId}`);
  return res.json();
}

export async function deleteTask(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression de la tâche');
  invalidateApiCache('tasks');
  invalidateApiCache('/api/tasks');
  invalidateApiCache(`tasks/${taskId}`);
  return true;
}

// Task Comments & Reactions
export async function fetchTaskComments(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/comments`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des commentaires');
  return res.json();
}

export async function addTaskComment(taskId, commentData) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/comments`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(commentData)
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'ajout du commentaire');
  }
  invalidateApiCache('tasks');
  return res.json();
}

export async function reactToTaskComment(taskId, commentId, emoji, userName) {
  const cleanUserName = typeof userName === 'object' && userName !== null
    ? (userName.name || userName.prenom || 'Membre')
    : (userName || 'Membre');
  const res = await fetch(`${API_BASE}/tasks/${taskId}/comments/${commentId}/react`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ emoji, user_name: cleanUserName })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la réaction');
  }
  invalidateApiCache('tasks');
  return res.json();
}

export const fetchTaskMessages = fetchTaskComments;
export const addTaskMessage = addTaskComment;

// Piscine Telemetry
export async function fetchPiscineStatus(options = {}) {
  const res = await fetch(`${API_BASE}/pool/status?refresh=true`, {
    headers: getAuthHeaders(),
    silentError: options?.silentError ?? true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de la récupération du statut piscine Klereo');
  }
  const data = await res.json();
  invalidateApiCache('pool_status');
  return data;
}

export async function setPoolPumpMode(modeOrActive, author_name = undefined) {
  const is_active = typeof modeOrActive === 'boolean' ? modeOrActive : modeOrActive !== 'Arrêt' && modeOrActive !== 'arret' && modeOrActive !== 'off';
  const payload = {
    is_active,
    mode: is_active ? 'auto' : 'arret',
  };
  if (author_name !== undefined && author_name !== null) {
    payload.author_name = author_name;
  }
  const res = await fetch(`${API_BASE}/pool/pump/mode`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de mode de la pompe piscine'));
  }
  invalidateApiCache('pool');
  invalidateApiCache('pool_status');
  return res.json();
}

export async function setPoolHeatingMode(modeOrActive, target_temperature = undefined, author_name = undefined) {
  const is_active = typeof modeOrActive === 'boolean' ? modeOrActive : modeOrActive !== 'Arrêt' && modeOrActive !== 'arret' && modeOrActive !== 'off';
  const payload = {
    is_active,
    mode: is_active ? 'on' : 'off',
  };
  if (is_active && target_temperature !== undefined && target_temperature !== null) {
    payload.target_temperature = Number(target_temperature);
  }
  if (author_name !== undefined && author_name !== null) {
    payload.author_name = author_name;
  }
  const res = await fetch(`${API_BASE}/pool/heating/mode`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du changement de mode du chauffage piscine'));
  }
  invalidateApiCache('pool');
  invalidateApiCache('pool_status');
  return res.json();
}

export async function setPoolTemperature(target_temperature, author_name = undefined) {
  const payload = {
    target_temperature: Number(target_temperature),
  };
  if (author_name !== undefined && author_name !== null) {
    payload.author_name = author_name;
  }
  const res = await fetch(`${API_BASE}/pool/temperature`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la modification de la consigne piscine Klereo'));
  }
  invalidateApiCache('pool');
  invalidateApiCache('pool_status');
  return res.json();
}

// Open Banking DSP2 (Enable Banking & Swan France)
export async function fetchBankStatus(options = {}) {
  const isForceRefresh = Boolean(options?.forceRefresh || options?.refresh);
  if (isForceRefresh) {
    invalidateApiCache('bank_status');
  }
  return swrFetch('bank_status', async () => {
    const query = isForceRefresh ? '?refresh=true' : '';
    const res = await fetch(`${API_BASE}/banking/status${query}`, {
      headers: getAuthHeaders()
    });
    if (!res.ok) {
      let detail = '';
      try {
        const err = await res.json();
        detail = err.detail || err.message;
      } catch {
        try { detail = (await res.text()).slice(0, 150); } catch {}
      }
      throw new Error(detail || `Erreur lors de la récupération du statut bancaire (HTTP ${res.status})`);
    }
    return res.json();
  }, { forceRefresh: isForceRefresh });
}

export async function fetchBankAccounts() {
  const res = await fetch(`${API_BASE}/banking/accounts`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) {
    let detail = '';
    try {
      const err = await res.json();
      detail = err.detail || err.message;
    } catch {
      try { detail = (await res.text()).slice(0, 150); } catch {}
    }
    throw new Error(detail || `Erreur lors de la récupération des comptes bancaires (HTTP ${res.status})`);
  }
  return res.json();
}

export async function fetchBankTransactions(params = {}) {
  const query = new URLSearchParams();
  if (params.category) query.append('category', params.category);
  if (params.limit) query.append('limit', params.limit);
  const res = await fetch(`${API_BASE}/banking/transactions?${query.toString()}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) {
    let detail = '';
    try {
      const err = await res.json();
      detail = err.detail || err.message;
    } catch {
      try { detail = (await res.text()).slice(0, 150); } catch {}
    }
    throw new Error(detail || `Erreur lors de la récupération des transactions bancaires (HTTP ${res.status})`);
  }
  return res.json();
}

export async function triggerBankSync() {
  const res = await fetch(`${API_BASE}/banking/sync`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
  });
  if (!res.ok) {
    let detail = '';
    try {
      const err = await res.json();
      detail = err.detail || err.message;
    } catch {
      try { detail = (await res.text()).slice(0, 150); } catch {}
    }
    throw new Error(detail || `Erreur lors de la synchronisation bancaire (HTTP ${res.status})`);
  }
  invalidateApiCache('bank');
  invalidateApiCache('bank_status');
  return res.json();
}

export async function startBankAuth(redirectUrl) {
  const res = await fetch(`${API_BASE}/banking/auth/start`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ redirect_url: redirectUrl })
  });
  if (!res.ok) {
    let detail = '';
    try {
      const err = await res.json();
      detail = err.detail || err.message;
    } catch {
      try { detail = (await res.text()).slice(0, 150); } catch {}
    }
    throw new Error(detail || `Erreur lors de l'initialisation de l'authentification bancaire (HTTP ${res.status})`);
  }
  return res.json();
}

// ==========================================
// Paramètres & Profil Utilisateur (Settings)
// ==========================================

export async function fetchUserProfile() {
  try {
    const res = await fetch(`${API_BASE}/auth/profile`, {
      headers: getAuthHeaders()
    });
    if (res.ok) {
      const data = await res.json();
      localStorage.setItem('sci_user_profile', JSON.stringify(data));
      if (data.email) localStorage.setItem('sci_user_email', data.email);
      return data;
    }
  } catch (err) {
    console.warn('API /auth/profile indisponible, fallback local:', err);
  }

  // Fallback local résilient
  const cachedProfile = localStorage.getItem('sci_user_profile');
  if (cachedProfile) {
    try {
      return JSON.parse(cachedProfile);
    } catch (_) {}
  }

  const storedPrenom = localStorage.getItem('sci_user') || 'Henri';
  const storedEmail = localStorage.getItem('sci_user_email') || `${storedPrenom.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')}@sci-familiale.fr`;

  return {
    id: 1,
    prenom: storedPrenom,
    name: `${storedPrenom} Jamet`,
    email: storedEmail,
    role: storedPrenom.toLowerCase().includes('henri')
      ? 'Nu-propriétaire • Gérant & Coordinateur Opérationnel'
      : 'Membre Associé'
  };
}

export async function updateUserProfile(data) {
  try {
    const res = await fetch(`${API_BASE}/auth/profile`, {
      method: 'PATCH',
      headers: getAuthJsonHeaders(),
      body: JSON.stringify(data)
    });
    if (res.ok) {
      const updated = await res.json();
      localStorage.setItem('sci_user_profile', JSON.stringify(updated));
      if (updated.email) localStorage.setItem('sci_user_email', updated.email);
      return updated;
    } else {
      const err = await res.json().catch(() => ({}));
      if (err.detail) throw new Error(err.detail);
    }
  } catch (err) {
    if (err.message && !err.message.includes('fetch')) {
      throw err;
    }
    console.warn('API /auth/profile PATCH fallback local:', err);
  }

  // Fallback local résilient
  if (data.email) {
    localStorage.setItem('sci_user_email', data.email);
  }
  const cachedProfile = localStorage.getItem('sci_user_profile');
  let profileObj = cachedProfile ? JSON.parse(cachedProfile) : {};
  profileObj = { ...profileObj, ...data };
  localStorage.setItem('sci_user_profile', JSON.stringify(profileObj));
  return profileObj;
}

export async function changeUserPassword({ currentPassword, newPassword, confirmPassword }) {
  // Validation côté client
  if (!newPassword || !newPassword.trim()) {
    throw new Error('Veuillez saisir votre nouveau mot de passe.');
  }
  if (confirmPassword !== undefined && newPassword !== confirmPassword) {
    throw new Error('Le nouveau mot de passe et sa confirmation ne correspondent pas.');
  }
  if (newPassword.trim().length < 4) {
    throw new Error('Le nouveau mot de passe doit comporter au moins 4 caractères.');
  }

  const payload = {
    new_password: newPassword,
    confirm_password: confirmPassword
  };
  if (currentPassword) {
    payload.current_password = currentPassword;
  }

  const res = await fetch(`${API_BASE}/auth/change-password`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload)
  });
  if (res.ok) {
    return await res.json();
  }
  const err = await res.json().catch(() => ({}));
  throw new Error(err.detail || 'Erreur lors du changement de mot de passe.');
}

export async function fetchMemberSettings(memberIdOrName = 'current') {
  const defaultSettings = {
    notify_new_task: true,
    notif_task_assigned: true,
    notify_task_creation: false,
    notif_task_completed: true,
    notify_pending_vote: true,
    notif_vote_required: true,
    notify_vote_arbitration: false,
    notify_final_decision: true,
    notify_new_stay: true,
    notif_stay_booked: true,
    notif_stay_reminder: true,
    notif_heating_start: true,
    notif_heating_stop: true,
    notify_mentions: true,
    notify_mention_all: true,
    notif_task_chat_activity: false,
    notif_vote_chat_activity: false,
    notif_thermal_changes: false,
    notify_thermal_changes: false,
    notif_new_invoices: true,
    notif_calls_for_funds: true,
    notif_invoice_approval_request: false
  };

  const cacheKey = `sci_settings_${memberIdOrName}`;

  try {
    const endpoint = memberIdOrName === 'current'
      ? `${API_BASE}/auth/settings`
      : `${API_BASE}/members/${encodeURIComponent(memberIdOrName)}/settings`;

    const res = await fetch(endpoint, {
      headers: getAuthHeaders()
    });
    if (res.ok) {
      const data = await res.json();
      const merged = { ...defaultSettings, ...data };
      localStorage.setItem(cacheKey, JSON.stringify(merged));
      return merged;
    }
  } catch (err) {
    console.warn('API settings indisponible, fallback local:', err);
  }

  // Fallback local
  const cached = localStorage.getItem(cacheKey);
  if (cached) {
    try {
      return { ...defaultSettings, ...JSON.parse(cached) };
    } catch (_) {}
  }

  return defaultSettings;
}

export async function updateMemberSettings(memberIdOrName = 'current', settings) {
  const cacheKey = `sci_settings_${memberIdOrName}`;
  localStorage.setItem(cacheKey, JSON.stringify(settings));

  try {
    const endpoint = memberIdOrName === 'current'
      ? `${API_BASE}/auth/settings`
      : `${API_BASE}/members/${encodeURIComponent(memberIdOrName)}/settings`;

    let res = await fetch(endpoint, {
      method: 'PUT',
      headers: getAuthJsonHeaders(),
      body: JSON.stringify(settings)
    });
    if (res.ok) {
      return await res.json();
    }
    // Fallback alternatif si /settings/notifications est ciblé
    const altRes = await fetch(`${API_BASE}/settings/notifications`, {
      method: 'PUT',
      headers: getAuthJsonHeaders(),
      body: JSON.stringify(settings)
    });
    if (altRes.ok) {
      return await altRes.json();
    }
  } catch (err) {
    console.warn('API settings PUT indisponible, persistance locale assurée:', err);
  }

  return settings;
}

// Thermal & Pool Settings Endpoints
export async function saveHeatingSettings({
  target_temperature,
  frost_temperature,
  is_heating_active,
  is_dhw_active,
  dhw_target_temperature,
  mode,
  author_name,
  details
} = {}) {
  const res = await fetch(`${API_BASE}/heating/settings`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({
      target_temperature,
      frost_temperature,
      is_heating_active,
      is_dhw_active,
      dhw_target_temperature,
      mode,
      author_name,
      details
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de l\'enregistrement des réglages thermiques'));
  }
  invalidateApiCache('heating');
  invalidateApiCache('heating_status');
  return res.json();
}

export async function savePoolSettings({ target_temperature, filtration_mode, mode, author_name, details } = {}) {
  const res = await fetch(`${API_BASE}/pool/settings`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ target_temperature, filtration_mode, mode, author_name, details }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de l\'enregistrement des réglages piscine'));
  }
  invalidateApiCache('pool');
  invalidateApiCache('pool_status');
  return res.json();
}

// Emails récents dispatchés
export async function fetchRecentDispatchedEmails() {
  const res = await fetch(`${API_BASE}/emails/recent`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des e-mails récents');
  return res.json();
}

// ==============================================================================
// GOUVERNANCE DES NOTIFICATIONS INTERNES (Annotation 13)
// ==============================================================================

export async function fetchNotifications(memberId, options = {}) {
  const url = memberId ? `${API_BASE}/notifications?member_id=${encodeURIComponent(memberId)}` : `${API_BASE}/notifications`;
  const res = await fetch(url, {
    headers: getAuthHeaders(),
    silentError: options?.silentError !== undefined ? options.silentError : true,
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des notifications');
  return res.json();
}

export async function markNotificationAsRead(notifId) {
  const res = await fetch(`${API_BASE}/notifications/${notifId}/read`, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error('Erreur lors du marquage de la notification');
  return res.json();
}

export async function markAllNotificationsAsRead(memberId) {
  const url = memberId ? `${API_BASE}/notifications/read-all?member_id=${encodeURIComponent(memberId)}` : `${API_BASE}/notifications/read-all`;
  const res = await fetch(url, {
    method: 'POST',
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error('Erreur lors du marquage des notifications');
  return res.json();
}

export async function deleteNotification(notifId) {
  const res = await fetch(`${API_BASE}/notifications/${notifId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
  });
  if (!res.ok && res.status !== 204) throw new Error('Erreur lors de la suppression de la notification');
  return true;
}

// ==============================================================================
// ONBOARDING & PATCH NOTES ÉVOLUTIFS
// ==============================================================================

export async function fetchCurrentOnboarding(version = null) {
  const url = version ? `${API_BASE}/onboarding/current?version=${encodeURIComponent(version)}` : `${API_BASE}/onboarding/current`;
  const res = await fetch(url, {
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération du guide d\'onboarding');
  return res.json();
}

export async function acknowledgeOnboarding(version = null) {
  const res = await fetch(`${API_BASE}/onboarding/acknowledge`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(version ? { version } : {}),
    silentError: true,
  });
  if (!res.ok) throw new Error('Erreur lors de l\'enregistrement de la validation du guide');
  return res.json();
}

export async function fetchOnboardingHistory() {
  const res = await fetch(`${API_BASE}/onboarding/history`, {
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération de l\'historique des versions');
  return res.json();
}

// ==============================================================================
// APPELS DE FONDS, DECOMPTE DE COTISATIONS & DÉPENSES MEMBRES
// ==============================================================================

export async function fetchCallForFundsPreview(year = null, month = null) {
  const params = new URLSearchParams();
  if (year) params.append('year', year);
  if (month) params.append('month', month);
  const qs = params.toString() ? `?${params.toString()}` : '';
  const res = await fetch(`${API_BASE}/finances/calls-for-funds/preview${qs}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du calcul de prévisualisation des cotisations.');
  return res.json();
}

export async function generateCallsForFunds(year, month, sendNotifications = false) {
  const res = await fetch(`${API_BASE}/finances/calls-for-funds/generate`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ year, month, send_notifications: sendNotifications })
  });
  if (!res.ok) throw new Error('Erreur lors de la génération des avis d\'appel de fonds.');
  return res.json();
}

export async function fetchCallsForFunds(filters = {}) {
  const params = new URLSearchParams();
  if (filters.year) params.append('year', filters.year);
  if (filters.month) params.append('month', filters.month);
  if (filters.member_id) params.append('member_id', filters.member_id);
  if (filters.status) params.append('status', filters.status);
  const qs = params.toString() ? `?${params.toString()}` : '';
  const res = await fetch(`${API_BASE}/finances/calls-for-funds${qs}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des avis d\'appel de fonds.');
  return res.json();
}

export async function fetchCallForFundsDetail(callId) {
  const res = await fetch(`${API_BASE}/finances/calls-for-funds/${callId}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Avis d\'appel de fonds introuvable.');
  return res.json();
}

export function getCallForFundsPdfDownloadUrl(filename) {
  return `${API_BASE}/finances/calls-for-funds/download/${encodeURIComponent(filename)}`;
}

export async function createMemberExpense(formData) {
  let res;
  try {
    res = await fetch(`${API_BASE}/finances/expenses`, {
      method: 'POST',
      headers: getAuthHeaders(),
      body: formData
    });
  } catch (netErr) {
    throw new Error(friendlyErrorMessage(netErr));
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(friendlyErrorMessage(err, res.status));
  }
  return res.json();
}

export async function fetchMemberExpenses(filters = {}) {
  const params = new URLSearchParams();
  if (filters.member_id) params.append('member_id', filters.member_id);
  if (filters.year) params.append('year', filters.year);
  if (filters.month) params.append('month', filters.month);
  if (filters.status) params.append('status', filters.status);
  const qs = params.toString() ? `?${params.toString()}` : '';
  const res = await fetch(`${API_BASE}/finances/expenses${qs}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement des dépenses membres.');
  return res.json();
}

// Google Drive Confiné & Reconnexion OAuth
export async function fetchDriveStatus(options = {}) {
  const res = await fetch(`${API_BASE}/drive/status`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) {
    let detail = '';
    try {
      const err = await res.json();
      detail = err.detail || err.message;
    } catch {
      try { detail = (await res.text()).slice(0, 150); } catch {}
    }
    throw new Error(detail || `Erreur lors de la récupération du statut Drive (HTTP ${res.status})`);
  }
  return res.json();
}

export async function validateMemberExpense(expenseId) {
  const res = await fetch(`${API_BASE}/finances/expenses/${expenseId}/validate`, {
    method: 'POST',
    headers: getAuthJsonHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la validation de l\'avance.');
  return res.json();
}

export async function rejectMemberExpense(expenseId, rejectionReason) {
  const res = await fetch(`${API_BASE}/finances/expenses/${expenseId}/reject`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ rejection_reason: rejectionReason || 'Non justifié' })
  });
  if (!res.ok) throw new Error('Erreur lors du refus de l\'avance.');
  return res.json();
}

export async function deleteMemberExpense(expenseId) {
  const res = await fetch(`${API_BASE}/finances/expenses/${expenseId}`, {
    method: 'DELETE',
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la suppression de l\'avance.');
  return res.json();
}

export async function fetchMyTreasury() {
  const res = await fetch(`${API_BASE}/finances/treasury/me`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement de votre trésorerie.');
  return res.json();
}

export async function fetchMemberTreasury(memberId) {
  const res = await fetch(`${API_BASE}/finances/treasury/members/${memberId}`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement de la trésorerie du membre.');
  return res.json();
}

export async function fetchAllTreasurySummary() {
  const res = await fetch(`${API_BASE}/finances/treasury/summary`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du chargement de la synthèse de trésorerie.');
  return res.json();
}

export async function runReconciliation() {
  const res = await fetch(`${API_BASE}/finances/reconciliation/run`, {
    method: 'POST',
    headers: getAuthJsonHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors du lettrage bancaire.');
  return res.json();
}

export async function fetchUnmatchedReconciliation() {
  const res = await fetch(`${API_BASE}/finances/reconciliation/unmatched`, {
    headers: getAuthHeaders()
  });
  if (!res.ok) throw new Error('Erreur lors de la récupération des virements en attente.');
  return res.json();
}

export async function assignReconciliation(transactionId, memberId, notes = null) {
  const res = await fetch(`${API_BASE}/finances/reconciliation/${transactionId}/assign`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify({ member_id: memberId, notes })
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Erreur lors de l\'attribution du virement.');
  }
  return res.json();
}

// ============================================================================
// TRICOUNT & POTS COMMUNS PAR SÉJOUR (+ LIENS D'INVITATION EXTÉRIEURS & IBAN)
// ============================================================================
export async function fetchTricount(groupId = null) {
  const qs = groupId ? `?group_id=${encodeURIComponent(groupId)}` : '';
  const res = await fetch(`${API_BASE}/tricount${qs}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du chargement du Tricount.'));
  }
  return res.json();
}

export async function createTricountGroup(payload) {
  const res = await fetch(`${API_BASE}/tricount/groups`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la création du pot commun.'));
  }
  return res.json();
}

export async function deleteTricountGroup(groupId) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la suppression du pot commun.'));
  }
  return res.json();
}

export async function addTricountExternalGuest(groupId, payload) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}/guests`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'ajout de la personne extérieure."));
  }
  return res.json();
}

export async function addTricountParticipant(groupId, payload) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}/participants`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'ajout du participant."));
  }
  return res.json();
}

export async function removeTricountParticipant(groupId, participantId) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}/participants/${participantId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Impossible de retirer ce participant.'));
  }
  return res.json();
}

export async function createTricountExpense(payload) {
  const res = await fetch(`${API_BASE}/tricount/expenses`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement de la dépense."));
  }
  return res.json();
}

export async function createTricountSettlement(payload) {
  const res = await fetch(`${API_BASE}/tricount/settlements`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement du remboursement."));
  }
  return res.json();
}

export async function confirmTricountSettlement(entryId) {
  const res = await fetch(`${API_BASE}/tricount/settlements/${entryId}/confirm`, {
    method: 'POST',
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la confirmation du remboursement.'));
  }
  return res.json();
}

export async function disputeTricountSettlement(entryId) {
  const res = await fetch(`${API_BASE}/tricount/settlements/${entryId}/dispute`, {
    method: 'POST',
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du signalement du remboursement non reçu.'));
  }
  return res.json();
}

export async function deleteTricountExpense(entryId) {
  const res = await fetch(`${API_BASE}/tricount/expenses/${entryId}`, {
    method: 'DELETE',
    headers: getAuthHeaders(),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la suppression de cette ligne.'));
  }
  return res.json();
}

export async function updateMyIban(iban, groupId = null, holderName = undefined) {
  const qs = groupId ? `?group_id=${encodeURIComponent(groupId)}` : '';
  const body = { iban };
  if (holderName !== undefined) body.holder_name = holderName;
  const res = await fetch(`${API_BASE}/tricount/iban${qs}`, {
    method: 'PUT',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(body),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement de l'IBAN."));
  }
  return res.json();
}

export async function updateTricountMemberProfile(groupId, payload) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}/profile`, {
    method: 'PUT',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload || {}),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la mise à jour de vos coordonnées.'));
  }
  return res.json();
}

export async function validateTricountMember(groupId, payload = {}) {
  const res = await fetch(`${API_BASE}/tricount/groups/${groupId}/validate`, {
    method: 'POST',
    headers: getAuthJsonHeaders(),
    body: JSON.stringify(payload || {}),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la validation de vos dépenses.'));
  }
  return res.json();
}

function _inviteParticipantQs(participantId) {
  return participantId != null ? `?participant_id=${encodeURIComponent(participantId)}` : '';
}

// Routes publiques pour les invités extérieurs (lien partagé unique avec sélection de prénom, ou ancien lien individuel)
export async function fetchTricountInvite(token, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}${qs}`, {
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Lien d'invitation introuvable ou expiré."));
  }
  return res.json();
}

export async function createTricountInviteExpense(token, payload, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}/expenses${qs}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement de la dépense."));
  }
  return res.json();
}

export async function createTricountInviteSettlement(token, payload, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}/settlements${qs}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement du remboursement."));
  }
  return res.json();
}

export async function confirmTricountInviteSettlement(token, entryId, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(
    `${API_BASE}/tricount/invite/${encodeURIComponent(token)}/settlements/${entryId}/confirm${qs}`,
    {
      method: 'POST',
      silentError: true,
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la confirmation du remboursement.'));
  }
  return res.json();
}

export async function disputeTricountInviteSettlement(token, entryId, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(
    `${API_BASE}/tricount/invite/${encodeURIComponent(token)}/settlements/${entryId}/dispute${qs}`,
    {
      method: 'POST',
      silentError: true,
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors du signalement du remboursement non reçu.'));
  }
  return res.json();
}

export async function deleteTricountInviteExpense(token, entryId, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(
    `${API_BASE}/tricount/invite/${encodeURIComponent(token)}/expenses/${entryId}${qs}`,
    {
      method: 'DELETE',
      silentError: true,
    }
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la suppression de cette ligne.'));
  }
  return res.json();
}

export async function updateTricountInviteIban(token, iban, participantId = null, holderName = undefined) {
  const qs = _inviteParticipantQs(participantId);
  const body = { iban };
  if (holderName !== undefined) body.holder_name = holderName;
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}/iban${qs}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, "Erreur lors de l'enregistrement de l'IBAN."));
  }
  return res.json();
}

export async function updateTricountInviteProfile(token, payload, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}/profile${qs}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la mise à jour de vos coordonnées.'));
  }
  return res.json();
}

export async function validateTricountInvite(token, payload = {}, participantId = null) {
  const qs = _inviteParticipantQs(participantId);
  const res = await fetch(`${API_BASE}/tricount/invite/${encodeURIComponent(token)}/validate${qs}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
    silentError: true,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(parseApiError(err, 'Erreur lors de la validation de vos dépenses.'));
  }
  return res.json();
}


