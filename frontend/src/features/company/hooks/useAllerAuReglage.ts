import { useEffect, useRef } from "react";

import { normaliser, type CarteDeReglages } from "@/features/company/lib/indexDesReglages";

/** Un réglage choisi dans la recherche. Un nouvel objet à chaque choix relance le défilement. */
export interface CibleDeReglage {
  carte: CarteDeReglages;
  libelle: string;
  groupe?: string;
}

const CADENCE_MS = 200;
const ATTENTE_MAX_MS = 15_000;
/** Les cartes du dessus se chargent encore et poussent la cible : on la suit ce temps-là. */
const SUIVI_MS = 8_000;
const DUREE_DU_REPERE_MS = 3_000;

const visible = (el: HTMLElement) => el.getClientRects().length > 0;
const hautDe = (el: Element) => el.getBoundingClientRect().top;

/** Le texte écrit dans l'élément même, sans celui de ses enfants (code DSN, explication). */
const texteDirect = (el: Element) =>
  [...el.childNodes].map((n) => (n.nodeType === Node.TEXT_NODE ? (n.textContent ?? "") : "")).join("");

/** La case dans la carte ; un libellé suivi d'un mot (« … en 2026 ») convient aussi. */
function trouverLibelle(carte: HTMLElement, libelle: string): HTMLElement | null {
  const cherche = normaliser(libelle);
  const textes = [
    ...carte.querySelectorAll<HTMLElement>("label, legend, button, h3, h4, th, td, p, span"),
  ]
    .filter(visible)
    .map((el) => ({ el, texte: normaliser(el.textContent ?? "") }));
  return (
    textes.find(({ texte }) => texte === cherche) ??
    textes.find(({ el }) => normaliser(texteDirect(el)) === cherche) ??
    textes.find(({ texte }) => texte.startsWith(`${cherche} `) && texte.length < cherche.length + 30)
  )?.el ?? null;
}

/** Onglet de la carte (« Onglet Prévoyance ») ou zones repliées où se range une case absente de l'écran. */
function ouvrirLaZone(carte: HTMLElement, groupe?: string): boolean {
  const onglet = [...carte.querySelectorAll<HTMLElement>('[role="tab"][aria-selected="false"]')].find(
    (t) => normaliser(`Onglet ${t.textContent ?? ""}`) === normaliser(groupe ?? ""),
  );
  // Les onglets changent à l'appui, pas au relâchement.
  onglet?.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
  const repliees = carte.querySelectorAll<HTMLElement>(
    'button[aria-expanded="false"]:not([role="combobox"]):not([aria-haspopup])',
  );
  repliees.forEach((zone) => zone.click());
  return onglet !== undefined || repliees.length > 0;
}

/**
 * Attend que la carte soit affichée (onglet chargé à la demande, section qui
 * s'ouvre), y amène, l'entoure un instant et y pose le focus du clavier. Dès
 * que l'utilisateur touche à la page, plus rien ne bouge.
 */
export function useAllerAuReglage(cible: CibleDeReglage | null, siIntrouvable: () => void): void {
  const introuvable = useRef(siIntrouvable);
  introuvable.current = siIntrouvable;

  useEffect(() => {
    if (!cible) return;
    let minuterie = 0;
    let carte: HTMLElement | null = null;
    let laMainEstPrise = false;
    let trouveeA = 0;
    let finDuRepere = 0;
    let dernierePlace = "";
    let zoneOuverte = false;
    const debut = Date.now();

    const prendreLaMain = () => {
      laMainEstPrise = true;
    };
    const gestes = ["wheel", "touchmove", "keydown", "pointerdown"] as const;

    const suivre = (el: HTMLElement) => {
      // Une case loin dans la carte : on va à la case, pas au titre.
      const ligne = trouverLibelle(el, cible.libelle);
      if (!ligne && !zoneOuverte) zoneOuverte = ouvrirLaZone(el, cible.groupe);
      // Rangée dans « Options avancées » repliées : on les ouvre, sinon rien ne défile.
      ligne?.closest("details")?.setAttribute("open", "");
      const loin = ligne !== null && hautDe(ligne) - hautDe(el) > window.innerHeight * 0.6;
      const but = loin ? ligne : el;
      // Place dans l'onglet, pas dans la fenêtre : un défilement à la main ne la change pas.
      const panneau = el.closest('[role="tabpanel"]') ?? document.body;
      const place = `${loin}:${Math.round(hautDe(but) - hautDe(panneau))}`;
      if (place === dernierePlace) return;
      dernierePlace = place;
      finDuRepere = Date.now() + DUREE_DU_REPERE_MS;
      el.dataset.surligne = "true";
      but.scrollIntoView({ block: loin ? "center" : "start" });
    };

    const tour = () => {
      const maintenant = Date.now();
      if (!carte) {
        const el = document.querySelector<HTMLElement>(`[data-carte="${cible.carte.id}"]`);
        if (el && visible(el)) {
          carte = el;
          trouveeA = maintenant;
          el.focus({ preventScroll: true });
          gestes.forEach((g) => window.addEventListener(g, prendreLaMain, { passive: true }));
        } else if (maintenant - debut > ATTENTE_MAX_MS) {
          introuvable.current();
          return;
        }
      }
      const suivi = maintenant - trouveeA < SUIVI_MS && !laMainEstPrise;
      if (carte && suivi) suivre(carte);
      if (carte && maintenant > finDuRepere) carte.removeAttribute("data-surligne");
      if (!carte || suivi || maintenant <= finDuRepere) {
        minuterie = window.setTimeout(tour, CADENCE_MS);
      }
    };
    // Après le rendu qui ouvre la section.
    minuterie = window.setTimeout(tour, 0);

    return () => {
      window.clearTimeout(minuterie);
      carte?.removeAttribute("data-surligne");
      gestes.forEach((g) => window.removeEventListener(g, prendreLaMain));
    };
  }, [cible]);
}
