// French copy for API codes, notification types and domain values.
import { fmtTime } from './time.js'

const ERRORS = {
  DEVICE_OFFLINE: 'Le boîtier est hors ligne. Reconnectez-le avant de transmettre des réglages.',
  DEVICE_CONTROL_NOT_READY: 'L’équipe OptiSpace doit activer le contrôle de ce boîtier.',
  DEVICE_ALREADY_ASSIGNED: 'Ce boîtier est déjà associé à une salle. Actualisez la page.',
  COMMAND_IN_PROGRESS: 'Une commande attend déjà sa confirmation. Patientez avant de réessayer.',
  AUDIO_UNAVAILABLE: 'Le son est indisponible sur ce boîtier.',
  AUDIO_FAILED: 'Le boîtier n’a pas pu jouer le son.',
  AUDIO_BUSY: 'Le haut-parleur est occupé. Réessayez dans quelques secondes.',
  RADAR_UNAVAILABLE: 'Ce radar UART n’est pas disponible sur le boîtier.',
  RADAR_READ_REQUIRED: 'Relisez les réglages du radar avant de modifier sa portée.',
  RADAR_CONFIG_CHANGED: 'Les réglages ont changé. Relisez-les avant de réessayer.',
  WIFI_CONFIGURATION_UNAVAILABLE: 'Le changement distant de Wi-Fi n’est pas configuré sur le serveur.',
  WIFI_CONNECTION_FAILED: 'Connexion impossible. Vérifiez le mot de passe.',
  WIFI_NOT_CONFIRMED: 'Connexion non confirmée. Réessayez.',
  WIFI_STORAGE_FAILED: 'Le réseau n’a pas pu être enregistré.',
  WIFI_SCAN_FAILED: 'Recherche des réseaux indisponible. Réessayez.',
  WIFI_SCAN_BUSY: 'Une recherche est en cours. Patientez un instant.',
  WIFI_CONNECTION_BUSY: 'Une connexion est en cours. Patientez un instant.',
  INVALID_WIFI: 'Indiquez un SSID de 32 octets maximum et un mot de passe WPA2 de 8 à 63 caractères ASCII.',
  INVALID_CONFIGURATION: 'Les paramètres de configuration ne sont pas valides.',
  SPACE_NAME_TAKEN: 'Un espace porte déjà ce nom dans votre entreprise.',
  RESERVATION_CONFLICT: 'Ce créneau vient d’être réservé. Choisissez un autre espace ou un autre horaire.',
  INVALID_SLOT: 'Ce créneau n’est pas valide : début à venir, horaires sur 5 min et durée autorisée pour cet espace.',
  NOT_OWNER: 'Seule la personne qui a réservé peut modifier ou annuler cette réservation.',
  RESERVATION_ENDED: 'Cette réservation est terminée ou libérée : elle ne peut plus être modifiée.',
  FORBIDDEN: 'Vous n’avez pas accès à cette page.',
  CONFIRMATION_REQUIRED: 'Confirmez le descellement pour continuer.',
  DEVICE_UNASSIGNED: 'Affectez d’abord ce boîtier à un espace.',
  DEVICE_NOT_FOUND: 'Ce boîtier n’existe plus. Actualisez la page.',
  SPACE_NOT_FOUND: 'Cet espace n’existe plus. Actualisez la page.',
  SPACE_HAS_DEVICE: 'Cet espace a déjà un boîtier.',
  SPACE_HAS_BOOKINGS: 'Des réservations sont encore à venir dans cet espace : fermez-le à la réservation, puis supprimez-le une fois qu’elles sont passées ou annulées.',
  INVALID_SETTINGS: 'Réglages incohérents : durées min ≤ max et ouverture avant fermeture.',
  INVALID_SPACE: 'La durée minimale de l’espace doit être inférieure ou égale à sa durée maximale.',
  INVALID_PERIOD: 'Cette période n’est pas valide : au moins une minute écoulée et 31 jours au plus.',
  TOO_MANY_SPACES: 'Plus de 50 espaces en service : le tableau de bord ne peut pas tous les comparer.',
  RESERVATION_NOT_FOUND: 'Cette réservation n’existe plus. Actualisez la page.',
  ALERT_NOT_FOUND: 'Cette alerte n’existe plus. Actualisez la page.',
  NOTIFICATION_NOT_FOUND: 'Cette notification n’existe plus. Actualisez la page.',
  INVALID_PUSH_ENDPOINT: 'Le service de notification de ce navigateur n’est pas pris en charge.',
  CALENDAR_URL_INVALID: 'Ce lien n’est pas accepté : il doit commencer par https:// ou webcal:// et pointer vers un agenda en ligne.',
  CALENDAR_UNREACHABLE: 'Impossible de joindre cet agenda. Vérifiez le lien, ou réessayez plus tard.',
  CALENDAR_UNREADABLE: 'Ce lien ne renvoie pas un agenda lisible (.ics).',
  AI_UNAVAILABLE: 'L’assistant IA n’est pas configuré sur ce serveur.',
  AI_FAILED: 'L’assistant IA n’a pas pu répondre. Réessayez ou remplissez les critères.',
  AI_BUDGET_SPENT: 'L’assistant IA a atteint sa limite du jour. Remplissez les critères, ou réessayez demain.',
  CONVERSATION_FULL: 'Cette conversation compte déjà 5 questions. Commencez une nouvelle conversation.',
  CONVERSATION_NOT_FOUND: 'Cette conversation n’existe plus : les conversations sont conservées 90 jours.',
  ASSISTANT_LIMIT_REACHED: 'Votre entreprise a posé ses 20 questions du jour à l’assistant. Réessayez demain.',
  COMPANY_NOT_FOUND: 'Cette entreprise n’existe pas ou n’a encore aucun compte.',
  COMPANY_REQUIRED: 'Enregistrez d’abord la fiche de l’entreprise.',
  OVERLAPPING_SUBSCRIPTION: 'Cette période chevauche une période existante : elle doit commencer après le début de la dernière.',
  NOT_LAST_SUBSCRIPTION: 'Seule la dernière période peut être supprimée.',
  SUBSCRIPTION_NOT_FOUND: 'Cette période n’existe plus. Actualisez la page.',
  TIMEOUT: 'Le serveur met trop de temps à répondre. Réessayez dans un instant.',
  HTTP_504: 'Le serveur met trop de temps à répondre. Réessayez dans un instant.',
  // api.js gives this code to a 422 whose detail is FastAPI's list of field errors.
  HTTP_422: 'Données invalides.',
  NETWORK: 'Pas de connexion. Réessayez dans quelques instants.',
}

// Text for an ApiError (or anything thrown); unknown codes get a generic message.
export const errorText = (error) => ERRORS[error?.code] ?? 'Une erreur est survenue. Réessayez dans quelques instants.'

// The dashboard assistant has no criteria form to fall back on.
const ASSISTANT_ERRORS = {
  AI_FAILED: 'L’assistant IA n’a pas pu répondre. Reformulez la question ou réessayez dans un instant.',
  AI_BUDGET_SPENT: 'L’assistant IA a atteint sa limite du jour. Réessayez demain.',
  // The backend usually still saves the turn: asking again would spend a second question.
  TIMEOUT: 'La réponse peut encore arriver : regardez l’onglet Conversations avant de reposer la question.',
  HTTP_504: 'La réponse peut encore arriver : regardez l’onglet Conversations avant de reposer la question.',
}
export const assistantErrorText = (error) => ASSISTANT_ERRORS[error?.code] ?? errorText(error)

// Notification `params`: space_name, plus `at` (ABSENCE_WARNING release time, RELEASED time,
// DEVICE_OFFLINE since) or space_type, start_at, end_at (SPACE_AVAILABLE); times are UTC ISO.
export const NOTIFICATIONS = {
  ABSENCE_WARNING: {
    title: 'Absence détectée', color: '#D9771F',
    text: (p) => `Personne n’est détecté dans ${p.space_name}. Sans présence, la réservation sera libérée à ${fmtTime(p.at)}.`,
  },
  RELEASED: {
    title: 'Réservation libérée', color: '#8A94A3',
    text: (p) => `Votre réservation de ${p.space_name} a été libérée à ${fmtTime(p.at)}.`,
  },
  SPACE_AVAILABLE: {
    title: 'Espace disponible', color: '#1A8F4E',
    text: (p) => `${p.space_name} est disponible de ${fmtTime(p.start_at)} à ${fmtTime(p.end_at)}.`,
  },
  DEVICE_OFFLINE: {
    title: 'Boîtier hors ligne', color: '#D63F45',
    text: (p) => `Le boîtier de ${p.space_name} est hors ligne depuis ${fmtTime(p.at)}.`,
  },
  DEVICE_SEALED: {
    title: 'Boîtier rescellé', color: '#2F6FE0',
    text: (p) => `Le boîtier de ${p.space_name} a été rescellé.`,
  },
}

// space_state (spec §5) -> [label, dot color]: three colours like the device LED, grey when the device is silent or sealed.
export const SPACE_STATES = {
  free: ['Libre', '#1A8F4E'],
  awaiting_presence: ['Réservée, en attente', '#D9771F'],
  occupied_reserved: ['Occupée', '#D63F45'],
  occupied_unreserved: ['Occupée', '#D63F45'],
  unknown: ['Hors ligne', '#8A94A3'],
  sealed: ['Hors ligne', '#8A94A3'],
}

// GET /devices item -> key of DEVICE_STATES; offline wins so a dead box is never shown as fine.
export const deviceState = (d) => (!d.online ? 'offline' : d.seal === 'unsealed' ? 'active' : d.space ? 'sealed' : 'new')
export const DEVICE_STATES = {
  new: ['Scellé, non affecté', '#8A94A3'],
  sealed: ['Scellé', '#8A94A3'],
  active: ['En ligne', '#1A8F4E'],
  offline: ['Hors ligne', '#8A94A3'],
}

export const SPACE_TYPES = { meeting_room: 'Salle de réunion', individual_booth: 'Bulle individuelle' }

export const floorLabel = (n) => (n === 0 ? 'RDC' : n === 1 ? '1er étage' : n < 0 ? `Sous-sol ${-n}` : `${n}e étage`)
