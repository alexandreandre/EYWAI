import { describe, expect, it } from 'vitest';
import { anneeDeClotureRtt, anneeDesRttALire } from './clotureRtt';

describe('clôture des RTT', () => {
  it("n'est pas proposée en octobre : la période court jusqu'au 31/12", () => {
    expect(anneeDeClotureRtt(false, new Date(2026, 9, 10))).toBeNull();
    expect(anneeDeClotureRtt(undefined, new Date(2026, 9, 10))).toBeNull();
  });

  it('est proposée en décembre, pour l’année en cours', () => {
    expect(anneeDeClotureRtt(false, new Date(2026, 11, 2))).toBe(2026);
  });

  it('est proposée dès que le rappel de fin d’année est actif', () => {
    expect(anneeDeClotureRtt(true, new Date(2026, 10, 20))).toBe(2026);
  });

  it('reste proposée en janvier et en février, pour l’année finie', () => {
    expect(anneeDeClotureRtt(false, new Date(2027, 0, 1))).toBe(2026);
    expect(anneeDeClotureRtt(false, new Date(2027, 1, 28))).toBe(2026);
    expect(anneeDeClotureRtt(false, new Date(2027, 2, 1))).toBeNull();
  });

  it('lit au serveur l’année qui se clôture', () => {
    expect(anneeDesRttALire(new Date(2027, 0, 4))).toBe(2026);
    expect(anneeDesRttALire(new Date(2026, 9, 4))).toBe(2026);
  });
});
