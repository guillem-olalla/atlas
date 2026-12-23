import { describe, expect, it } from "vitest";
import css from "./estilos.css?raw";

const bloque = (cabecera: string) => css.split(`@media (${cabecera}) {`)[1].split("\n}\n")[0];
const selectores = (trozo: string) =>
  [...trozo.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{[^{}]*\}/g)].flatMap((m) => m[1].split(",").map((s) => s.trim()));

describe("estilos", () => {
  it("lo del movil solo cambia con el directo encendido", () => {
    const s = selectores(bloque("max-width: 760px"));
    expect(s.length).toBeGreaterThan(10);
    expect(s.filter((x) => !x.startsWith(".con-directo"))).toEqual([]);
  });

  it("en directo, el mapa se puede arrastrar tambien desde encima de una linea", () => {
    expect(css).toMatch(/\.con-directo \.react-flow__edge \{\s*pointer-events: none;/);
  });

  it("nada se mueve para quien pide menos movimiento", () => {
    const normales = css.split("@media (prefers-reduced-motion")[0];
    const animados = [...normales.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter((m) => /(animation|transition):/.test(m[2])).map((m) => m[1].trim());
    const quietos = [...bloque("prefers-reduced-motion: reduce").matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter((m) => /animation: none/.test(m[2])).map((m) => m[1].trim());
    expect(animados.length).toBeGreaterThan(0);
    expect(quietos).toEqual(animados);
  });
});
