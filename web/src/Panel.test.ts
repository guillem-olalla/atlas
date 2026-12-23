import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AHORA, evento, gastoModelo, MAPA, resumen } from "./ejemplos";
import { Panel } from "./Panel";
import type { EnVivo } from "./useEnVivo";
import { sumar } from "./vivo";

function texto(vivo: Partial<EnVivo>, faltan: string[] = []): string {
  const entero: EnVivo = { situacion: "en-vivo", cortadoDesde: null, vistos: [], resumen: resumen(), error: null, ...vivo };
  const html = renderToStaticMarkup(createElement(Panel, { vivo: entero, mapa: MAPA, faltan, ahora: new Date(AHORA) }));
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/ ([.,:;])/g, "$1");
}

describe("panel", () => {
  it("sin nada todavia, dice «sin datos» y no ensena ningun cero", () => {
    for (const r of [resumen(), null]) {
      const t = texto({ resumen: r });
      expect(t).toContain("Todavía no hay actividad");
      expect(t).toContain("sin datos");
      expect(t.replace("24 horas", "")).not.toMatch(/\d/);
    }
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
    const vivo: EnVivo = { situacion: "en-vivo", cortadoDesde: null, vistos: [], resumen: r, error: null };
    const html = renderToStaticMarkup(createElement(Panel, { vivo, mapa: MAPA, faltan: [], ahora: new Date(AHORA) }));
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
