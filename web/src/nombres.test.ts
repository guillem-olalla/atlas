import { describe, expect, it } from "vitest";
import { corto, LARGO_CORTO, nombresCortos } from "./nombres";

const LARGO = "Agente que ordena las facturas del mes y avisa de las que no cuadran con el pedido";

describe("nombres cortos", () => {
  it.each([
    ["Agente de textos", "Agente de textos"],
    ["Agente de textos (escribe, resume y corrige)", "Agente de textos"],
    ["Copias: una cada noche, en otro servidor", "Copias"],
    [LARGO, "Agente que ordena las…"],
    ["Supercalifragilisticoespialidoso", "Supercalifragilisticoespi…"],
    ["(sin nombre)", "(sin nombre)"],
  ])("%s", (nombre, sale) => {
    expect(corto(nombre)).toBe(sale);
    expect(sale.length).toBeLessThanOrEqual(LARGO_CORTO);
  });

  it("dos piezas no se quedan con el mismo nombre", () => {
    const m = nombresCortos([
      { id: "copias-web", nombre: "Copias (de la web)" },
      { id: "copias-base", nombre: "Copias (de la base)" },
      { id: "igual-1", nombre: LARGO },
      { id: "igual-2", nombre: LARGO },
      { id: "otra", nombre: "Otra" },
    ]);
    expect([...m.values()]).toEqual(["Copias (de la web)", "Copias (de la base)", "igual-1", "igual-2", "Otra"]);
  });
});
