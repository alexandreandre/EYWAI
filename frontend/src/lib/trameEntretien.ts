import type { InterviewTemplate, TemplateQuestion } from "@/api/interviewTemplates";

type QuestionLue = Pick<TemplateQuestion, "label" | "question_type" | "options" | "position">;
type TrameLue = {
  sections: { title: string; position: number; questions: QuestionLue[] }[];
};

const parPosition = <T extends { position: number }>(liste: T[]): T[] =>
  [...liste].sort((a, b) => a.position - b.position);

/** Les choix d'une question, dans l'ordre du modèle ; vide pour une réponse libre. */
export function choixDeLaQuestion(question: Pick<TemplateQuestion, "question_type" | "options">): string[] {
  if (question.question_type === "boolean") return ["Oui", "Non"];
  if (question.question_type !== "single_select" && question.question_type !== "multi_select") return [];
  return Array.isArray(question.options) ? question.options.map(String) : [];
}

/** « Date : » mais « Pourquoi ? » : pas de deux-points après une question. */
function avecDeuxPoints(label: string): string {
  return /[?:]$/.test(label.trim()) ? `${label.trim()} ` : `${label.trim()} : `;
}

function questionEnTexte(question: QuestionLue): string {
  const choix = choixDeLaQuestion(question);
  if (choix.length > 0) {
    const reponse = `Réponse (${choix.join(" / ")}) : `;
    return question.question_type === "boolean"
      ? `${question.label}\n${reponse}`
      : `${question.label}\n${reponse}\nCommentaires : `;
  }
  if (question.question_type === "textarea") return `${question.label}\n`;
  return avecDeuxPoints(question.label);
}

/** Le titre en capitales, sans toucher à la légende entre parenthèses. */
function titreEnCapitales(titre: string): string {
  return titre.replace(/^[^(]+/, (debut) => debut.toLocaleUpperCase("fr-FR"));
}

/** Le modèle écrit en toutes lettres, prêt à remplir dans le compte-rendu. */
export function trameEnTexte(trame: TrameLue | InterviewTemplate): string {
  return parPosition(trame.sections)
    .map((section, i) => {
      const titre = `${i + 1}. ${titreEnCapitales(section.title)}`;
      const questions = parPosition(section.questions).map((q) =>
        // Une rubrique d'une seule question du même nom ne la répète pas.
        q.label === section.title && q.question_type === "textarea" ? "" : questionEnTexte(q)
      );
      return [titre, ...questions].join("\n\n");
    })
    .join("\n\n\n");
}

/** Le texte d'un modèle auquel personne n'a encore répondu ne vaut pas compte-rendu. */
export function estTrameVierge(texte: string | null | undefined, trame: string | null): boolean {
  if (!trame) return false;
  const nettoyer = (t: string) => t.replace(/\s+/g, " ").trim();
  return nettoyer(texte ?? "") === nettoyer(trame);
}
