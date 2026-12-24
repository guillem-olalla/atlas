// Lo que se le da a React Flow: los nodos (piezas y recuadros de las capas) y las conexiones.
//
// Van por separado porque cambian a ritmos distintos. Un evento solo enciende conexiones: si rehiciera los nodos,
// React Flow los daria por nuevos y, sin `measured`, olvidaria donde empieza y acaba cada conexion. Hasta volver a
// medirlos no pinta ni conexiones ni recuadros, y con eventos llegando el mapa se queda a ratos sin ellos.
// Por eso cada nodo lleva ademas sus medidas, que aqui se saben de antemano.
import type { Edge, Node } from "@xyflow/react";
import { useMemo } from "react";
import { ALTO, ANCHO, type Disposicion } from "./disposicion";
import type { Arista, Nodo } from "./modelo";
import { claveArista, conexionesSinDeclarar, type Luces } from "./vivo";

export type DatosPieza = { nodo: Nodo; elegido: boolean };
export type DatosCarril = { nombre: string; ancho: number; alto: number };

export interface Vista {
  nodos: Nodo[];
  aristas: Arista[];
}

export function nodosDelMapa(vista: Vista, disposicion: Disposicion, elegido: string | null): Node[] {
  const porId = new Map(vista.nodos.map((n) => [n.id, n]));
  const carriles: Node<DatosCarril>[] = disposicion.carriles.map((c) => ({
    id: `carril-${c.capa.id}`,
    type: "carril",
    position: { x: c.x, y: c.y },
    data: { nombre: `${c.capa.orden}. ${c.capa.nombre}`, ancho: c.ancho, alto: c.alto },
    selectable: false,
    draggable: false,
    zIndex: -1,
    width: c.ancho,
    height: c.alto,
    measured: { width: c.ancho, height: c.alto },
  }));
  const piezas: Node<DatosPieza>[] = disposicion.posiciones
    .filter((p) => porId.has(p.id))
    .map((p) => ({
      id: p.id,
      type: "pieza",
      position: { x: p.x, y: p.y },
      data: { nodo: porId.get(p.id)!, elegido: p.id === elegido },
      width: ANCHO,
      height: ALTO,
      measured: { width: ANCHO, height: ALTO },
    }));
  return [...carriles, ...piezas];
}

export function conexionesDelMapa(vista: Vista, elegido: string | null, encendidas: Luces): Edge[] {
  const declaradas: Edge[] = vista.aristas.map((a, i) => {
    const suya = elegido !== null && (a.de === elegido || a.a === elegido);
    return {
      id: `${a.de}->${a.a}#${i}`,
      source: a.de,
      target: a.a,
      label: suya ? `${a.tipo}: ${a.protocolo}` : undefined,
      className: `arista-${a.tipo}${suya ? " arista-elegida" : ""}${encendidas.conexiones.has(claveArista(a.de, a.a)) ? " arista-encendida" : ""}`,
    };
  });
  const ajenas: Edge[] = conexionesSinDeclarar(vista.aristas, new Set(vista.nodos.map((n) => n.id)), encendidas).map((e) => ({
    id: `sin-declarar:${claveArista(e.origen, e.destino!)}`,
    source: e.origen,
    target: e.destino!,
    className: "arista-encendida arista-sin-declarar",
  }));
  return [...declaradas, ...ajenas];
}

/** Los nodos solo se rehacen si cambia lo que se ve, su sitio o la pieza elegida; nunca por un evento. */
export function useFlujo(vista: Vista | null, disposicion: Disposicion | null, elegido: string | null, encendidas: Luces): { nodes: Node[]; edges: Edge[] } {
  const nodes = useMemo(() => (vista && disposicion ? nodosDelMapa(vista, disposicion, elegido) : []), [vista, disposicion, elegido]);
  const edges = useMemo(() => (vista && disposicion ? conexionesDelMapa(vista, elegido, encendidas) : []), [vista, disposicion, elegido, encendidas]);
  return { nodes, edges };
}
