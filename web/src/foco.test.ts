import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { AHORA, evento, MAPA, resumen } from "./ejemplos";
import { alCerrar, conTeclado, enfocar, marcaBoton, selectorBoton, selectorPieza, TITULO_PANEL } from "./foco";
import { nombresCortos } from "./nombres";
import { Panel } from "./Panel";
import { sumar } from "./vivo";

/** Un documento con solo estos selectores. */
function documento(...hay: string[]) {
  const focus = vi.fn();
  return { focus, doc: { querySelector: (s: string) => (hay.includes(s) ? { focus: (o: unknown) => focus(s, o) } : null) } as unknown as Document };
}

it("al cerrar vuelve a lo que abrio la ficha y, si ya no esta, al titulo del panel", () => {
  const boton = selectorBoton(marcaBoton(7, 1));
  const esta = documento(boton, TITULO_PANEL);
  expect(enfocar(alCerrar(boton), true, esta.doc)).toBe(true);
  expect(esta.focus.mock.calls.map((c) => c[0])).toEqual([boton]);
  const noEsta = documento(TITULO_PANEL, "header h1");
  enfocar(alCerrar(boton), true, noEsta.doc);
  expect(noEsta.focus.mock.calls.map((c) => c[0])).toEqual([TITULO_PANEL]);
});

it("sin panel, porque no hay recolector, va al titulo de la web", () => {
  const d = documento("header h1");
  enfocar(alCerrar(selectorPieza("agente")), true, d.doc);
  expect(d.focus.mock.calls.map((c) => c[0])).toEqual(["header h1"]);
  expect(enfocar(["nada"], true, documento().doc)).toBe(false);
});

it("con el raton o el dedo no desplaza la pagina", () => {
  const d = documento("a");
  enfocar(["a"], false, d.doc);
  enfocar(["a"], true, d.doc);
  expect(d.focus.mock.calls).toEqual([["a", { preventScroll: true, focusVisible: false }], ["a", {}]]);
  expect([conTeclado({ detail: 0 }), conTeclado({ detail: 1 })]).toEqual([true, false]);
});

it("cada boton de la lista tiene su marca, y el titulo del panel puede recibir el foco", () => {
  const vistos = sumar([], [evento({ destino: "memoria" }), evento({ destino: "memoria" })], AHORA);
  const vivo = { situacion: "en-vivo", cortadoDesde: null, vistos, resumen: resumen(), error: null, lectura: "bien" } as const;
  const html = renderToStaticMarkup(createElement(Panel, { vivo, mapa: MAPA, cortos: nombresCortos(MAPA.nodos), faltan: [], abrir: () => {}, ahora: new Date(AHORA) }));
  const marcas = [...html.matchAll(/data-abre="([^"]+)"/g)].map((m) => m[1]);
  expect(marcas).toHaveLength(4);
  expect(new Set(marcas).size).toBe(4);
  expect(html).toContain('<h2 id="titulo-panel" tabindex="-1">');
});
