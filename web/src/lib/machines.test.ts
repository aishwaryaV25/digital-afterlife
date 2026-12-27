import { expect, test } from "vitest";

import { copiesOf, destroy, fresh, land, type Machines, repair, replace, say } from "./machines";

const mend = (machines: Machines): Machines => {
  const flying = repair(machines);
  return flying ? mend(land({ ...machines, flying })) : machines;
};

test("a lost copy is made again on a computer that had none", () => {
  const hurt = destroy(fresh, 0);
  expect(copiesOf(hurt)).toBe(2);
  const well = mend(hurt);
  expect(copiesOf(well)).toBe(3);
  expect(well.list[1]).toEqual({ up: true, copy: true });
});

test("the picture outlives four computers if there is time to repair in between", () => {
  let machines = fresh;
  for (const at of [0, 1, 2, 3]) machines = mend(destroy(machines, at));
  expect(copiesOf(machines)).toBe(1);
  expect(say(machines)).toContain("Replace one");
});

test("losing every copy at once cannot be repaired, not even with new computers", () => {
  let machines = fresh;
  for (const at of [0, 2, 4]) machines = destroy(machines, at);
  for (const at of [0, 2, 4]) machines = mend(replace(machines, at));
  expect(copiesOf(machines)).toBe(0);
  expect(say(machines)).toContain("gone");
});

test("a copy on its way is lost with the computer at either end", () => {
  const flying = { from: 2, to: 1 };
  const hurt = { ...destroy(fresh, 0), flying };
  expect(destroy(hurt, 1).flying).toBeNull();
  expect(destroy(hurt, 2).flying).toBeNull();
  expect(destroy(hurt, 3).flying).toEqual(flying);
});
