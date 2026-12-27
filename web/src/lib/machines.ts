/** Five computers and the copies of one picture on them, as a small model of what the vault does. */

export const COPIES = 3;
/** Seconds that a copy is on its way. */
export const FLIGHT = 1.3;

export interface Machine {
  up: boolean;
  copy: boolean;
}

export interface Machines {
  list: readonly Machine[];
  /** A copy on its way from one computer to another. */
  flying: { from: number; to: number } | null;
}

export const fresh: Machines = {
  list: [true, false, true, false, true].map((copy) => ({ up: true, copy })),
  flying: null,
};

export const copiesOf = ({ list }: Machines) => list.filter(({ copy }) => copy).length;

const change = (list: readonly Machine[], at: number, machine: Machine) => list.map((old, index) => (index === at ? machine : old));

/** Its disk goes with it, and so does a copy that was coming from it or going to it. */
export function destroy({ list, flying }: Machines, at: number): Machines {
  return {
    list: change(list, at, { up: false, copy: false }),
    flying: flying && (flying.from === at || flying.to === at) ? null : flying,
  };
}

/** A new computer stands in for a destroyed one. It is empty. */
export function replace({ list, flying }: Machines, at: number): Machines {
  return { list: change(list, at, { up: true, copy: false }), flying };
}

/** The next copy to make, or null if none is needed or possible. */
export function repair(machines: Machines): Machines["flying"] {
  const from = machines.list.findIndex(({ copy }) => copy);
  const to = machines.list.findIndex(({ up, copy }) => up && !copy);
  return from < 0 || to < 0 || copiesOf(machines) >= COPIES ? null : { from, to };
}

export function land({ list, flying }: Machines): Machines {
  return flying ? { list: change(list, flying.to, { up: true, copy: true }), flying: null } : { list, flying };
}

export function say(machines: Machines): string {
  const copies = copiesOf(machines);
  if (copies === 0) return "Every copy was destroyed before a new one could be made. The picture is gone.";
  if (machines.flying) return `The picture is safe. A new copy is on its way to computer ${machines.flying.to + 1}.`;
  if (copies === COPIES) {
    return machines.list.every(({ up }) => up)
      ? "Three of these computers have a copy of your picture. Destroy one."
      : "The picture is safe, with three good copies again.";
  }
  const left = copies === 1 ? "Only one good copy is left" : "Two good copies are left";
  return repair(machines) ? `${left}. A new one is being made.` : `${left}, and there is no computer to put another on. Replace one.`;
}
