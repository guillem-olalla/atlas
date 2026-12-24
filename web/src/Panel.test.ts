import { Children, createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AHORA, evento, gastoModelo, MAPA, resumen } from "./ejemplos";
import { Panel, Suceso } from "./Panel";
import { nombresCortos } from "./nombres";
import type { EnVivo } from "./useEnVivo";
import { sumar } from "./vivo";

const LARGO = "Agente de ejemplo (ordena las facturas del mes y avisa de las que no cuadran con el pedido)";
const props = { mapa: MAPA, cortos: nombresCortos(MAPA.nodos), abrir: () => {}, ahora: new Date(AHORA) };

function texto(vivo: Partial<EnVivo>, faltan: string[] = []): string {
  const entero: EnVivo = { situacion: "en-vivo", cortadoDesde: null, vistos: [], resumen: resumen(), error: null, lectura: "bien", ...vivo };
  const html = renderToStaticMarkup(createElement(Panel, { ...props, vivo: entero, faltan }));
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/ ([.,:;])/g, "$1");
}

describe("panel", () => {
  it("sin nada todavia, dice «sin datos» y no ensena ningun cero", () => {
    const t = texto({});
    expect(t).toContain("Todavía no hay actividad");
    expect(t).toContain("Ninguna llamada ha dicho qué regla la eligió");
    expect(t).toContain("sin datos");
    expect(t.replace("24 horas", "")).not.toMatch(/\d/);
  });

  it.each<[string, Partial<EnVivo>, string]>([
    ["si no se ha podido leer nunca", { resumen: null, lectura: "fallida", situacion: "cortado", error: "x" }, "Sin datos: no se ha podido leer la actividad."],
    ["si se leyo vacio y ahora ya no se puede leer", { lectura: "fallida", error: "x" }, "Sin datos: no se ha podido leer la actividad."],
    ["mientras llega la primera lectura", { resumen: null, lectura: "pendiente", situacion: "conectando" }, "Leyendo la actividad…"],
  ])("%s, no afirma que no haya pasado nada", (_, vivo, dice) => {
    const t = texto(vivo);
    expect(t.split(dice)).toHaveLength(3); // en lo que pasa y en las reglas
    for (const no of ["Todavía no", "Ninguna llamada"]) expect(t).not.toContain(no);
    expect(t).toContain("sin datos.");
    expect(t.replace("24 horas", "")).not.toMatch(/\d/);
  });

  it("si falla una lectura despues de otra buena, sigue ensenando lo que habia", () => {
    const r = resumen({ por_regla: [{ regla_router: "texto-corto", modelo: null, eventos: 22, ultimo: "" }] });
    const t = texto({ resumen: r, lectura: "fallida", error: "x", vistos: sumar([], [evento({ destino: "memoria" })], AHORA) });
    expect(t).toContain("Agente de ejemplo usa Memoria");
    expect(t).toContain("texto-corto sin datos 22");
    expect(t).not.toContain("no se ha podido leer la actividad");
  });

  it("el coste dice que es estimado, y cuantas llamadas no lo traen", () => {
    const r = resumen({
      coste_estimado: 0.43,
      sin_coste: 3,
      por_modelo: [gastoModelo({ modelo: "claude-a", coste_estimado: 0.43, sin_coste: 0, eventos: 14 }), gastoModelo({ modelo: "claude-b", eventos: 3, sin_coste: 3 })],
    });
    const t = texto({ resumen: r });
    expect(t).toContain("0,43 $. Es una estimación, no la factura; falta el coste de 3 llamadas.");
    expect(t).toMatch(/claude-b sin datos/);
    expect(t).toContain("tokens: sin datos de entrada, sin datos de salida");
  });

  it("un modelo sin coste no pinta barra, y la del mas caro va entera", () => {
    const r = resumen({ coste_estimado: 4, por_modelo: [gastoModelo({ modelo: "a", coste_estimado: 4 }), gastoModelo({ modelo: "b", coste_estimado: 1 }), gastoModelo({ modelo: "c" })] });
    const vivo: EnVivo = { situacion: "en-vivo", cortadoDesde: null, vistos: [], resumen: r, error: null, lectura: "bien" };
    const html = renderToStaticMarkup(createElement(Panel, { ...props, vivo, faltan: [] }));
    expect([...html.matchAll(/gasto-barra" style="width:([^"]+)"/g)].map((x) => x[1])).toEqual(["100%", "25%"]);
  });

  it("cuenta lo que pasa con el nombre de cada pieza, y con su id si no esta declarada", () => {
    const e = evento({ destino: "nueva", motor: "script", modelo: "claude-a", regla_router: "texto-corto", resultado: "error", latencia_ms: 900 });
    const t = texto({ vistos: sumar([], [e], AHORA) }, ["nueva"]);
    expect(t).toContain("Agente de ejemplo usa nueva: ha fallado");
    expect(t).toContain("Motor script Modelo claude-a Coste estimado sin datos");
    expect(t).toContain("Lo eligió la regla «texto-corto»");
    expect(t).toContain("Esta pieza tiene actividad y no está en el manifiesto");
  });

  it("un nombre largo sale corto, con el completo al pasar por encima, y al pulsarlo se abre la pieza", () => {
    const mapa = { ...MAPA, nodos: MAPA.nodos.map((n) => (n.id === "agente" ? { ...n, nombre: LARGO } : n)) };
    const abiertas: string[] = [];
    const s = Suceso({ evento: evento({ destino: "memoria" }), ahora: new Date(AHORA), cortos: nombresCortos(mapa.nodos), completo: (id) => mapa.nodos.find((n) => n.id === id)!.nombre, abrir: (id) => abiertas.push(id) });
    const html = renderToStaticMarkup(s);
    expect(html).toContain(`title="${LARGO}"`);
    expect(html.replace(/<[^>]+>/g, "")).toContain("Agente de ejemplo usa Memoria");
    expect(html.replace(/<[^>]+>/g, "")).not.toContain("facturas");
    const botones = (x: ReactNode): ReactElement<{ onClick: () => void }>[] =>
      Children.toArray(x).flatMap((h) => (!isValidElement<{ children?: ReactNode; onClick: () => void }>(h) ? [] : typeof h.type === "function" ? botones((h.type as (p: unknown) => ReactNode)(h.props)) : h.type === "button" ? [h] : botones(h.props.children)));
    botones(s).forEach((b) => b.props.onClick());
    expect(abiertas).toEqual(["agente", "memoria"]);
  });

  it("dice que regla eligio que modelo", () => {
    const t = texto({ resumen: resumen({ por_regla: [{ regla_router: "texto-corto", modelo: null, eventos: 22, ultimo: "" }] }) });
    expect(t).toContain("texto-corto sin datos 22");
  });

  it("con el flujo cortado lo dice, y sigue ensenando lo que habia", () => {
    const t = texto({ situacion: "cortado", cortadoDesde: new Date(AHORA), vistos: sumar([], [evento({ destino: "memoria" })], AHORA) });
    expect(t).toMatch(/Sin directo desde las \d+:\d+\. El mapa sigue funcionando/);
    expect(t).not.toContain("En directo");
    expect(t).toContain("Agente de ejemplo usa Memoria");
  });

  it("avisa de un registro roto, de un archivo de emisores roto y de lo que no ha entrado", () => {
    const r = resumen({ error_emisores: "linea 2", emisores: [{ emisor: "uno", rechazados: 2, frenados: 0, sin_guardar: 1 }, { emisor: "dos", rechazados: null, frenados: null, sin_guardar: null }] });
    const t = texto({ resumen: r, error: "disco lleno" });
    expect(t).toContain("El registro de actividad avisa: disco lleno.");
    expect(t).toContain("el archivo de emisores no se entiende (linea 2)");
    expect(t).toContain("2 con algo no permitido, 1 sin poder guardarse");
    expect(t).not.toContain("dos");
  });
});
