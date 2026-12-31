const COOKIE_NAME = 'sci_tricount_profile_v1';
const STORAGE_KEY = 'sci_tricount_profile_v1';
const ONE_YEAR_SECONDS = 365 * 24 * 60 * 60;

function normalizeKeyPart(val) {
  if (!val) return '';
  return String(val)
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

export function buildProfileKey({ memberId = null, guestName = null } = {}) {
  if (memberId != null && String(memberId).trim() !== '') {
    return `member:${Number(memberId)}`;
  }
  const cleanGuest = normalizeKeyPart(guestName);
  if (cleanGuest) {
    return `guest:${cleanGuest}`;
  }
  return null;
}

function readRawStore() {
  if (typeof window === 'undefined' || typeof document === 'undefined') return {};

  // 1. Lire en priorité le cookie navigateur (persiste sur toutes les routes /tricount et /tricount/invite/*)
  try {
    const cookies = document.cookie ? document.cookie.split(';') : [];
    for (const part of cookies) {
      const idx = part.indexOf('=');
      if (idx === -1) continue;
      const name = part.slice(0, idx).trim();
      if (name === COOKIE_NAME) {
        const raw = decodeURIComponent(part.slice(idx + 1).trim());
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object') {
          return parsed;
        }
      }
    }
  } catch (_) {}

  // 2. Repli sur localStorage si le cookie est absent
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') {
        return parsed;
      }
    }
  } catch (_) {}

  return {};
}

function writeRawStore(store) {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  const serialized = JSON.stringify(store || {});
  try {
    window.localStorage.setItem(STORAGE_KEY, serialized);
  } catch (_) {}

  try {
    const encoded = encodeURIComponent(serialized);
    // Respecter la limite classique d'un cookie (4 Ko) en conservant les profils les plus récents si besoin
    let payloadToCookie = encoded;
    if (payloadToCookie.length > 3500 && store && typeof store === 'object') {
      const entries = Object.entries(store)
        .sort((a, b) => Number(b[1]?.updatedAt || 0) - Number(a[1]?.updatedAt || 0))
        .slice(0, 6);
      payloadToCookie = encodeURIComponent(JSON.stringify(Object.fromEntries(entries)));
    }
    const secureFlag = window.location.protocol === 'https:' ? '; Secure' : '';
    document.cookie = `${COOKIE_NAME}=${payloadToCookie}; Max-Age=${ONE_YEAR_SECONDS}; Path=/; SameSite=Lax${secureFlag}`;
  } catch (_) {}
}

export function getSavedTricountProfile({ memberId = null, guestName = null } = {}) {
  const key = buildProfileKey({ memberId, guestName });
  if (!key) return { email: '', holderName: '', iban: '', fromCookie: false };
  const store = readRawStore();
  const entry = store[key];
  if (!entry || typeof entry !== 'object') {
    return { email: '', holderName: '', iban: '', fromCookie: false };
  }
  const email = typeof entry.email === 'string' ? entry.email.trim() : '';
  const holderName = typeof entry.holderName === 'string' ? entry.holderName.trim() : '';
  const iban = typeof entry.iban === 'string' ? entry.iban.trim() : '';
  return {
    email,
    holderName,
    iban,
    fromCookie: Boolean(email || holderName || iban),
  };
}

export function saveTricountProfile({
  memberId = null,
  guestName = null,
  email = undefined,
  holderName = undefined,
  iban = undefined,
} = {}) {
  const key = buildProfileKey({ memberId, guestName });
  if (!key) return;
  const store = readRawStore();
  const current = store[key] && typeof store[key] === 'object' ? { ...store[key] } : {};

  if (email !== undefined) {
    current.email = String(email || '').trim();
  }
  if (holderName !== undefined) {
    current.holderName = String(holderName || '').trim();
  }
  if (iban !== undefined) {
    current.iban = String(iban || '').trim();
  }
  current.updatedAt = Date.now();
  store[key] = current;
  writeRawStore(store);
}
