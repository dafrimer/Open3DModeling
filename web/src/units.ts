export type LengthUnit = 'mm' | 'in';

const mmPerInch = 25.4;
const formatters = {
  mm: new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }),
  in: new Intl.NumberFormat(undefined, { maximumFractionDigits: 4 }),
};

export function displayLength(mm: number, unit: LengthUnit): number {
  return unit === 'mm' ? mm : mm / mmPerInch;
}

export function formatLength(mm: number, unit: LengthUnit): string {
  return formatters[unit].format(displayLength(mm, unit));
}

export function lengthInput(mm: number, unit: LengthUnit): string {
  return String(Number(displayLength(mm, unit).toFixed(6)));
}

export function millimeters(value: number, unit: LengthUnit): number {
  return unit === 'mm' ? value : Number((value * mmPerInch).toPrecision(12));
}

// Fit scenes in saved revisions store their explanatory measurements as mm text.
export function formatFitNote(note: string, unit: LengthUnit): string {
  return unit === 'mm' ? note : note.replace(/\b(\d+(?:\.\d+)?) mm\b/g,
    (_, value: string) => `${formatLength(Number(value), unit)} in`);
}
