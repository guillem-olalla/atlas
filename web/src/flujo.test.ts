import type { Edge, Node } from "@xyflow/react";
import { createElement, useState } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, expect, it } from "vitest";
import { ALTO, ANCHO, disponer, type Disposicion } from "./disposicion";
import { AHORA, evento, MAPA } from "./ejemplos";
import { useFlujo } from "./flujo";
import { conSinDeclarar, luces, sumar, type Luces } from "./vivo";

const mapa = conSinDeclarar(MAPA, ["nueva"]);
const vista = { nodos: mapa.nodos, aristas: mapa.aristas };
const APAGADAS = luces([], AHORA);
const conEvento = (destino: string) => luces(sumar([], [evento({ destino })], AHORA), AHORA);
let disposicion: Disposicion;
beforeAll(async () => {
  disposicion = await disponer(mapa.capas, vista.nodos, vista.aristas);
});

interface Paso {
  elegido: string | null;
  luces: Luces;
}

/** Lo que devuelve useFlujo en cada paso, pintando siempre el mismo componente: React lo repite si cambia su estado. */
function pasos(...todos: Paso[]): { nodes: Node[]; edges: Edge[] }[] {
  const salida: { nodes: Node[]; edges: Edge[] }[] = [];
  function Prueba() {
    const [i, setI] = useState(0);
    salida[i] = useFlujo(vista, disposicion, todos[i].elegido, todos[i].luces);
    if (i + 1 < todos.length) setI(i + 1);
    return null;
  }
  renderToStaticMarkup(createElement(Prueba));
  return salida;
}

it("un evento cambia las conexiones y no rehace ni un nodo", () => {
  const [antes, durante, despues] = pasos({ elegido: null, luces: APAGADAS }, { elegido: null, luces: conEvento("memoria") }, { elegido: null, luces: APAGADAS });
  expect(durante.nodes).toBe(antes.nodes);
  expect(despues.nodes).toBe(antes.nodes);
  expect(durante.edges[0].className).toContain("arista-encendida");
  expect(antes.edges[0].className).not.toContain("arista-encendida");
});

it("todo nodo sale con sus medidas, tambien con una pieza elegida y las que faltan por declarar", () => {
  const [sin, con] = pasos({ elegido: null, luces: APAGADAS }, { elegido: "agente", luces: APAGADAS });
  expect(con.nodes).not.toBe(sin.nodes);
  for (const { nodes } of [sin, con]) {
    expect(nodes.map((n) => n.id).sort()).toEqual(["agente", "carril-codigo", "carril-sin-declarar", "memoria", "nueva"]);
    for (const n of nodes) {
      expect(n.measured, n.id).toEqual({ width: n.width, height: n.height });
      expect(n.width! > 0 && n.height! > 0, n.id).toBe(true);
      if (n.type === "pieza") expect([n.width, n.height]).toEqual([ANCHO, ALTO]);
    }
  }
});

it("las conexiones declaradas estan siempre, y la que no lo esta solo mientras luce", () => {
  const [quieto, encendida] = pasos({ elegido: null, luces: APAGADAS }, { elegido: "agente", luces: conEvento("nueva") });
  expect(quieto.edges.map((e) => e.id)).toEqual(["agente->memoria#0"]);
  expect(encendida.edges.map((e) => [e.id, e.label])).toEqual([["agente->memoria#0", "lee: HTTP"], ["sin-declarar:agente->nueva", undefined]]);
});
