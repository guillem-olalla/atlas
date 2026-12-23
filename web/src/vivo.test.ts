import { describe, expect, it } from "vitest";
import { AHORA, evento, MAPA, resumen } from "./ejemplos";
import { filtrosIniciales, visibles } from "./modelo";
import {
  cantidad,
  conexionesSinDeclarar,
  conSinDeclarar,
  costeSuelto,
  dolares,
  duracion,
  DURA_LUZ_MS,
  final,
  frase,
  gasto,
  haceCuanto,
  luces,
  MAX_VISTOS,
  sinDeclarar,
  sumar,
} from "./vivo";

const NBSP = /\s/g;
const limpio = (s: string) => s.replace(NBSP, " ");

describe("sumar", () => {
  it("no repite un evento que ya estaba, venga del resumen o del flujo", () => {
    const a = evento();
    const b = evento();
    const uno = sumar([], [a, a], AHORA);
    expect(uno).toHaveLength(1);
    expect(sumar(uno, [a], AHORA + 5)).toBe(uno);
    expect(sumar(uno, [a, b], AHORA).map((v) => v.evento.id)).toEqual([b.id, a.id]);
  });

  it("guarda los mas nuevos y no crece sin fin", () => {
    const muchos = Array.from({ length: MAX_VISTOS + 20 }, () => evento());
    const r = sumar([], muchos, AHORA);
    expect(r).toHaveLength(MAX_VISTOS);
    expect(r[0].evento.id).toBe(muchos.at(-1)!.id);
  });

  it("lo atrasado se apunta, pero no se enciende como si pasara ahora", () => {
    const viejo = evento({ ts: new Date(AHORA - 121_000).toISOString() });
    const vistos = sumar([], [viejo], AHORA);
    expect(vistos).toHaveLength(1);
    expect(luces(vistos, AHORA).piezas.size).toBe(0);
  });
});

describe("luces", () => {
  it("enciende la pieza, la otra punta y la conexion, y se apagan solas", () => {
    const e = evento({ destino: "memoria" });
    const vistos = sumar([], [e], AHORA);
    const l = luces(vistos, AHORA + DURA_LUZ_MS - 1);
    expect([...l.piezas.keys()]).toEqual(["agente", "memoria"]);
    expect([...l.conexiones.keys()]).toEqual(["agente->memoria"]);
    expect(l.apagado).toBe(AHORA + DURA_LUZ_MS);
    const despues = luces(vistos, AHORA + DURA_LUZ_MS);
    expect([despues.piezas.size, despues.conexiones.size, despues.encendidos.length, despues.apagado]).toEqual([0, 0, 0, null]);
  });

  it("manda lo ultimo de cada pieza, y lo encendido va de lo mas nuevo a lo mas viejo", () => {
    const antes = evento({ modelo: "claude-a" });
    const luego = evento({ modelo: "claude-b" });
    const otra = evento({ origen: "memoria" });
    const l = luces(sumar([], [antes, luego, otra], AHORA), AHORA);
    expect(l.piezas.get("agente")).toEqual(luego);
    expect(l.encendidos).toEqual([otra, luego, antes]);
  });

  it("vuelve a pintar cuando se apaga la primera, no la ultima", () => {
    const vistos = sumar(sumar([], [evento()], AHORA), [evento({ origen: "memoria" })], AHORA + 3000);
    expect(luces(vistos, AHORA + 3000).apagado).toBe(AHORA + DURA_LUZ_MS);
  });
});

describe("piezas sin declarar", () => {
  const vistos = sumar([], [evento({ origen: "nueva", destino: "agente" }), evento({ destino: "otra-nueva" })], AHORA);

  it("salen de lo que llega y del resumen, sin repetir", () => {
    const r = resumen({ piezas: [{ id: "vieja", eventos: 1, ultimo: "", declarada: false }, { id: "nueva", eventos: 1, ultimo: "", declarada: false }] });
    expect(sinDeclarar(MAPA, r, vistos)).toEqual(["nueva", "otra-nueva", "vieja"]);
    expect(sinDeclarar(MAPA, null, [])).toEqual([]);
  });

  it("se ven en el mapa en su propia columna, tambien con el filtro de fase mas corto", () => {
    const m = conSinDeclarar(MAPA, ["nueva"]);
    expect(m.capas.at(-1)).toEqual({ id: "sin-declarar", orden: 4, nombre: "Faltan por declarar" });
    const v = visibles(m, { ...filtrosIniciales(m.fases), faseMax: "F0" });
    expect(v.nodos.map((n) => n.id)).toContain("nueva");
    expect(MAPA.nodos).toHaveLength(2); // el mapa leido no se toca
  });

  it("sin ninguna, el mapa es el mismo objeto", () => {
    expect(conSinDeclarar(MAPA, [])).toBe(MAPA);
  });

  it("una conexion que no esta en el manifiesto se dibuja; una declarada o con una punta oculta, no", () => {
    const l = luces(sumar(vistos, [evento({ destino: "memoria" })], AHORA), AHORA);
    const claves = (visibles: string[]) => conexionesSinDeclarar(MAPA.aristas, new Set(visibles), l).map((e) => `${e.origen}->${e.destino}`);
    expect(claves(["agente", "memoria", "nueva", "otra-nueva"]).sort()).toEqual(["agente->otra-nueva", "nueva->agente"]);
    expect(claves(["agente", "memoria", "nueva"])).toEqual(["nueva->agente"]);
  });
});

describe("en palabras", () => {
  it("lo que no se sabe es «sin datos», y un cero de verdad es un cero", () => {
    expect(dolares(null)).toBe("sin datos");
    expect(dolares(undefined)).toBe("sin datos");
    expect(limpio(dolares(0))).toBe("0 $");
    expect(cantidad(null)).toBe("sin datos");
    expect(cantidad(0)).toBe("0");
  });

  it("un coste muy pequeno no parece cero", () => {
    expect(limpio(dolares(0.000042))).toBe("0,000042 $");
    expect(limpio(dolares(0.0021))).toBe("0,0021 $");
    expect(limpio(dolares(0.031))).toBe("0,031 $");
    expect(limpio(dolares(0.5))).toBe("0,50 $");
    expect(limpio(dolares(12.345))).toMatch(/^12,3[45] \$$/);
  });

  it("si el evento no habla de un modelo no se inventa nada, y si falta algo lo dice", () => {
    expect(gasto(evento())).toBeNull();
    expect(gasto(evento({ modelo: "claude-a" }))).toEqual({ motor: "sin datos", modelo: "claude-a", coste: "sin datos" });
    expect(limpio(gasto(evento({ coste_estimado: 0 }))!.coste)).toBe("0 $");
  });

  it("en el mapa el coste va sin titulo, y se entiende solo", () => {
    expect(limpio(costeSuelto(dolares(0.012)))).toBe("0,012 $ estimado");
    expect(limpio(costeSuelto(dolares(0.012), "est."))).toBe("0,012 $ est.");
    expect(costeSuelto(dolares(undefined))).toBe("coste sin datos");
  });

  it("cuenta el tiempo", () => {
    const hace = (s: number) => haceCuanto(new Date(AHORA - s * 1000).toISOString(), AHORA);
    expect([hace(2), hace(30), hace(90), hace(7200), hace(200_000)]).toEqual(["ahora", "hace 30 s", "hace 1 min", "hace 2 h", "hace 2 d"]);
    expect(hace(-60)).toBe("ahora"); // el reloj del servidor va adelantado
    expect(haceCuanto("no es una fecha", AHORA)).toBe("sin datos");
    expect([duracion(140), duracion(5200), duracion(120_000)]).toEqual(["140 ms", "5,2 s", "2 min"]);
    expect([cantidad(999), cantidad(8200), cantidad(115_000), cantidad(2_500_000)]).toEqual(["999", "8,2 mil", "115 mil", "2,5 M"]);
  });

  it("cada tipo de evento tiene su frase", () => {
    const di = (e: Parameters<typeof evento>[0]) => frase(evento(e), (id) => (id === "agente" ? "Agente" : id));
    expect(di({ destino: "memoria" })).toBe("Agente usa memoria");
    expect(di({ tipo: "modelo" })).toBe("Agente pregunta a un modelo");
    expect(di({ tipo: "modelo", destino: "pasarela" })).toBe("Agente pregunta a un modelo a través de pasarela");
    expect(di({ tipo: "sesion-inicio", issue: 7 })).toBe("Agente empieza a trabajar en la tarea #7");
    expect(di({ tipo: "sesion-fin" })).toBe("Agente termina");
    expect(di({ tipo: "reclamacion", issue: 7 })).toBe("Agente se queda con la tarea #7");
    expect(di({ tipo: "despliegue", despliegue: "tienda@1a2b3c4", destino: "web" })).toBe("Agente pone en marcha tienda (versión 1a2b3c4) en web");
    expect(di({ tipo: "github", pr: 5 })).toBe("Agente se mueve en GitHub, en el PR #5");
    expect(di({ tipo: "uno-que-aun-no-existe", destino: "memoria" })).toBe("Agente y memoria");
  });

  it("solo dice como acabo si no fue bien", () => {
    expect(final(evento())).toBeNull();
    expect(final(evento({ resultado: "ok" }))).toBeNull();
    expect(final(evento({ resultado: "error" }))).toBe("ha fallado");
  });
});
