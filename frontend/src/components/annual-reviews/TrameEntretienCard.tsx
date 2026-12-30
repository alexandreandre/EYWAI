import { ClipboardList } from "lucide-react";

import type { InterviewTemplate } from "@/api/interviewTemplates";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { choixDeLaQuestion } from "@/lib/trameEntretien";

/** Les questions du modèle choisi, à lire avant et pendant l'entretien. */
export function TrameEntretienCard({
  modele,
  onChoisir,
}: {
  modele: InterviewTemplate | undefined;
  onChoisir: () => void;
}) {
  if (!modele) {
    return (
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2 text-lg">
              <ClipboardList className="h-5 w-5 text-muted-foreground" />
              Questions de l&apos;entretien
            </CardTitle>
            <CardDescription>
              Choisissez un modèle : ses questions s&apos;affichent ici et dans le compte-rendu.
            </CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={onChoisir}>
            Choisir un modèle
          </Button>
        </CardHeader>
      </Card>
    );
  }

  const sections = [...modele.sections].sort((a, b) => a.position - b.position);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-lg">
          <ClipboardList className="h-5 w-5 text-muted-foreground" />
          Questions de l&apos;entretien
        </CardTitle>
        <CardDescription>
          Modèle « {modele.name} ». Les réponses se notent dans le compte-rendu, une fois
          l&apos;entretien réalisé.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {sections.map((section, i) => (
          <section key={section.id}>
            <h3 className="text-sm font-semibold">
              {i + 1}. {section.title}
            </h3>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
              {[...section.questions]
                .sort((a, b) => a.position - b.position)
                .map((question) => {
                  const choix = choixDeLaQuestion(question);
                  return (
                    <li key={question.id}>
                      {question.label}
                      {choix.length > 0 ? (
                        <span className="text-muted-foreground"> ({choix.join(" / ")})</span>
                      ) : null}
                    </li>
                  );
                })}
            </ul>
          </section>
        ))}
      </CardContent>
    </Card>
  );
}
