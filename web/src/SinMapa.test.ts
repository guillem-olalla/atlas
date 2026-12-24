import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import type { Fallo } from "./carga";
import { SinMapa } from "./SinMapa";

const pinta = (fallo: Fallo | null, leyendo = false) => renderToStaticMarkup(createElement(SinMapa, { fallo, leyendo, reintentar: () => {} }));

it("sin fallo, solo dice que esta cargando", () => {
  expect(pinta(null, true)).toContain("Cargando el mapa…");
  expect(pinta(null, true)).not.toContain("<button");
});

it.each<Fallo>(["sin-conexion", "sin-mapa", "respuesta"])("con un fallo (%s) lo cuenta en castellano, dice que insiste y deja reintentar", (f) => {
  const html = pinta(f);
  expect(html).toContain("No se pudo cargar el mapa.");
  expect(html).toContain("Se vuelve a intentar solo cada 10 segundos.");
  expect(html).toContain(">Reintentar</button>");
  expect(html).not.toMatch(/fetch|token|JSON|HTTP|\b[45]\d\d\b/i);
  expect(pinta(f, true)).toContain(">Reintentando…</button>");
});
