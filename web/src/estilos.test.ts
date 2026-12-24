import { describe, expect, it } from "vitest";
import css from "./estilos.css?raw";
import { ESTADOS } from "./modelo";

const bloque = (cabecera: string) => css.split(`@media (${cabecera}) {`)[1].split("\n}\n")[0];
const selectores = (trozo: string) =>
  [...trozo.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{[^{}]*\}/g)].flatMap((m) => m[1].split(",").map((s) => s.trim()));

describe("estilos", () => {
  it("lo del movil y la ventana mediana solo cambia con el directo encendido", () => {
    const s = selectores(bloque("max-width: 1000px"));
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

  it("las etiquetas de estado se leen: contraste de 4,5 a 1 como minimo", () => {
    const variables = Object.fromEntries([...css.matchAll(/--([a-z_]+): (#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]]));
    const luz = (hex: string) => {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const etiquetas = [...css.matchAll(/\.chip\.estado-(\w+) \{ background: var\(--(\w+)\);(?: color: (#[0-9a-f]{6});)? \}/g)];
    expect(etiquetas.map((m) => m[1]).sort()).toEqual([...ESTADOS].sort());
    for (const [, , fondo, letra] of etiquetas) {
      const [clara, oscura] = [luz(variables[fondo]), luz(letra ?? "#ffffff")].sort((a, b) => b - a);
      expect((clara + 0.05) / (oscura + 0.05)).toBeGreaterThanOrEqual(4.5);
    }
  });
});
