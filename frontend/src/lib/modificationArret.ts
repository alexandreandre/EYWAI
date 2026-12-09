/**
 * Modifier un arrêt déjà posé, sans l'annuler : nature, type d'arrêt,
 * subrogation (retour d'Elsa du 09/12/2026). Mêmes règles que le serveur
 * (backend/app/modules/absences/domain/modification_arret.py) :
 * - le type d'arrêt va avec la nature (TYPES_ARRET_PAR_NATURE) ;
 * - pas de bascule vers ou depuis le mi-temps thérapeutique, qui se saisit jour
 *   par jour ;
 * - le congé supplémentaire de naissance n'a pas de subrogation à choisir.
 */
import type { ArretType, ModificationArretPayload } from '@/api/absences';
import {
  LIBELLES_NATURE_ARRET,
  TYPES_ARRET_PAR_NATURE,
  libelleTypeArret,
} from '@/lib/employeeAbsencesUtils';

const MI_TEMPS = 'mi_temps_therapeutique';

export interface ArretModifiable {
  type: string;
  arret_type: string | null;
  subrogation_active: boolean;
}

export interface ChoixArret {
  nature: string;
  arretType: string;
  subrogation: boolean;
}

function typesPermis(nature: string, typeInitial: string | null): readonly string[] {
  const mtt = typeInitial === MI_TEMPS;
  return (TYPES_ARRET_PAR_NATURE[nature] ?? []).filter((t) => (t === MI_TEMPS) === mtt);
}

/** Les natures proposées : celles qui acceptent au moins un type permis. */
export function naturesProposees(typeInitial: string | null): { value: string; label: string }[] {
  return Object.entries(LIBELLES_NATURE_ARRET)
    .filter(([nature]) => typesPermis(nature, typeInitial).length > 0)
    .map(([value, label]) => ({ value, label }));
}

/** Les types d'arrêt proposés pour cette nature. */
export function typesProposes(
  nature: string,
  typeInitial: string | null,
): { value: string; label: string }[] {
  return typesPermis(nature, typeInitial).map((value) => ({ value, label: libelleTypeArret(value) }));
}

/** Le type gardé quand la nature change : le même s'il va, sinon le premier proposé. */
export function typeApresNature(nature: string, typeActuel: string, typeInitial: string | null): string {
  const permis = typesPermis(nature, typeInitial);
  return permis.includes(typeActuel) ? typeActuel : (permis[0] ?? typeActuel);
}

/** La subrogation se choisit, sauf pour le congé supplémentaire de naissance. */
export function subrogationAChoisir(arretType: string): boolean {
  return arretType !== 'conge_supplementaire_naissance';
}

export function choixInitial(arret: ArretModifiable): ChoixArret {
  return {
    nature: arret.type,
    arretType: arret.arret_type ?? '',
    subrogation: arret.subrogation_active,
  };
}

/** Ce qui change, à envoyer ; null si rien ne change. */
export function changementsArret(
  arret: ArretModifiable,
  choix: ChoixArret,
): ModificationArretPayload | null {
  const payload: ModificationArretPayload = {};
  if (choix.nature !== arret.type) payload.type = choix.nature as ModificationArretPayload['type'];
  if (choix.arretType && choix.arretType !== arret.arret_type) {
    payload.arret_type = choix.arretType as ArretType;
  }
  if (subrogationAChoisir(choix.arretType) && choix.subrogation !== arret.subrogation_active) {
    payload.subrogation_active = choix.subrogation;
  }
  return Object.keys(payload).length > 0 ? payload : null;
}
