import React, { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { createReservation, updateReservation, deleteReservation, invalidateApiCache } from '../api';
import DiscardChangesModal from './common/DiscardChangesModal';

function formatYMD(d) {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

export function isWinterSeason(dateStr) {
  if (!dateStr) return false;
  try {
    const parts = String(dateStr).split('-');
    if (parts.length >= 2) {
      const month = parseInt(parts[1], 10);
      return [9, 10, 11, 12, 1, 2, 3, 4, 5].includes(month);
    }
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return false;
    const m = d.getMonth() + 1;
    return [9, 10, 11, 12, 1, 2, 3, 4, 5].includes(m);
  } catch (_) {
    return false;
  }
}

export function isSummerSeason(dateStr) {
  if (!dateStr) return false;
  try {
    const parts = String(dateStr).split('-');
    if (parts.length >= 2) {
      const month = parseInt(parts[1], 10);
      return [6, 7, 8].includes(month);
    }
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return false;
    const m = d.getMonth() + 1;
    return [6, 7, 8].includes(m);
  } catch (_) {
    return false;
  }
}

export function getDefaultWeekendRange() {
  const now = new Date();
  const day = now.getDay(); // 0: Dimanche, 1: Lundi, ..., 5: Vendredi, 6: Samedi
  let daysUntilFriday = (5 - day + 7) % 7;
  // Si nous sommes vendredi et qu'il est déjà 18h ou plus, basculer sur le vendredi de la semaine suivante
  if (daysUntilFriday === 0 && now.getHours() >= 18) {
    daysUntilFriday = 7;
  }
  const friday = new Date(now.getFullYear(), now.getMonth(), now.getDate() + daysUntilFriday);
  const sunday = new Date(friday.getFullYear(), friday.getMonth(), friday.getDate() + 2);
  return {
    startDate: formatYMD(friday),
    endDate: formatYMD(sunday),
    arrivalTime: '15:00',
    departureTime: '11:00',
  };
}

function getISOWeekAndYear(dateStr) {
  if (!dateStr) return { year: 2026, week_number: 30 };
  const d = new Date(dateStr);
  if (isNaN(d.getTime())) return { year: 2026, week_number: 30 };
  const target = new Date(d.valueOf());
  const dayNr = (d.getDay() + 6) % 7;
  target.setDate(target.getDate() - dayNr + 3);
  const firstThursday = target.valueOf();
  target.setMonth(0, 1);
  if (target.getDay() !== 4) {
    target.setMonth(0, 1 + ((4 - target.getDay() + 7) % 7));
  }
  const weekNumber = 1 + Math.round((firstThursday - target.valueOf()) / 604800000);
  return { year: target.getFullYear(), week_number: weekNumber };
}

const ASSOCIATES_LIST = [
  'Henri Jamet',
  'Frédéric Jamet',
  'Élisabeth Jamet',
  'Joséphine Jamet',
  'Hortense Jamet',
  'Marguerite Jamet',
  'Eugénie Jamet',
];

const FAMILY_MEMBERS = [
  { id: 'frederic', name: 'Frédéric Jamet', role: 'Usufruitier', initials: 'FJ', color: 'bg-emerald-800 text-white' },
  { id: 'elisabeth', name: 'Élisabeth Jamet', role: 'Usufruitière', initials: 'ÉJ', color: 'bg-teal-700 text-white' },
  { id: 'henri', name: 'Henri Jamet', role: 'Gérant', initials: 'HJ', color: 'bg-forest-deep text-white' },
  { id: 'josephine', name: 'Joséphine Jamet', role: 'Coordinatrice', initials: 'JJ', color: 'bg-amber-rich text-white' },
  { id: 'hortense', name: 'Hortense Jamet', role: 'Associée', initials: 'HJ', color: 'bg-lime-700 text-white' },
  { id: 'marguerite', name: 'Marguerite Jamet', role: 'Associée', initials: 'MJ', color: 'bg-teal-800 text-white' },
  { id: 'eugenie', name: 'Eugénie Jamet', role: 'Associée', initials: 'EJ', color: 'bg-amber-700 text-white' },
];

const ROOMS = [
  {
    id: 'rosing_haut_droite',
    name: 'Chambre Haut Droite',
    house: 'rosing',
    capacity: '2 personnes',
    assignment: 'Chambre de Marguerite',
  },
  {
    id: 'rosing_haut_gauche',
    name: 'Chambre Haut Gauche',
    house: 'rosing',
    capacity: '2 personnes',
    assignment: "Chambre d'Hortense",
  },
  {
    id: 'presb_bas',
    name: 'Chambre du bas',
    house: 'presbytere',
    capacity: '3 personnes',
    assignment: 'Chambre de Eugénie',
  },
  {
    id: 'presb_mezzanine',
    name: 'La Mezzanine',
    house: 'presbytere',
    capacity: '3 personnes',
    assignment: 'Chambre de Joséphine',
  },
  {
    id: 'presb_couloir_1',
    name: 'Première Chambre du Couloir',
    house: 'presbytere',
    capacity: '2 personnes',
    assignment: 'Ancienne chambre de Hortense',
  },
  {
    id: 'presb_couloir_2',
    name: 'Deuxième Chambre du Couloir',
    house: 'presbytere',
    capacity: '2 personnes',
    assignment: 'Chambre de Henri',
  },
  {
    id: 'presb_parentale',
    name: 'Suite',
    house: 'presbytere',
    capacity: '2 personnes',
    assignment: 'Chambre de Frédéric & Élisabeth',
  },
];

export function resolveSafeUserName(val) {
  let raw = '';
  if (!val) return '';
  if (typeof val === 'string') {
    raw = val.trim();
  } else if (typeof val === 'object') {
    if (typeof val.fullName === 'string' && val.fullName.trim()) raw = val.fullName.trim();
    else if (typeof val.name === 'string' && val.name.trim()) raw = val.name.trim();
    else if (typeof val.prenom === 'string' && val.prenom.trim()) raw = `${val.prenom.trim()} Jamet`;
    else if (typeof val.username === 'string' && val.username.trim()) raw = val.username.trim();
    else raw = String(val || '').trim();
  } else {
    raw = String(val || '').trim();
  }
  const clean = raw.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  if (clean.includes('elisabeth') || clean.includes('elizabeth') || clean === 'maman' || clean.includes('maman (')) {
    return 'Élisabeth Jamet';
  }
  if (clean.includes('eugenie')) {
    return 'Eugénie Jamet';
  }
  return raw;
}

export function normalizeTimeInput(val, fallback = '15:00') {
  if (!val) return fallback;
  const str = typeof val === 'string' ? val.trim().toLowerCase() : String(val);
  const cleaned = str.replace('h', ':');
  if (/^\d{1,2}:\d{2}$/.test(cleaned)) {
    const [h, m] = cleaned.split(':');
    return `${h.padStart(2, '0')}:${m}`;
  }
  return fallback;
}

function resolveCurrentUserFullName(currentUser) {
  if (typeof currentUser === 'string' && currentUser.trim()) {
    try {
      const parsed = JSON.parse(currentUser);
      if (parsed && typeof parsed === 'object') {
        return resolveCurrentUserFullName(parsed);
      }
    } catch (_) {
      // Format chaîne simple
    }
    const match = ASSOCIATES_LIST.find(
      (a) => a.toLowerCase().includes(currentUser.toLowerCase()) || currentUser.toLowerCase().includes(a.toLowerCase().split(' ')[0])
    );
    return match || currentUser;
  }
  if (currentUser && typeof currentUser === 'object') {
    if (currentUser.fullName) return currentUser.fullName;
    if (currentUser.prenom) {
      const match = ASSOCIATES_LIST.find((a) =>
        a.toLowerCase().includes(currentUser.prenom.toLowerCase())
      );
      return match || `${currentUser.prenom} Jamet`;
    }
    if (currentUser.name) return currentUser.name;
    if (currentUser.username) return currentUser.username;
  }
  try {
    const stored = localStorage.getItem('sci_user');
    if (stored) {
      try {
        const parsedStored = JSON.parse(stored);
        if (parsedStored && typeof parsedStored === 'object') {
          return resolveCurrentUserFullName(parsedStored);
        }
      } catch (_) {
        // Format chaîne simple
      }
      const match = ASSOCIATES_LIST.find((a) =>
        a.toLowerCase().includes(stored.toLowerCase()) || stored.toLowerCase().includes(a.toLowerCase().split(' ')[0])
      );
      return match || stored;
    }
  } catch (e) {
    // ignore
  }
  return 'Henri Jamet';
}

class BookingErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.error("Erreur capturée dans BookingModal:", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div 
          className="fixed inset-0 top-0 left-0 right-0 bottom-0 m-0 z-50 bg-slate-900/70 backdrop-blur-sm flex items-center justify-center p-4 animate-in fade-in duration-200"
          role="dialog"
          aria-modal="true"
        >
          <div className="bg-white dark:bg-slate-900 rounded-2xl p-6 sm:p-8 max-w-lg w-full shadow-2xl border border-rose-200 dark:border-rose-800 text-center space-y-4">
            <div className="w-14 h-14 rounded-full bg-rose-100 dark:bg-rose-950/60 text-rose-600 dark:text-rose-400 flex items-center justify-center mx-auto">
              <span className="material-symbols-outlined text-3xl">calendar_month</span>
            </div>
            <h3 className="font-bold text-lg text-slate-900 dark:text-slate-100">
              Réservation de séjour sécurisée
            </h3>
            <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
              Un incident de rendu a été intercepté pour protéger l'intégrité de la session.
            </p>
            {this.state.error?.message && (
              <p className="text-[11px] font-mono text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/40 p-2.5 rounded-lg border border-rose-200 dark:border-rose-900 break-words max-h-24 overflow-y-auto text-left">
                {this.state.error.message}
              </p>
            )}
            <div className="pt-2 flex items-center justify-center gap-3">
              <button
                type="button"
                onClick={() => {
                  this.setState({ hasError: false, error: null });
                  if (this.props.onClose) this.props.onClose();
                }}
                className="px-5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-white font-semibold text-xs sm:text-sm transition-colors cursor-pointer"
              >
                Fermer la fenêtre
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function BookingModalContent({
  isOpen,
  onClose,
  initialWeek,
  initialYear = 2026,
  properties,
  currentUser = 'Henri Jamet',
  onBooked,
  onReservationCreated,
  initialReservation = null,
}) {
  const loggedInUserName = resolveSafeUserName(resolveCurrentUserFullName(currentUser)) || 'Henri Jamet';
  const isEditMode = Boolean(initialReservation && initialReservation.id);
  const applicant = resolveSafeUserName(isEditMode ? initialReservation?.user_name : loggedInUserName) || loggedInUserName;

  const normalizeStr = (str) =>
    (str || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .trim()
      .toLowerCase();

  const isCoordinator =
    normalizeStr(loggedInUserName).includes('henri') ||
    normalizeStr(loggedInUserName).includes('josephine') ||
    (typeof currentUser === 'object' && (currentUser?.role === 'Gérant' || currentUser?.role === 'Coordinatrice' || currentUser?.role === 'Coordinateur' || currentUser?.is_admin || currentUser?.isAdmin));

  const isOwner = !isEditMode || (
    initialReservation?.user_name &&
    (normalizeStr(loggedInUserName) === normalizeStr(initialReservation.user_name) ||
     normalizeStr(loggedInUserName).includes(normalizeStr(initialReservation.user_name)) ||
     normalizeStr(initialReservation.user_name).includes(normalizeStr(loggedInUserName)))
  );
  const isReadOnly = isEditMode && !isOwner && !isCoordinator;
  const authorName = initialReservation?.user_name || 'un autre associé';

  const todayStr = formatYMD(new Date());
  const defaultWeekend = getDefaultWeekendRange();

  const [selectedHouse, setSelectedHouse] = useState('all'); // 'all' | 'rosing' | 'presbytere'
  const [selectedRooms, setSelectedRooms] = useState([]); // Annotation 1 : Zéro chambre sélectionnée par défaut

  // Annotation 3 : Dates calculées dynamiquement au prochain week-end (Ven 18h00 - Dim 18h00)
  const [startDate, setStartDate] = useState(defaultWeekend.startDate);
  const [endDate, setEndDate] = useState(defaultWeekend.endDate);
  const [arrivalTime, setArrivalTime] = useState(defaultWeekend.arrivalTime);
  const [departureTime, setDepartureTime] = useState(defaultWeekend.departureTime);

  // Annotation 2 & 4 : Intitulé vide par défaut en mode création, Description facultative
  const [stayTitle, setStayTitle] = useState('');
  const [description, setDescription] = useState('');

  // Annotation 3 : Sélecteur multiple pour membres et chips pour invités
  const [selectedMembers, setSelectedMembers] = useState([loggedInUserName]);
  const [externalGuests, setExternalGuests] = useState([]);
  const [guestInputValue, setGuestInputValue] = useState('');

  // Annotation 1 : Régime de cohabitation à 3 options ('total' | 'other_building' | 'exclusive')
  const [cohabitationType, setCohabitationType] = useState('total');
  const [notes, setNotes] = useState('');

  // Contrôles domotiques d'anticipation
  const [poolHeating, setPoolHeating] = useState(false);
  const [poolHeatingManual, setPoolHeatingManual] = useState(false);
  const [dhwHeating, setDhwHeating] = useState(false);
  const [dhwHeatingManual, setDhwHeatingManual] = useState(false);
  const [presbytereHeating, setPresbytereHeating] = useState(false);
  const [presbytereHeatingManual, setPresbytereHeatingManual] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  // Annotation 9 : Mémorisation des valeurs initiales et confirmation de fermeture si dirty
  const initialSnapshotRef = useRef(null);
  const [showDiscardConfirm, setShowDiscardConfirm] = useState(false);

  const isFormDirty = () => {
    if (isReadOnly) return false;
    if (!initialSnapshotRef.current) return false;
    const currentSnapshot = JSON.stringify({
      startDate,
      endDate,
      arrivalTime,
      departureTime,
      stayTitle: (stayTitle || '').trim(),
      description: (description || '').trim(),
      selectedRooms: [...(selectedRooms || [])].sort(),
      selectedMembers: [...(selectedMembers || [])].sort(),
      externalGuests: [...(externalGuests || [])].sort(),
      cohabitationType,
      notes: (notes || '').trim(),
      poolHeating: Boolean(poolHeating),
      dhwHeating: Boolean(dhwHeating),
      presbytereHeating: Boolean(presbytereHeating),
    });
    return currentSnapshot !== initialSnapshotRef.current;
  };

  const handleSafeClose = () => {
    if (isFormDirty()) {
      setShowDiscardConfirm(true);
    } else {
      onClose();
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        handleSafeClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    isOpen,
    startDate,
    endDate,
    arrivalTime,
    departureTime,
    stayTitle,
    description,
    selectedRooms,
    selectedMembers,
    externalGuests,
    cohabitationType,
    notes,
    poolHeating,
    dhwHeating,
    presbytereHeating,
    isReadOnly,
  ]);

  const rosingRooms = ROOMS.filter((r) => r.house === 'rosing');
  const presbytereRooms = ROOMS.filter((r) => r.house === 'presbytere');
  const safeSelectedRooms = Array.isArray(selectedRooms) ? selectedRooms : [];
  const hasSelectedRosing = safeSelectedRooms.some((rName) => {
    const found = ROOMS.find((r) => r.name === rName);
    return found ? found.house === 'rosing' : false;
  });
  const hasSelectedPresb = safeSelectedRooms.some((rName) => {
    const found = ROOMS.find((r) => r.name === rName);
    return found ? found.house === 'presbytere' : false;
  });
  const isOtherBuildingDisabled = hasSelectedRosing && hasSelectedPresb;

  useEffect(() => {
    if (isOtherBuildingDisabled && cohabitationType === 'other_building') {
      setCohabitationType('total');
    }
  }, [isOtherBuildingDisabled, cohabitationType]);

  useEffect(() => {
    if (initialReservation) {
      const initStart = initialReservation.start_date || defaultWeekend.startDate;
      const initEnd = initialReservation.end_date || defaultWeekend.endDate;
      const isSingleDay = initStart && initEnd && initStart === initEnd;
      const initArrival = normalizeTimeInput(initialReservation.arrival_time, isSingleDay ? '10:00' : '15:00');
      const initDeparture = normalizeTimeInput(initialReservation.departure_time, isSingleDay ? '18:00' : '11:00');

      setStartDate(initStart);
      setEndDate(initEnd);
      setArrivalTime(initArrival);
      setDepartureTime(initDeparture);

      let initTitle = initialReservation.title || '';
      let initDesc = '';
      let initNotes = '';

      // Décomposition intelligente des notes
      let rawNotes = typeof initialReservation.notes === 'string' ? initialReservation.notes : (initialReservation.notes ? String(initialReservation.notes) : '');
      let parsedMembers = [];
      let parsedGuests = [];

      const membresMatch = rawNotes.match(/\[Membres:\s*([^\]]+)\]/i);
      if (membresMatch) {
        parsedMembers = membresMatch[1].split(',').map((s) => resolveSafeUserName(s)).filter(Boolean);
        rawNotes = rawNotes.replace(membresMatch[0], '');
      }

      const invitesMatch = rawNotes.match(/\[Invités:\s*([^\]]+)\]/i);
      if (invitesMatch) {
        parsedGuests = invitesMatch[1].split(',').map((s) => String(s || '').trim()).filter(Boolean);
        rawNotes = rawNotes.replace(invitesMatch[0], '');
      }

      const lowerRawNotes = rawNotes.toLowerCase();

      // Souhaits domotiques lus segment par segment dans [Domotique: a • b] (même règle que parse_domotique_wishes
      // côté backend) : « Eau Chaude Sanitaire Coupée » ne décoche plus le chauffage.
      const domoSegmentsMatch = rawNotes.match(/\[Domotique:\s*([^\]]+)\]/i);
      const domoSegments = domoSegmentsMatch ? domoSegmentsMatch[1].split('•').map((seg) => seg.trim().toLowerCase()) : [];
      const isCutSegment = (seg) => seg.includes('coup') || seg.includes('hors-gel');

      // a) Chauffage Presbytère
      let initPresb = false;
      let heatingExplicit = false;
      let isHeatingCutOff = false;
      const heatingSegment = domoSegments.find((seg) => seg.includes('chauffage presbyt'));
      if (heatingSegment) {
        heatingExplicit = true;
        isHeatingCutOff = isCutSegment(heatingSegment);
        initPresb = !isHeatingCutOff;
        setPresbytereHeating(initPresb);
        setPresbytereHeatingManual(true);
      }

      // b) Eau Chaude Sanitaire (DHW)
      let initDhw = false;
      let dhwExplicit = false;
      let isDhwCutOff = false;
      const dhwSegment = domoSegments.find((seg) => seg.includes('eau chaude') || seg.startsWith('ecs'));
      if (dhwSegment) {
        dhwExplicit = true;
        isDhwCutOff = isCutSegment(dhwSegment);
        initDhw = !isDhwCutOff;
        setDhwHeating(initDhw);
        setDhwHeatingManual(true);
      }

      // Cocher presbytereHeating active obligatoirement l'ECS
      if (initPresb) {
        initDhw = true;
        setDhwHeating(true);
        setDhwHeatingManual(true);
      }

      // c) Option Bassin & Piscine
      let initPool = false;
      const isPoolCutOff = lowerRawNotes.includes('piscine coupée') || lowerRawNotes.includes('piscine coupee') || lowerRawNotes.includes('sans piscine');
      if (lowerRawNotes.includes('piscine') && !isPoolCutOff) {
        initPool = true;
        setPoolHeating(true);
        setPoolHeatingManual(true);
      } else if (isPoolCutOff) {
        initPool = false;
        setPoolHeating(false);
        setPoolHeatingManual(true);
      }

      const domotiqueMatch = rawNotes.match(/\[Domotique:\s*([^\]]+)\]/i);
      if (domotiqueMatch) {
        rawNotes = rawNotes.replace(domotiqueMatch[0], '');
      }

      const parts = rawNotes.split(' • ').map((s) => s.trim()).filter(Boolean);
      if (parts.length > 0) {
        if (!initialReservation.title && parts[0]) {
          initTitle = parts[0];
          setStayTitle(parts[0]);
          if (parts[1]) {
            initDesc = parts[1];
            setDescription(parts[1]);
          }
          if (parts.length > 2) {
            initNotes = parts.slice(2).join(' • ');
            setNotes(initNotes);
          }
        } else {
          initDesc = parts[0];
          setDescription(parts[0]);
          if (parts.length > 1) {
            initNotes = parts.slice(1).join(' • ');
            setNotes(initNotes);
          }
        }
      } else {
        setNotes('');
        setDescription('');
      }

      let initMembers = [loggedInUserName];
      if (Array.isArray(parsedMembers) && parsedMembers.length > 0) {
        initMembers = parsedMembers;
        setSelectedMembers(parsedMembers);
      } else if (initialReservation.user_name) {
        initMembers = [resolveSafeUserName(initialReservation.user_name)];
        setSelectedMembers(initMembers);
      } else {
        setSelectedMembers([loggedInUserName]);
      }

      setExternalGuests(Array.isArray(parsedGuests) ? parsedGuests : []);

      // Résolution et parsing défensif de selected_rooms (gère Array, chaîne JSON ou liste virgules)
      let roomsArray = [];
      const rawRooms = initialReservation.selected_rooms;
      if (Array.isArray(rawRooms)) {
        roomsArray = rawRooms;
      } else if (typeof rawRooms === 'string' && rawRooms.trim()) {
        try {
          const parsed = JSON.parse(rawRooms);
          if (Array.isArray(parsed)) roomsArray = parsed;
          else roomsArray = [rawRooms.trim()];
        } catch (_) {
          roomsArray = rawRooms.split(',').map((s) => s.trim()).filter(Boolean);
        }
      }

      let normalizedRooms = [];
      if (roomsArray.length > 0) {
        normalizedRooms = roomsArray.map((r) => (r === 'Suite Parentale' ? 'Suite' : String(r).trim()));
        setSelectedRooms(normalizedRooms);
        const hasPresb = normalizedRooms.some((rName) => {
          const found = ROOMS.find((r) => r.name === rName);
          return found ? found.house === 'presbytere' : false;
        });
        if (hasPresb) {
          if (!isDhwCutOff && !dhwExplicit && !initDhw) {
            initDhw = true;
            setDhwHeating(true);
          }
          if (!isHeatingCutOff && !heatingExplicit && !initPresb) {
            const isWinter = isWinterSeason(initStart);
            initPresb = isWinter;
            setPresbytereHeating(isWinter);
          }
        }
      } else {
        setSelectedRooms([]);
      }

      let initCohabitation = 'total';
      if (initialReservation.cohabitation_type) {
        initCohabitation = initialReservation.cohabitation_type;
        setCohabitationType(initialReservation.cohabitation_type);
      } else if (initialReservation.accepts_extra_family === false) {
        initCohabitation = 'exclusive';
        setCohabitationType('exclusive');
      } else {
        setCohabitationType('total');
      }

      // Enregistrement de l'instantané initial pour détection des modifications non enregistrées
      initialSnapshotRef.current = JSON.stringify({
        startDate: initStart,
        endDate: initEnd,
        arrivalTime: initArrival,
        departureTime: initDeparture,
        stayTitle: (initTitle || '').trim(),
        description: (initDesc || '').trim(),
        selectedRooms: [...normalizedRooms].sort(),
        selectedMembers: [...initMembers].sort(),
        externalGuests: [...(Array.isArray(parsedGuests) ? parsedGuests : [])].sort(),
        cohabitationType: initCohabitation,
        notes: (initNotes || '').trim(),
        poolHeating: Boolean(initPool),
        dhwHeating: Boolean(initDhw),
        presbytereHeating: Boolean(initPresb),
      });
    } else {
      const def = getDefaultWeekendRange();
      setStartDate(def.startDate);
      setEndDate(def.endDate);
      setArrivalTime(def.arrivalTime);
      setDepartureTime(def.departureTime);
      setStayTitle('');
      setDescription('');
      setSelectedMembers([loggedInUserName]);
      setExternalGuests([]);
      setGuestInputValue('');
      setCohabitationType('total');
      setNotes('');
      const isSummer = isSummerSeason(def.startDate);
      setSelectedRooms([]); // Annotation 1 : ZÉRO CHAMBRE SÉLECTIONNÉE PAR DÉFAUT
      setPoolHeating(isSummer);
      setPoolHeatingManual(false);
      setDhwHeating(false);
      setDhwHeatingManual(false);
      setPresbytereHeating(false);
      setPresbytereHeatingManual(false);

      // Enregistrement de l'instantané initial pour détection des modifications en mode création
      initialSnapshotRef.current = JSON.stringify({
        startDate: def.startDate,
        endDate: def.endDate,
        arrivalTime: def.arrivalTime,
        departureTime: def.departureTime,
        stayTitle: '',
        description: '',
        selectedRooms: [],
        selectedMembers: [loggedInUserName].sort(),
        externalGuests: [],
        cohabitationType: 'total',
        notes: '',
        poolHeating: isSummer,
        dhwHeating: false,
        presbytereHeating: false,
      });
    }
  }, [initialReservation, isOpen, loggedInUserName]);

  const { week_number, year } = getISOWeekAndYear(startDate);

  const toggleRoom = (roomName) => {
    const current = Array.isArray(selectedRooms) ? selectedRooms : [];
    let nextRooms;
    if (current.includes(roomName)) {
      nextRooms = current.filter((r) => r !== roomName);
    } else {
      nextRooms = [...current, roomName];
    }
    setSelectedRooms(nextRooms);

    // Asservissements Domotiques Intelligents (Presbytère) :
    const hasPresb = nextRooms.some((rName) => {
      const found = ROOMS.find((r) => r.name === rName);
      return found ? found.house === 'presbytere' : false;
    });

    // Eau Chaude Sanitaire : pré-cochée dès qu'une chambre Presbytère est sélectionnée
    if (!dhwHeatingManual) {
      setDhwHeating(hasPresb);
    } else if (!hasPresb) {
      setDhwHeating(false);
      setDhwHeatingManual(false);
    }

    // Chauffage Presbytère : pré-coché si chambre Presbytère ET saison hivernale (Nov-Mars)
    if (!presbytereHeatingManual) {
      setPresbytereHeating(hasPresb && isWinterSeason(startDate));
    } else if (!hasPresb) {
      setPresbytereHeating(false);
      setPresbytereHeatingManual(false);
    }
  };

  const handleAddGuest = (e) => {
    if (e) e.preventDefault();
    const current = Array.isArray(externalGuests) ? externalGuests : [];
    const trimmed = guestInputValue.trim();
    if (trimmed && !current.includes(trimmed)) {
      setExternalGuests([...current, trimmed]);
      setGuestInputValue('');
    }
  };

  const handleRemoveGuest = (guestName) => {
    const current = Array.isArray(externalGuests) ? externalGuests : [];
    setExternalGuests(current.filter((g) => g !== guestName));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (isReadOnly) return;
    if (!startDate || !endDate) {
      setError("Veuillez sélectionner les dates d'arrivée et de départ.");
      return;
    }
    // Annotation 8 : Garde-fous de date (interdiction de réserver dans le passé en création et départ >= arrivée)
    if (!isEditMode && startDate < todayStr) {
      setError("Il n'est pas possible de réserver un séjour à une date passée.");
      return;
    }
    if (new Date(endDate) < new Date(startDate)) {
      setError("La date de départ doit être postérieure ou égale à la date d'arrivée.");
      return;
    }
    if (startDate === endDate && arrivalTime && departureTime && departureTime <= arrivalTime) {
      setError("Pour une réservation sur une seule journée, l'heure de départ doit être postérieure à l'heure d'arrivée.");
      return;
    }
    try {
      setSubmitting(true);
      setError(null);

      const safeRooms = Array.isArray(selectedRooms) ? selectedRooms : [];
      const hasPresb = safeRooms.some((rName) => {
        const found = ROOMS.find((r) => r.name === rName);
        return found ? found.house === 'presbytere' : false;
      });
      const hasRosing = safeRooms.some((rName) => {
        const found = ROOMS.find((r) => r.name === rName);
        return found ? found.house === 'rosing' : false;
      });

      const resolvedPropertyId =
        hasPresb && !hasRosing
          ? 2
          : !hasPresb && !hasRosing && (selectedHouse === 'presbytere' || presbytereHeating || dhwHeating)
          ? 2
          : 1;
      const resolvedPropertyName =
        hasPresb && hasRosing
          ? 'Rosings & Presbytère'
          : !hasPresb && !hasRosing && selectedHouse === 'all' && !presbytereHeating && !dhwHeating
          ? "Domaine d'Hellenvilliers"
          : resolvedPropertyId === 2
          ? 'Le Presbytère'
          : 'Rosings';

      // Notes enrichies avec les consignes domotiques et participants
      const domotiqueTags = [];
      if (dhwHeating || presbytereHeating) {
        domotiqueTags.push('Eau Chaude Sanitaire 52°C');
      } else {
        domotiqueTags.push('Eau Chaude Sanitaire Coupée');
      }
      if (presbytereHeating) {
        domotiqueTags.push('Chauffage Presbytère 20°C');
      } else if (hasPresb) {
        domotiqueTags.push('Chauffage Presbytère Coupé');
      }
      if (poolHeating) {
        domotiqueTags.push('Préchauffage Piscine 27°C');
      }

      const notesParts = [];
      if (stayTitle && stayTitle.trim()) notesParts.push(stayTitle.trim());
      if (description && description.trim()) notesParts.push(description.trim());
      if (notes && notes.trim()) notesParts.push(notes.trim());
      const safeMembers = Array.isArray(selectedMembers) ? selectedMembers : [];
      const safeGuests = Array.isArray(externalGuests) ? externalGuests : [];
      if (safeMembers.length > 0) {
        notesParts.push(`[Membres: ${safeMembers.join(', ')}]`);
      }
      if (safeGuests.length > 0) {
        notesParts.push(`[Invités: ${safeGuests.join(', ')}]`);
      }
      if (domotiqueTags.length > 0) {
        notesParts.push(`[Domotique: ${domotiqueTags.join(' • ')}]`);
      }

      const totalOccupants = safeMembers.length + safeGuests.length;

      const payload = {
        property_id: resolvedPropertyId,
        property_name: resolvedPropertyName,
        user_name: applicant,
        year: year,
        week_number: week_number,
        start_date: startDate,
        end_date: endDate,
        arrival_time: arrivalTime || '15:00',
        departure_time: departureTime || '11:00',
        guest_count: totalOccupants > 0 ? totalOccupants : 1,
        chambers_used: safeRooms.length,
        selected_rooms: safeRooms,
        rooms_count: safeRooms.length,
        cohabitation_type: cohabitationType,
        accepts_extra_family: cohabitationType !== 'exclusive',
        notes: notesParts.join(' • '),
      };

      let savedReservation = null;
      if (isEditMode) {
        savedReservation = await updateReservation(initialReservation.id, payload);
      } else {
        savedReservation = await createReservation(payload);
      }
      invalidateApiCache('reservations');
      invalidateApiCache('/api/reservations');

      if (!isEditMode && savedReservation && typeof onReservationCreated === 'function') {
        onReservationCreated(savedReservation);
      }
      if (onBooked) {
        await onBooked(savedReservation);
      }
      onClose();
    } catch (err) {
      console.error('Erreur réservation:', err);
      setError(err.message || 'Erreur lors de la réservation du séjour.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeleteBooking = async () => {
    const reservationId = initialReservation?.id;
    if (!reservationId) return;

    const confirmed = window.confirm("Êtes-vous certain de vouloir annuler ce séjour ?");
    if (!confirmed) return;

    try {
      setSubmitting(true);
      setError(null);
      await deleteReservation(reservationId);
      invalidateApiCache('reservations');
      invalidateApiCache('/api/reservations');
      if (onBooked) await onBooked({ deleted: true, id: reservationId });
      onClose();
    } catch (err) {
      console.error('Erreur annulation séjour:', err);
      setError(err.message || "Erreur lors de l'annulation du séjour.");
    } finally {
      setSubmitting(false);
    }
  };

  const safeSelectedMembers = Array.isArray(selectedMembers) ? selectedMembers : [];
  const safeExternalGuests = Array.isArray(externalGuests) ? externalGuests : [];
  const totalOccupants = safeSelectedMembers.length + safeExternalGuests.length;

  return (
    <div
      aria-modal="true"
      role="dialog"
      className="fixed inset-0 top-0 left-0 right-0 bottom-0 m-0 z-[90] bg-[#161B18]/45 backdrop-blur-[2px] flex items-end sm:items-stretch sm:justify-end p-0 overflow-hidden"
      onClick={handleSafeClose}
    >
      <div
        className="w-full max-w-full sm:max-w-[780px] h-[94dvh] sm:h-full min-w-0 bg-[#FAF8F2] text-[#1C2320] rounded-t-2xl sm:rounded-none sm:rounded-l-[14px] shadow-[-12px_0_40px_rgba(22,27,24,0.18)] border-l border-[#D6CEBE] relative overflow-hidden flex flex-col animate-in fade-in duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        
        {/* En-tête éditorial Carnet de Domaine */}
        <header className="px-5 sm:px-7 py-4 sm:py-5 border-b border-[#D6CEBE] bg-[#F2EFE7]/90 flex items-start justify-between gap-4 shrink-0">
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-2 flex-wrap text-[11px] font-mono uppercase tracking-[0.14em] text-[#56615B]">
              <span className="inline-flex items-center gap-1 text-[#1B4D3E] font-semibold">
                <span className="material-symbols-outlined text-[14px]">calendar_month</span>
                Carnet de séjour
              </span>
              <span>·</span>
              <span>Semaine {week_number} · {year}</span>
              <span>·</span>
              <span>Déclarant : <strong className="text-[#1C2320] font-semibold normal-case tracking-normal font-sans">{applicant}</strong></span>
            </div>
            <h1 className="font-serif text-xl sm:text-2xl font-semibold text-[#153C30] tracking-tight leading-snug">
              {isReadOnly
                ? 'Détails du séjour programmé'
                : isEditMode
                ? 'Modifier le séjour au Domaine'
                : 'Programmer un séjour au Domaine'}
            </h1>
          </div>
          <button
            aria-label="Fermer le panneau"
            onClick={handleSafeClose}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium text-[#56615B] hover:text-[#153C30] hover:bg-[#E5EFE9] border border-transparent hover:border-[#C5D8CD] transition-colors cursor-pointer shrink-0"
            type="button"
          >
            <span className="hidden sm:inline">Fermer</span>
            <span className="material-symbols-outlined text-[18px]">close</span>
          </button>
        </header>

        {/* Corps défilant */}
        <form onSubmit={handleSubmit} className="flex flex-col flex-1 min-h-0 overflow-hidden">
          <div className="flex-1 overflow-y-auto px-5 sm:px-7 py-5 space-y-7 text-[#1C2320]">
          
          {error && (
            <div className="p-3.5 rounded-lg bg-[#FDF0EC] text-[#8A2F22] text-xs sm:text-sm flex items-center gap-2.5 border border-[#E6B8AA]">
              <span className="material-symbols-outlined text-[20px] shrink-0">error</span>
              <span>{error}</span>
            </div>
          )}

          {/* Callout doré explicatif en tête pour consultation en lecture seule (Annotation 5) */}
          {isReadOnly && (
            <div className="p-3.5 rounded-lg bg-[#FBF4E4] border border-[#E6D09E] text-[#6E490D] text-xs sm:text-sm flex items-start gap-2.5">
              <span className="material-symbols-outlined text-[20px] text-[#9A6B19] shrink-0 mt-0.5">
                visibility
              </span>
              <div className="flex flex-col gap-0.5">
                <span className="font-semibold">Consultation en lecture seule</span>
                <span>
                  Ce séjour a été programmé par <strong>{authorName}</strong>. Les modifications et annulations restent réservées à son déclarant.
                </span>
              </div>
            </div>
          )}

          {/* SECTION 1: Intitulé du séjour & Description facultative */}
          <section className="space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5DEC9] pb-1.5">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Identité du séjour
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-semibold text-[#2E3832]" htmlFor="stay-title">
                  Intitulé <span className="font-normal text-[#6C7771]">(facultatif)</span>
                </label>
                <input
                  id="stay-title"
                  type="text"
                  disabled={isReadOnly}
                  value={stayTitle || ''}
                  onChange={(e) => setStayTitle(e.target.value)}
                  placeholder={`Ex : Pâques, Retrouvailles… (défaut : ${applicant})`}
                  className="w-full h-10 px-3.5 bg-[#FFFDF9] text-[#1C2320] text-sm rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors placeholder:text-[#8E968F] disabled:opacity-75 disabled:cursor-not-allowed"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label className="text-xs font-semibold text-[#2E3832]" htmlFor="stay-description">
                  Objet ou programme <span className="font-normal text-[#6C7771]">(facultatif)</span>
                </label>
                <input
                  id="stay-description"
                  type="text"
                  disabled={isReadOnly}
                  value={description || ''}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Ex : Télétravail, taille des haies, week-end familial…"
                  className="w-full h-10 px-3.5 bg-[#FFFDF9] text-[#1C2320] text-sm rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors placeholder:text-[#8E968F] disabled:opacity-75 disabled:cursor-not-allowed"
                />
              </div>
            </div>
          </section>

          {/* SECTION 2: Dates & Heures */}
          <section className="space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5DEC9] pb-1.5 gap-2">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Dates &amp; Horaires <span className="text-[#A8382B]">*</span>
              </span>
              <span className="text-[11px] font-mono font-semibold text-[#1B4D3E] bg-[#E5EFE9] border border-[#C5D8CD] px-2 py-0.5 rounded-full">
                Semaine {week_number} · {year}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {/* Arrivée */}
              <div className="p-3.5 rounded-lg bg-[#F2EFE7]/75 flex flex-col gap-2 border border-[#D6CEBE]">
                <div className="flex items-center justify-between">
                  <span className="text-xs text-[#153C30] flex items-center gap-1.5 font-semibold">
                    <span className="material-symbols-outlined text-[#1B4D3E] text-[17px]">flight_land</span>
                    Arrivée au domaine
                  </span>
                </div>
                <div className="grid grid-cols-5 gap-2">
                  <div className="col-span-3">
                    <label className="sr-only" htmlFor="date-arrivee">Date d'arrivée</label>
                    <input
                      id="date-arrivee"
                      type="date"
                      disabled={isReadOnly}
                      min={isEditMode && initialReservation?.start_date && initialReservation.start_date < todayStr ? initialReservation.start_date : todayStr}
                      value={startDate || ''}
                      onChange={(e) => {
                        const newStart = e.target.value;
                        const nextEnd = endDate && newStart > endDate ? newStart : endDate;
                        setStartDate(newStart);
                        if (endDate && newStart > endDate) {
                          setEndDate(newStart);
                        }
                        if (newStart && nextEnd && newStart === nextEnd && arrivalTime && departureTime && departureTime <= arrivalTime) {
                          setArrivalTime('10:00');
                          setDepartureTime('18:00');
                        }
                        if (!poolHeatingManual) {
                          setPoolHeating(isSummerSeason(newStart));
                        }
                        if (!presbytereHeatingManual) {
                          const safeRooms = Array.isArray(selectedRooms) ? selectedRooms : [];
                          const hasPresb = safeRooms.some((rName) => {
                            const found = ROOMS.find((r) => r.name === rName);
                            return found ? found.house === 'presbytere' : false;
                          });
                          setPresbytereHeating(hasPresb && isWinterSeason(newStart));
                        }
                      }}
                      className="w-full h-10 px-3 bg-[#FFFDF9] text-[#1C2320] text-sm font-tabular rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors disabled:opacity-75 disabled:cursor-not-allowed"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="sr-only" htmlFor="heure-arrivee">Heure d'arrivée</label>
                    <input
                      id="heure-arrivee"
                      type="time"
                      disabled={isReadOnly}
                      value={arrivalTime || '15:00'}
                      onChange={(e) => setArrivalTime(e.target.value)}
                      className="w-full h-10 px-2.5 bg-[#FFFDF9] text-[#1C2320] text-sm font-tabular rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors disabled:opacity-75 disabled:cursor-not-allowed"
                    />
                  </div>
                </div>
              </div>

              {/* Départ */}
              <div className="p-3.5 rounded-lg bg-[#F2EFE7]/75 flex flex-col gap-2 border border-[#D6CEBE]">
                <div className="flex items-center justify-between">
                  <span className="text-xs text-[#153C30] flex items-center gap-1.5 font-semibold">
                    <span className="material-symbols-outlined text-[#1B4D3E] text-[17px]">flight_takeoff</span>
                    Départ du domaine
                  </span>
                </div>
                <div className="grid grid-cols-5 gap-2">
                  <div className="col-span-3">
                    <label className="sr-only" htmlFor="date-depart">Date de départ</label>
                    <input
                      id="date-depart"
                      type="date"
                      disabled={isReadOnly}
                      min={startDate || todayStr}
                      value={endDate || ''}
                      onChange={(e) => {
                        const newEnd = e.target.value;
                        setEndDate(newEnd);
                        if (startDate && newEnd && startDate === newEnd && arrivalTime && departureTime && departureTime <= arrivalTime) {
                          setArrivalTime('10:00');
                          setDepartureTime('18:00');
                        }
                      }}
                      className="w-full h-10 px-3 bg-[#FFFDF9] text-[#1C2320] text-sm font-tabular rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors disabled:opacity-75 disabled:cursor-not-allowed"
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="sr-only" htmlFor="heure-depart">Heure de départ</label>
                    <input
                      id="heure-depart"
                      type="time"
                      disabled={isReadOnly}
                      value={departureTime || '11:00'}
                      onChange={(e) => setDepartureTime(e.target.value)}
                      className="w-full h-10 px-2.5 bg-[#FFFDF9] text-[#1C2320] text-sm font-tabular rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors disabled:opacity-75 disabled:cursor-not-allowed"
                    />
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* SECTION 3: Sélection des Demeures & Chambres requises */}
          <section className="space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2 border-b border-[#E5DEC9] pb-1.5">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Demeures &amp; Chambres
              </span>
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-0.5 bg-[#F2EFE7] p-0.5 rounded-lg border border-[#D6CEBE]">
                  <button
                    type="button"
                    onClick={() => setSelectedHouse('all')}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors cursor-pointer ${
                      selectedHouse === 'all'
                        ? 'bg-[#1B4D3E] text-[#FAF8F2]'
                        : 'text-[#56615B] hover:text-[#1C2320]'
                    }`}
                  >
                    Toutes
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedHouse('rosing')}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors cursor-pointer ${
                      selectedHouse === 'rosing'
                        ? 'bg-[#1B4D3E] text-[#FAF8F2]'
                        : 'text-[#56615B] hover:text-[#1C2320]'
                    }`}
                  >
                    Rosings
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedHouse('presbytere')}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-colors cursor-pointer ${
                      selectedHouse === 'presbytere'
                        ? 'bg-[#1B4D3E] text-[#FAF8F2]'
                        : 'text-[#56615B] hover:text-[#1C2320]'
                    }`}
                  >
                    Presbytère
                  </button>
                </div>
                <span className="px-2 py-0.5 rounded-full bg-[#E5EFE9] text-[#1B4D3E] font-mono text-[11px] font-semibold border border-[#C5D8CD]">
                  {safeSelectedRooms.length}/{ROOMS.length}
                </span>
              </div>
            </div>

            {startDate && endDate && startDate === endDate && (
              <p className="text-xs text-[#1B4D3E] bg-[#E5EFE9]/70 border border-[#C5D8CD] rounded-lg px-3.5 py-2 leading-relaxed">
                <strong>Passage à la journée (sans nuitée) :</strong> aucune chambre n’est sélectionnée par défaut ; cochez une chambre uniquement si vous en avez besoin.
              </p>
            )}

            <div className={`grid grid-cols-1 ${selectedHouse === 'all' ? 'lg:grid-cols-2' : ''} gap-3.5 items-start`}>
              {/* Rosings */}
              {(selectedHouse === 'all' || selectedHouse === 'rosing') && (
                <div className="p-3.5 bg-[#F2EFE7]/65 rounded-lg border border-[#D6CEBE] flex flex-col gap-2">
                  <div className="flex items-center justify-between pb-2 border-b border-[#E5DEC9]">
                    <div className="flex items-center gap-1.5">
                      <span className="material-symbols-outlined text-[#1B4D3E] text-[18px]">villa</span>
                      <span className="font-serif text-base text-[#153C30] font-semibold">Rosings</span>
                    </div>
                    <span className="text-[11px] font-mono text-[#56615B]">
                      {rosingRooms.length} chambres
                    </span>
                  </div>
                  {rosingRooms.map((room) => {
                    const isChecked = safeSelectedRooms.includes(room.name);
                    return (
                      <label
                        key={room.id}
                        className={`flex items-start gap-2.5 p-2.5 rounded-lg border transition-all select-none ${
                          isReadOnly ? 'cursor-default opacity-85' : 'cursor-pointer'
                        } ${
                          isChecked
                            ? 'bg-[#E5EFE9] border-[#1B4D3E]/55 text-[#153C30]'
                            : 'bg-[#FFFDF9] border-[#E3DCCB] text-[#1C2320] hover:border-[#C5D8CD]'
                        }`}
                      >
                        <input
                          type="checkbox"
                          disabled={isReadOnly}
                          checked={isChecked}
                          onChange={() => !isReadOnly && toggleRoom(room.name)}
                          className="room-checkbox mt-0.5 w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                        />
                        <div className="flex flex-col min-w-0">
                          <span className="text-xs sm:text-sm font-semibold text-[#1C2320] leading-tight">{room.name}</span>
                          <span className="text-[11px] text-[#56615B] leading-tight mt-0.5">{room.capacity} · {room.assignment}</span>
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}

              {/* Le Presbytère */}
              {(selectedHouse === 'all' || selectedHouse === 'presbytere') && (
                <div className="p-3.5 bg-[#F2EFE7]/65 rounded-lg border border-[#D6CEBE] flex flex-col gap-2">
                  <div className="flex items-center justify-between pb-2 border-b border-[#E5DEC9]">
                    <div className="flex items-center gap-1.5">
                      <span className="material-symbols-outlined text-[#1B4D3E] text-[18px]">cottage</span>
                      <span className="font-serif text-base text-[#153C30] font-semibold">Le Presbytère</span>
                    </div>
                    <span className="text-[11px] font-mono text-[#56615B]">
                      {presbytereRooms.length} chambres
                    </span>
                  </div>
                  {presbytereRooms.map((room) => {
                    const isChecked = safeSelectedRooms.includes(room.name);
                    return (
                      <label
                        key={room.id}
                        className={`flex items-start gap-2.5 p-2.5 rounded-lg border transition-all select-none ${
                          isReadOnly ? 'cursor-default opacity-85' : 'cursor-pointer'
                        } ${
                          isChecked
                            ? 'bg-[#E5EFE9] border-[#1B4D3E]/55 text-[#153C30]'
                            : 'bg-[#FFFDF9] border-[#E3DCCB] text-[#1C2320] hover:border-[#C5D8CD]'
                        }`}
                      >
                        <input
                          type="checkbox"
                          disabled={isReadOnly}
                          checked={isChecked}
                          onChange={() => !isReadOnly && toggleRoom(room.name)}
                          className="room-checkbox mt-0.5 w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                        />
                        <div className="flex flex-col min-w-0">
                          <span className="text-xs sm:text-sm font-semibold text-[#1C2320] leading-tight">{room.name}</span>
                          <span className="text-[11px] text-[#56615B] leading-tight mt-0.5">{room.capacity} · {room.assignment}</span>
                        </div>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>
          </section>

          {/* SECTION 4: Énergie & Confort Thermique (Anticipation de Séjour) */}
          <section className="space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5DEC9] pb-1.5">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Anticipation thermique &amp; énergie
              </span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {/* Carte 1 : Eau Chaude Sanitaire */}
              <label
                htmlFor="dhw-heater-checkbox"
                className={`p-3.5 rounded-lg border flex flex-col gap-2 transition-all select-none ${
                  isReadOnly || presbytereHeating ? 'cursor-default' : 'cursor-pointer'
                } ${
                  dhwHeating || presbytereHeating
                    ? 'bg-[#E5EFE9]/85 border-[#1B4D3E]/50 text-[#153C30]'
                    : 'bg-[#FFFDF9] border-[#D6CEBE] text-[#1C2320] hover:border-[#C5D8CD]'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[18px] text-[#1B4D3E]">water_heater</span>
                    Eau chaude (52 °C)
                  </span>
                  <input
                    id="dhw-heater-checkbox"
                    type="checkbox"
                    disabled={isReadOnly || presbytereHeating}
                    checked={dhwHeating || presbytereHeating}
                    onChange={(e) => {
                      if (!isReadOnly && !presbytereHeating) {
                        setDhwHeating(e.target.checked);
                        setDhwHeatingManual(true);
                      }
                    }}
                    className="mt-0.5 w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                  />
                </div>
                <p className="text-[11px] text-[#56615B] leading-snug">
                  Ballon 250 L pour douches et sanitaires.{presbytereHeating ? ' Inclus avec le chauffage.' : ''}
                </p>
              </label>

              {/* Carte 2 : Chauffage Presbytère */}
              <label
                htmlFor="presbytere-heating-checkbox"
                className={`p-3.5 rounded-lg border flex flex-col gap-2 transition-all select-none ${
                  isReadOnly ? 'cursor-default opacity-85' : 'cursor-pointer'
                } ${
                  presbytereHeating
                    ? 'bg-[#E5EFE9]/85 border-[#1B4D3E]/50 text-[#153C30]'
                    : 'bg-[#FFFDF9] border-[#D6CEBE] text-[#1C2320] hover:border-[#C5D8CD]'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[18px] text-[#1B4D3E]">thermostat</span>
                    Chauffage Presbytère
                  </span>
                  <input
                    id="presbytere-heating-checkbox"
                    type="checkbox"
                    disabled={isReadOnly}
                    checked={presbytereHeating}
                    onChange={(e) => {
                      if (!isReadOnly) {
                        const checked = e.target.checked;
                        setPresbytereHeating(checked);
                        setPresbytereHeatingManual(true);
                        if (checked) {
                          setDhwHeating(true);
                          setDhwHeatingManual(true);
                        }
                      }
                    }}
                    className="mt-0.5 w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                  />
                </div>
                <p className="text-[11px] text-[#56615B] leading-snug">
                  Mise en confort auto à 20 °C pour l’arrivée, hors-gel 6 °C ensuite.
                </p>
              </label>

              {/* Carte 3 : Préchauffage Piscine */}
              <label
                htmlFor="pool-heater-checkbox"
                className={`p-3.5 rounded-lg border flex flex-col gap-2 transition-all select-none ${
                  isReadOnly ? 'cursor-default opacity-85' : 'cursor-pointer'
                } ${
                  poolHeating
                    ? 'bg-[#E5EFE9]/85 border-[#1B4D3E]/50 text-[#153C30]'
                    : 'bg-[#FFFDF9] border-[#D6CEBE] text-[#1C2320] hover:border-[#C5D8CD]'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[18px] text-[#1B4D3E]">pool</span>
                    Piscine Rosings (27 °C)
                  </span>
                  <input
                    id="pool-heater-checkbox"
                    type="checkbox"
                    disabled={isReadOnly}
                    checked={poolHeating}
                    onChange={(e) => {
                      if (!isReadOnly) {
                        setPoolHeating(e.target.checked);
                        setPoolHeatingManual(true);
                      }
                    }}
                    className="mt-0.5 w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                  />
                </div>
                <p className="text-[11px] text-[#56615B] leading-snug">
                  Préchauffage confort 27 °C programmé avant votre arrivée.
                </p>
              </label>
            </div>

            {presbytereHeating && (
              <p className="text-xs text-[#1B4D3E] bg-[#E5EFE9]/70 border border-[#C5D8CD] rounded-lg px-3.5 py-2.5 leading-relaxed">
                <strong>Anticipation automatique :</strong> inutile d’avancer l’heure d’arrivée — la chaudière démarre en amont selon la météo pour atteindre 20 °C à votre arrivée.
              </p>
            )}
          </section>

          {/* SECTION 5: Composition du groupe & Invités extérieurs */}
          <section className="space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5DEC9] pb-1.5 gap-2">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Participants &amp; Invités
              </span>
              <span className="text-[11px] font-mono font-semibold text-[#1B4D3E] bg-[#E5EFE9] border border-[#C5D8CD] px-2 py-0.5 rounded-full">
                {totalOccupants} occupant{totalOccupants > 1 ? 's' : ''}
              </span>
            </div>

            <div className="p-4 rounded-lg bg-[#F2EFE7]/65 border border-[#D6CEBE]">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-5 items-start">
                {/* Colonne 1 : Membres de la famille présents */}
                <div className="flex flex-col gap-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-[#2E3832]">Associés présents</span>
                    <span className="text-[11px] font-mono text-[#56615B]">{safeSelectedMembers.length}</span>
                  </div>
                  <div className="flex flex-col gap-1.5 max-h-[260px] overflow-y-auto pr-1">
                    {FAMILY_MEMBERS.map((member) => {
                      const isChecked = safeSelectedMembers.includes(member.name);
                      return (
                        <label
                          key={member.id}
                          className={`flex items-center justify-between px-2.5 py-2 rounded-lg select-none transition-colors border ${
                            isReadOnly ? 'cursor-default opacity-85' : 'cursor-pointer'
                          } ${
                            isChecked
                              ? 'bg-[#E5EFE9] border-[#1B4D3E]/50 text-[#153C30]'
                              : 'bg-[#FFFDF9] border-[#E3DCCB] text-[#1C2320] hover:border-[#C5D8CD]'
                          }`}
                        >
                          <div className="flex items-center gap-2.5 min-w-0">
                            <div className={`w-6 h-6 rounded-full flex items-center justify-center font-bold text-[10px] shrink-0 ${member.color}`}>
                              {member.initials}
                            </div>
                            <div className="flex flex-col min-w-0">
                              <span className="text-xs font-semibold leading-tight truncate">{member.name}</span>
                              <span className="text-[11px] text-[#56615B] truncate">{member.role}</span>
                            </div>
                          </div>
                          <input
                            type="checkbox"
                            disabled={isReadOnly}
                            checked={isChecked}
                            onChange={() => {
                              if (isReadOnly) return;
                              if (isChecked) {
                                setSelectedMembers(safeSelectedMembers.filter((m) => m !== member.name));
                              } else {
                                setSelectedMembers([...safeSelectedMembers, member.name]);
                              }
                            }}
                            className="w-4 h-4 rounded accent-[#1B4D3E] cursor-pointer shrink-0 disabled:cursor-not-allowed"
                          />
                        </label>
                      );
                    })}
                  </div>
                </div>

                {/* Colonne 2 : Invités extérieurs */}
                <div className="flex flex-col gap-2">
                  <span className="text-xs font-semibold text-[#2E3832]">Invités extérieurs (amis, proches)</span>
                  <div className="flex items-center gap-2 min-w-0">
                    <input
                      type="text"
                      disabled={isReadOnly}
                      value={guestInputValue || ''}
                      onChange={(e) => setGuestInputValue(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          if (!isReadOnly) handleAddGuest();
                        }
                      }}
                      placeholder="Prénom ou nom…"
                      className="flex-1 min-w-0 h-9 px-3 bg-[#FFFDF9] text-[#1C2320] text-xs sm:text-sm rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors placeholder:text-[#8E968F] disabled:opacity-75"
                    />
                    <button
                      type="button"
                      disabled={isReadOnly}
                      onClick={handleAddGuest}
                      className="h-9 px-3 rounded-lg bg-[#E5EFE9] hover:bg-[#1B4D3E] hover:text-white text-[#1B4D3E] text-xs font-semibold border border-[#C5D8CD] inline-flex items-center gap-1 transition-colors shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-[16px]">add</span>
                      Ajouter
                    </button>
                  </div>

                  <div className="flex flex-wrap gap-1.5 min-h-[42px] items-center p-2 rounded-lg bg-[#FFFDF9] border border-[#E3DCCB]">
                    {safeExternalGuests.length === 0 ? (
                      <span className="text-xs text-[#8E968F] italic px-1">Aucun invité extérieur</span>
                    ) : (
                      safeExternalGuests.map((guest, idx) => (
                        <span
                          key={`${guest}-${idx}`}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#E5EFE9] border border-[#C5D8CD] text-[#153C30] text-xs font-medium"
                        >
                          <span className="truncate max-w-[150px]">{guest}</span>
                          {!isReadOnly && (
                            <button
                              type="button"
                              aria-label={`Retirer ${guest}`}
                              onClick={() => handleRemoveGuest(guest)}
                              className="w-4 h-4 rounded-full inline-flex items-center justify-center text-[#56615B] hover:text-[#A8382B] transition-colors cursor-pointer"
                            >
                              <span className="material-symbols-outlined text-[13px]">close</span>
                            </button>
                          )}
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </div>
          </section>

          {/* SECTION 6: Régime de cohabitation & Notes logistiques */}
          <section className="space-y-3">
            <div className="flex items-center justify-between border-b border-[#E5DEC9] pb-1.5">
              <span className="text-[11px] font-mono uppercase tracking-[0.14em] font-semibold text-[#1B4D3E]">
                Cohabitation &amp; Notes
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
              {/* Option 1 : Cohabitation Totale */}
              <button
                type="button"
                disabled={isReadOnly}
                onClick={() => !isReadOnly && setCohabitationType('total')}
                className={`flex flex-col items-start p-3 rounded-lg text-left border transition-all ${
                  isReadOnly ? 'cursor-default' : 'cursor-pointer'
                } ${
                  cohabitationType === 'total'
                    ? 'bg-[#E5EFE9] border-[#1B4D3E] text-[#153C30]'
                    : 'bg-[#FFFDF9] border-[#D6CEBE] hover:border-[#C5D8CD] text-[#1C2320]'
                }`}
              >
                <div className="flex items-center justify-between w-full mb-1">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[17px] text-[#1B4D3E]">groups</span>
                    Totale
                  </span>
                  <span className={`w-3.5 h-3.5 rounded-full border-2 flex items-center justify-center ${
                    cohabitationType === 'total' ? 'border-[#1B4D3E]' : 'border-[#C5BEB0]'
                  }`}>
                    {cohabitationType === 'total' && <span className="w-1.5 h-1.5 rounded-full bg-[#1B4D3E]" />}
                  </span>
                </div>
                <p className="text-[11px] text-[#56615B] leading-snug">
                  Autres chambres ouvertes aux associés.
                </p>
              </button>

              {/* Option 2 : Autre bâtiment uniquement */}
              <div className="relative group flex flex-col">
                <button
                  type="button"
                  disabled={isOtherBuildingDisabled || isReadOnly}
                  onClick={() => !isOtherBuildingDisabled && !isReadOnly && setCohabitationType('other_building')}
                  className={`flex-1 flex flex-col items-start p-3 rounded-lg text-left border transition-all w-full ${
                    isOtherBuildingDisabled || isReadOnly
                      ? 'bg-[#F2EFE7]/50 border-[#E5DEC9] text-[#8E968F] cursor-not-allowed opacity-65'
                      : cohabitationType === 'other_building'
                      ? 'bg-[#E5EFE9] border-[#1B4D3E] text-[#153C30] cursor-pointer'
                      : 'bg-[#FFFDF9] border-[#D6CEBE] hover:border-[#C5D8CD] text-[#1C2320] cursor-pointer'
                  }`}
                >
                  <div className="flex items-center justify-between w-full mb-1">
                    <span className="text-xs font-semibold flex items-center gap-1.5">
                      <span className="material-symbols-outlined text-[17px] text-[#1B4D3E]">cottage</span>
                      Autre bâtiment
                    </span>
                    <span className={`w-3.5 h-3.5 rounded-full border-2 flex items-center justify-center ${
                      cohabitationType === 'other_building' ? 'border-[#1B4D3E]' : 'border-[#C5BEB0]'
                    }`}>
                      {cohabitationType === 'other_building' && <span className="w-1.5 h-1.5 rounded-full bg-[#1B4D3E]" />}
                    </span>
                  </div>
                  <p className="text-[11px] text-[#56615B] leading-snug">
                    Restreinte à l’autre demeure uniquement.
                  </p>
                </button>
              </div>

              {/* Option 3 : Exclusif */}
              <button
                type="button"
                disabled={isReadOnly}
                onClick={() => !isReadOnly && setCohabitationType('exclusive')}
                className={`flex flex-col items-start p-3 rounded-lg text-left border transition-all ${
                  isReadOnly ? 'cursor-default' : 'cursor-pointer'
                } ${
                  cohabitationType === 'exclusive'
                    ? 'bg-[#FBF4E4] border-[#B47A1E] text-[#6E490D]'
                    : 'bg-[#FFFDF9] border-[#D6CEBE] hover:border-[#C5D8CD] text-[#1C2320]'
                }`}
              >
                <div className="flex items-center justify-between w-full mb-1">
                  <span className="text-xs font-semibold flex items-center gap-1.5">
                    <span className="material-symbols-outlined text-[17px] text-[#9A6B19]">lock</span>
                    Exclusif
                  </span>
                  <span className={`w-3.5 h-3.5 rounded-full border-2 flex items-center justify-center ${
                    cohabitationType === 'exclusive' ? 'border-[#B47A1E]' : 'border-[#C5BEB0]'
                  }`}>
                    {cohabitationType === 'exclusive' && <span className="w-1.5 h-1.5 rounded-full bg-[#B47A1E]" />}
                  </span>
                </div>
                <p className="text-[11px] text-[#56615B] leading-snug">
                  Privatisation complète du domaine.
                </p>
              </button>
            </div>

            {/* Champ Notes */}
            <div className="flex flex-col gap-1.5">
              <label className="text-xs font-semibold text-[#2E3832]" htmlFor="stay-notes">
                Précisions logistiques
              </label>
              <textarea
                id="stay-notes"
                rows={3}
                disabled={isReadOnly}
                value={notes || ''}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Arrivée tardive, enfants en bas âge, animaux, besoins particuliers…"
                className="w-full p-3 bg-[#FFFDF9] text-[#1C2320] text-sm rounded-lg border border-[#D6CEBE] focus:border-[#1B4D3E] focus:outline-none transition-colors resize-none placeholder:text-[#8E968F] disabled:opacity-75"
              />
            </div>
          </section>

          </div>

          {/* Pied de panneau sobre */}
          <footer className="px-5 sm:px-7 py-4 border-t border-[#D6CEBE] bg-[#F2EFE7]/90 flex items-center justify-between gap-3 flex-wrap shrink-0">
            {isReadOnly ? (
              <div className="w-full flex justify-end">
                <button
                  type="button"
                  onClick={handleSafeClose}
                  className="px-5 py-2.5 rounded-lg bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs sm:text-sm font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer"
                >
                  Fermer
                </button>
              </div>
            ) : (
              <>
                <div>
                  {isEditMode && (
                    <button
                      type="button"
                      onClick={handleDeleteBooking}
                      disabled={submitting}
                      className="px-3.5 py-2 rounded-lg text-xs sm:text-sm font-semibold inline-flex items-center gap-1.5 text-[#A8382B] hover:bg-[#FDF0EC] border border-transparent hover:border-[#E6B8AA] transition-colors cursor-pointer disabled:opacity-50"
                    >
                      <span className="material-symbols-outlined text-[17px]">delete</span>
                      Annuler ce séjour
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-2.5 ml-auto">
                  <button
                    type="button"
                    onClick={handleSafeClose}
                    className="px-4 py-2 rounded-lg text-xs sm:text-sm font-medium text-[#56615B] hover:text-[#1C2320] hover:bg-[#E5DEC9]/60 transition-colors cursor-pointer"
                  >
                    Annuler
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="px-5 py-2.5 rounded-lg bg-[#1B4D3E] hover:bg-[#153C30] text-[#FAF8F2] text-xs sm:text-sm font-semibold inline-flex items-center gap-2 transition-colors shadow-xs cursor-pointer disabled:opacity-50"
                  >
                    {submitting ? (
                      <span className="inline-block w-4 h-4 border-2 border-[#FAF8F2] border-t-transparent rounded-full animate-spin"></span>
                    ) : (
                      <span className="material-symbols-outlined text-[17px]">check</span>
                    )}
                    {isEditMode ? 'Enregistrer les modifications' : 'Confirmer le séjour'}
                  </button>
                </div>
              </>
            )}
          </footer>
        </form>

        {/* Modale de confirmation Quitter sans enregistrer si dirty (Annotation 9) */}
        <DiscardChangesModal
          isOpen={showDiscardConfirm}
          onCancel={() => setShowDiscardConfirm(false)}
          onConfirm={() => {
            setShowDiscardConfirm(false);
            onClose();
          }}
        />

      </div>
    </div>
  );
}

export default function BookingModal(props) {
  if (!props.isOpen) return null;
  const content = (
    <BookingErrorBoundary onClose={props.onClose}>
      <BookingModalContent {...props} />
    </BookingErrorBoundary>
  );
  return typeof document !== 'undefined' ? createPortal(content, document.body) : content;
}
