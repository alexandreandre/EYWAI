import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import type { ActualHoursData } from '@/api/calendar';
import { ArriveeDuJour } from './ArriveeDuJour';

const JOUR = { jour: 1, type: 'travail', heures_faites: 8, debut: '06:12', fin: '14:36' };
const NOTE = { debut: '06:00', fin: '14:30', pause: 30, releve: 7.9, heures: 8, retard: 12 };

const textes = (jour: ActualHoursData) =>
  renderToStaticMarkup(createElement(ArriveeDuJour, { jour }))
    .split(/<[^>]+>/)
    .filter(Boolean);

describe('ArriveeDuJour', () => {
  it('sans arrondi : « Arrivée », comme avant', () => {
    expect(textes(JOUR)).toEqual(['Arrivée 06:12']);
    expect(textes({ ...JOUR, debut: null })).toEqual([]);
  });

  it('avec l’arrondi : pointé, dessous arrondi, et le retard', () => {
    expect(textes({ ...JOUR, arrondi: NOTE })).toEqual([
      'Pointé 06:12 – 14:36',
      'Arrondi 06:00 – 14:30',
      'Retard 12 min',
    ]);
  });

  it('un jour non arrondi dit pourquoi', () => {
    expect(
      textes({ ...JOUR, fin: null, arrondi: { motif: 'depart_manquant', releve: 8, heures: 8, retard: 0 } })
    ).toEqual(['Pointé 06:12 – ?', 'Non arrondi : départ manquant']);
  });
});
