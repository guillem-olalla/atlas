import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AHORA, evento, MAPA, resumen } from "./ejemplos";
import { Ficha } from "./Ficha";
import type { Nodo } from "./modelo";
import { nombresCortos } from "./nombres";
import type { EnVivo } from "./useEnVivo";
import { conSinDeclarar, sumar } from "./vivo";

const nada = () => {};
const VIVO: EnVivo = { situacion: "en-vivo", cortadoDesde: null, vistos: [], resumen: resumen(), error: null, lectura: "bien" };

function html(extra: Partial<Nodo> = {}, vivo: EnVivo | null = VIVO): string {
  const nodo = { ...MAPA.nodos[0], ...extra };
  return renderToStaticMarkup(createElement(Ficha, { nodo, mapa: MAPA, vivo, cortos: nombresCortos(MAPA.nodos), ahora: new Date(AHORA), abrir: nada, cerrar: nada, anadir: nada, aislar: nada }));
}

describe("ficha", () => {
  it("ensena el cliente si la pieza lo tiene, y si no, no pone la fila", () => {
    expect(html({ cliente: "Cliente de ejemplo" })).toContain("<dt>cliente</dt><dd>Cliente de ejemplo</dd>");
    expect(html()).not.toContain("<dt>cliente</dt>");
    expect(html()).not.toContain("undefined");
  });

  it("el boton de cerrar se llama «Cerrar»", () => {
    expect(html()).toMatch(/<button class="cerrar" aria-label="Cerrar">×<\/button>/);
  });

  it("solo dice que no ha pasado nada si lo ha podido leer", () => {
    expect(html()).toContain("Sin datos: nada entre lo último que ha llegado.");
    const fallida = html({}, { ...VIVO, resumen: null, lectura: "fallida", error: "x" });
    expect(fallida).toContain("Sin datos: no se ha podido leer la actividad.");
    expect(fallida).not.toContain("nada entre lo último");
    expect(html({}, { ...VIVO, resumen: null, lectura: "pendiente" })).toContain("Leyendo la actividad…");
  });

  it("lo que ya habia llegado sigue saliendo aunque la ultima lectura falle", () => {
    const t = html({}, { ...VIVO, lectura: "fallida", vistos: sumar([], [evento({ destino: "memoria" })], AHORA) });
    expect(t).toContain("Memoria");
    expect(t).not.toContain("no se ha podido leer");
  });

  it("de una pieza sin declarar dice que no hay datos de sus llamadas, y por que", () => {
    const sinDeclarar = conSinDeclarar(MAPA, ["nueva"]).nodos.at(-1)!;
    expect(html(sinDeclarar)).toContain('<h3>Llamadas</h3><p class="vacio">Sin datos: la pieza no está en el manifiesto.</p>');
    expect(html(sinDeclarar)).toContain("<dt>fase</dt><dd>sin datos</dd>");
    expect(html()).not.toContain("no está en el manifiesto");
  });

  it("puede recibir el foco, y lo siguiente es «Cerrar»", () => {
    expect(html()).toMatch(/^<aside class="detalle" tabindex="-1" aria-labelledby="titulo-ficha"><button class="cerrar"/);
    expect(html()).toContain('<h2 id="titulo-ficha">');
  });

  it("sin recolector no habla de actividad", () => {
    expect(html({}, null)).not.toContain("ctividad");
    expect(html({}, null)).toContain("Aislar solo esta");
  });
});
