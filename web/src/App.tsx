import { Background, Controls, Handle, MiniMap, NodeToolbar, Panel as Rincon, Position, ReactFlow, useReactFlow, useStore, useStoreApi, type Rect, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { ALTO, ANCHO, contorno, disponer, type Disposicion } from "./disposicion";
import {
  alternar,
  avisos,
  ESTADOS,
  filtrosIniciales,
  marcado,
  NOMBRE_ESTADO,
  nodosDeRepo,
  recuento,
  repos,
  SIN_CLIENTE,
  visibles,
  type Filtros,
  type Mapa,
  type Nodo,
} from "./modelo";
import { nombresCortos } from "./nombres";
import { Panel, Suceso } from "./Panel";
import { BAJO, crearSeguidor, hueco, LEGIBLE, puntas, rotulo, type Posiciones } from "./seguir";
import { useEnVivo } from "./useEnVivo";
import { CAPA_SIN_DECLARAR, claveArista, conexionesSinDeclarar, conSinDeclarar, costeSuelto, gasto, luces, sinDeclarar, type Luces } from "./vivo";

const REFRESCO_MS = 60_000;
const RELOJ_MS = 30_000;
const RELOJ_VIVO_MS = 5_000; // con el directo, «hace 12 s» tiene que moverse
const MEDIA_ETIQUETA = 125; // px: a menos de esto del borde, la etiqueta centrada se saldria del mapa
const ACERCARSE_MS = 900;
const APAGADAS: Luces = { piezas: new Map(), conexiones: new Map(), encendidos: [], apagado: null };

// Las piezas leen aqui si estan encendidas: asi un evento no rehace los nodos del mapa.
const ContextoLuces = createContext<{ luces: Luces; pos: Posiciones; cortos: Map<string, string> }>({ luces: APAGADAS, pos: new Map(), cortos: new Map() });

type DatosPieza = { nodo: Nodo; elegido: boolean };
type DatosCarril = { nombre: string; ancho: number; alto: number };

function Pieza({ data, positionAbsoluteX: x, positionAbsoluteY: y }: NodeProps<Node<DatosPieza>>) {
  const n = data.nodo;
  const evento = useContext(ContextoLuces).luces.piezas.get(n.id);
  // Quien usa el modelo dice con cual y cuanto; quien solo recibe la llamada se enciende y ya esta.
  const g = evento?.origen === n.id ? gasto(evento) : null;
  return (
    <div className={`pieza estado-${n.estado}${data.elegido ? " elegida" : ""}${evento ? " encendida" : ""}`} title={`${n.id}: ${NOMBRE_ESTADO[n.estado]}`}>
      {evento && <Etiqueta id={n.id} x={x} y={y} />}
      <Handle type="target" position={Position.Left} />
      <div className="pieza-nombre">{n.nombre}</div>
      <div className="pieza-meta">
        {g ? `${g.modelo} · ${costeSuelto(g.coste, "est.")}` : `${n.tipo} · ${n.fase} · ${NOMBRE_ESTADO[n.estado]}`}
        {!g && (n.marcas ?? []).includes("personal") ? " · personal" : ""}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

/**
 * El nombre a tamano fijo, porque NodeToolbar no cambia con el zoom. Lo lleva un solo evento a la vez: quien lo
 * hace, con su modelo y su coste, y la otra punta solo si el mapa esta tan lejos que no se lee.
 */
function Etiqueta({ id, x, y }: { id: string; x: number; y: number }) {
  const { luces: l, pos, cortos } = useContext(ContextoLuces);
  const evento = useStore(({ transform: [vx, vy, zoom], width, height }) => rotulo(l.encendidos, pos, { x: vx, y: vy, zoom }, { ancho: width, alto: height }));
  const lejos = useStore((s) => s.transform[2] < LEGIBLE);
  const alineada = useStore(({ transform: [tx, , zoom], width }) => {
    const centro = (x + ANCHO / 2) * zoom + tx;
    return centro < MEDIA_ETIQUETA ? "start" : centro > width - MEDIA_ETIQUETA ? "end" : "center";
  });
  const bajo = useStore((s) => s.height < BAJO);
  const hayArriba = useStore(({ transform: [, ty, zoom], width, height }) => y * zoom + ty >= hueco({ ancho: width, alto: height }) - 1);
  const hayAbajo = useStore(({ transform: [, ty, zoom], width, height }) => (y + ALTO) * zoom + ty + hueco({ ancho: width, alto: height }) <= height + 1);
  const autor = evento?.origen === id;
  const otra = evento && pos.get(autor ? (evento.destino ?? "") : evento.origen);
  // Cada una se aparta de la otra punta, para no taparla.
  const prefiereArriba = autor ? !(otra && otra.y < y) : Boolean(otra && otra.y > y);
  const arriba = prefiereArriba ? hayArriba || !hayAbajo : hayArriba && !hayAbajo;
  const g = evento && autor && !bajo ? gasto(evento) : null;
  return (
    <NodeToolbar isVisible={autor || (evento?.destino === id && lejos)} position={arriba ? Position.Top : Position.Bottom} align={alineada} offset={6} className="etiqueta">
      <strong>{cortos.get(id) ?? id}</strong>
      {g && (
        <>
          <span>
            {g.modelo} con {g.motor}
          </span>
          <span>{costeSuelto(g.coste)}</span>
        </>
      )}
    </NodeToolbar>
  );
}

interface Seguimiento {
  grupos: string[][];
  pos: Posiciones;
  todo: Rect | null; // el mapa entero
  activo: boolean;
  reanudado: number;
  ultimo: string[];
}

/** Mueve el mapa hacia lo que se enciende. Las reglas, en seguir.ts. */
function Seguir({ grupos, pos, todo, activo, reanudado, ultimo }: Seguimiento) {
  const { getViewport, setViewport, fitBounds } = useReactFlow();
  const almacen = useStoreApi();
  const ancho = useStore((s) => s.width);
  const alto = useStore((s) => s.height);
  const [seguidor] = useState(() =>
    crearSeguidor({
      vista: getViewport,
      lienzo: () => ({ ancho: almacen.getState().width, alto: almacen.getState().height }),
      mover: (v) => void setViewport(v, { duration: quieto() ? 0 : ACERCARSE_MS }),
    }),
  );
  useEffect(() => seguidor.cerrar, [seguidor]);
  // Hasta que pasa algo se ve el mapa entero, tambien si le sale la columna de lo que falta por declarar. No sirve
  // el fitView de React Flow: llega tarde y desharia el primer acercamiento.
  useEffect(() => {
    if (todo && ancho > 0 && activo && !seguidor.haMovido()) void fitBounds(todo);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [todo, ancho, alto]);
  useEffect(() => {
    if (ancho > 0) seguidor.actualizar(grupos, pos, activo);
  }, [seguidor, grupos, pos, activo, ancho, alto]);
  useEffect(() => {
    if (reanudado > 0) seguidor.reanudar(ultimo);
    // Solo al pulsar el boton.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reanudado]);
  return null;
}

const quieto = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Deja el zoom en --zoom, para que el halo de una pieza encendida mida lo mismo con el mapa lejos o cerca. */
function Zoom() {
  const zoom = useStore((s) => s.transform[2]);
  const lienzo = useStore((s) => s.domNode);
  useEffect(() => lienzo?.style.setProperty("--zoom", String(zoom)), [lienzo, zoom]);
  return null;
}

function CarrilVista({ data }: NodeProps<Node<DatosCarril>>) {
  return (
    <div className="carril" style={{ width: data.ancho, height: data.alto }}>
      <div className="carril-nombre">{data.nombre}</div>
    </div>
  );
}

const tiposNodo = { pieza: Pieza, carril: CarrilVista };

function Casillas({ titulo, valores, nombres, seleccion, cambiar }: {
  titulo: string;
  valores: string[];
  nombres?: Record<string, string>;
  seleccion: Set<string>;
  cambiar: (s: Set<string>) => void;
}) {
  return (
    <fieldset>
      <legend>{titulo}</legend>
      {valores.map((v) => (
        <label key={v}>
          <input type="checkbox" checked={marcado(seleccion, v)} onChange={() => cambiar(alternar(seleccion, v, valores))} />
          {nombres?.[v] ?? v}
        </label>
      ))}
    </fieldset>
  );
}

export function App() {
  const [leido, setLeido] = useState<Mapa | null>(null);
  const [verFiltros, setVerFiltros] = useState(false);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [filtros, setFiltros] = useState<Filtros | null>(null);
  const [elegido, setElegido] = useState<string | null>(null);
  const [ahora, setAhora] = useState(() => new Date());
  const [disposicion, setDisposicion] = useState<(Disposicion & { clave: string }) | null>(null);
  const [siguiendo, setSiguiendo] = useState(true);
  const [reanudado, setReanudado] = useState(0);

  useEffect(() => {
    let vivo = true;
    async function cargar() {
      try {
        const r = await fetch("/api/mapa", { cache: "no-store" });
        const datos = await r.json();
        if (!r.ok) throw new Error(datos.error ?? `HTTP ${r.status}`);
        if (!vivo) return;
        setLeido(datos as Mapa);
        setErrorCarga(null);
        setFiltros((f) => f ?? filtrosIniciales((datos as Mapa).fases));
      } catch (e) {
        if (vivo) setErrorCarga(e instanceof Error ? e.message : String(e));
      }
    }
    cargar();
    const t1 = setInterval(cargar, REFRESCO_MS);
    return () => {
      vivo = false;
      clearInterval(t1);
    };
  }, []);

  const enVivo = useEnVivo(leido?.en_vivo === true);
  const hayVivo = enVivo !== null;
  const vistos = enVivo?.vistos;
  const encendidas = useMemo(() => (vistos ? luces(vistos, Math.max(ahora.getTime(), vistos[0]?.luz ?? 0)) : APAGADAS), [vistos, ahora]);
  // Una cadena, para que el mapa solo se rehaga cuando cambia la lista y no con cada evento.
  const claveFaltan = leido && enVivo ? sinDeclarar(leido, enVivo.resumen, enVivo.vistos).join(",") : "";
  const faltan = useMemo(() => (claveFaltan ? claveFaltan.split(",") : []), [claveFaltan]);
  const mapa = useMemo(() => leido && conSinDeclarar(leido, faltan), [leido, faltan]);

  useEffect(() => {
    const t = setInterval(() => setAhora(new Date()), hayVivo ? RELOJ_VIVO_MS : RELOJ_MS);
    return () => clearInterval(t);
  }, [hayVivo]);

  useEffect(() => {
    if (encendidas.apagado === null) return;
    const t = setTimeout(() => setAhora(new Date()), Math.max(0, encendidas.apagado - Date.now()) + 20);
    return () => clearTimeout(t);
  }, [encendidas]);

  const vista = useMemo(() => (mapa && filtros ? visibles(mapa, filtros) : null), [mapa, filtros]);
  const claveVista = vista ? vista.nodos.map((n) => n.id).join(",") + "|" + vista.aristas.length : "";
  // Lo que ha elegido ver la persona: una pieza nueva sin declarar no lo cambia, asi que no reinicia el mapa.
  const claveFiltros = vista ? vista.nodos.flatMap((n) => (n.capa === CAPA_SIN_DECLARAR ? [] : [n.id])).join(",") : "";

  useEffect(() => {
    if (!mapa || !vista) return;
    let vivo = true;
    disponer(mapa.capas, vista.nodos, vista.aristas).then((d) => vivo && setDisposicion({ ...d, clave: claveFiltros }));
    return () => {
      vivo = false;
    };
    // Solo se recoloca cuando cambia lo que se ve, no en cada refresco de estados.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [claveVista]);

  const pos: Posiciones = useMemo(() => new Map((disposicion?.posiciones ?? []).map((p) => [p.id, p])), [disposicion]);
  const todo = useMemo(() => contorno(disposicion?.carriles ?? []), [disposicion]);
  const cortos = useMemo(() => nombresCortos(mapa?.nodos ?? []), [mapa]);
  const enciende = useMemo(() => ({ luces: encendidas, pos, cortos }), [encendidas, pos, cortos]);
  const grupos = useMemo(() => encendidas.encendidos.map(puntas), [encendidas]);

  const flujo = useMemo(() => {
    if (!vista || !disposicion) return { nodes: [] as Node[], edges: [] as Edge[] };
    const porId = new Map(vista.nodos.map((n) => [n.id, n]));
    const carriles: Node[] = disposicion.carriles.map((c) => ({
      id: `carril-${c.capa.id}`,
      type: "carril",
      position: { x: c.x, y: c.y },
      data: { nombre: `${c.capa.orden}. ${c.capa.nombre}`, ancho: c.ancho, alto: c.alto },
      selectable: false,
      draggable: false,
      zIndex: -1,
    }));
    const piezas: Node[] = disposicion.posiciones
      .filter((p) => porId.has(p.id))
      .map((p) => ({
        id: p.id,
        type: "pieza",
        position: { x: p.x, y: p.y },
        data: { nodo: porId.get(p.id)!, elegido: p.id === elegido },
        width: ANCHO,
        height: ALTO,
      }));
    const declaradas: Edge[] = vista.aristas.map((a, i) => ({
      id: `${a.de}->${a.a}#${i}`,
      source: a.de,
      target: a.a,
      label: elegido && (a.de === elegido || a.a === elegido) ? `${a.tipo}: ${a.protocolo}` : undefined,
      className: `arista-${a.tipo}${elegido && (a.de === elegido || a.a === elegido) ? " arista-elegida" : ""}${encendidas.conexiones.has(claveArista(a.de, a.a)) ? " arista-encendida" : ""}`,
    }));
    const ajenas: Edge[] = conexionesSinDeclarar(vista.aristas, new Set(porId.keys()), encendidas).map((e) => ({
      id: `sin-declarar:${claveArista(e.origen, e.destino!)}`,
      source: e.origen,
      target: e.destino!,
      className: "arista-encendida arista-sin-declarar",
    }));
    return { nodes: [...carriles, ...piezas], edges: [...declaradas, ...ajenas] };
  }, [vista, disposicion, elegido, encendidas]);

  if (!mapa || !filtros || !vista) {
    return <div className="cargando">{errorCarga ? `No se pudo cargar el mapa: ${errorCarga}` : "Cargando el mapa…"}</div>;
  }

  const lista = avisos(mapa, ahora, errorCarga);
  const cuenta = recuento(vista.nodos);
  const sucesosElegido = (vistos ?? []).filter(({ evento: e }) => e.origen === elegido || e.destino === elegido).slice(0, 5);
  const nombreCompleto = (id: string) => mapa.nodos.find((n) => n.id === id)?.nombre ?? id;
  const soltar = () => setSiguiendo(false);
  const nodoElegido = mapa.nodos.find((n) => n.id === elegido) ?? null;
  const tipos = [...new Set(mapa.nodos.map((n) => n.tipo))].sort();
  const clientes = [...new Set(mapa.nodos.map((n) => n.cliente ?? SIN_CLIENTE))].sort();
  const nombresClientes = { [SIN_CLIENTE]: "sin cliente" };
  const poner = (cambio: Partial<Filtros>) => setFiltros({ ...filtros, ...cambio });

  return (
    <div className={hayVivo ? "app con-directo" : "app"}>
      <header>
        <h1>Atlas</h1>
        {hayVivo && (
          <button className="abrir-filtros" aria-expanded={verFiltros} onClick={() => setVerFiltros(!verFiltros)}>
            {verFiltros ? "Ver el mapa" : "Filtrar"}
          </button>
        )}
        <span className="cuenta">
          {vista.nodos.length} de {mapa.nodos.length} piezas ·{" "}
          {ESTADOS.filter((e) => cuenta[e] > 0).map((e) => (
            <span key={e} className={`chip estado-${e}`}>
              {NOMBRE_ESTADO[e]} {cuenta[e]}
            </span>
          ))}
        </span>
        <span className="sello">
          Manifiesto v{mapa.version} del {mapa.actualizado} · datos de {new Date(mapa.generado_en).toLocaleString("es-ES")}
        </span>
      </header>
      {lista.length > 0 && (
        <div className="avisos" role="alert">
          {lista.map((a) => (
            <div key={a.tipo} className={`aviso aviso-${a.tipo}`}>
              {a.texto}
            </div>
          ))}
        </div>
      )}
      <main>
        <aside className={verFiltros ? "filtros abiertos" : "filtros"}>
          <label>
            Fase hasta{" "}
            <select value={filtros.faseMax} onChange={(e) => poner({ faseMax: e.target.value })}>
              {mapa.fases.map((f) => (
                <option key={f}>{f}</option>
              ))}
            </select>
          </label>
          <Casillas
            titulo="Capas"
            valores={mapa.capas.map((c) => c.id)}
            nombres={Object.fromEntries(mapa.capas.map((c) => [c.id, c.nombre]))}
            seleccion={filtros.capas}
            cambiar={(s) => poner({ capas: s })}
          />
          <Casillas titulo="Estado" valores={ESTADOS} nombres={NOMBRE_ESTADO} seleccion={filtros.estados} cambiar={(s) => poner({ estados: s })} />
          <Casillas titulo="Tipo (agente, servicio…)" valores={tipos} seleccion={filtros.tipos} cambiar={(s) => poner({ tipos: s })} />
          <Casillas titulo="Cliente" valores={clientes} nombres={nombresClientes} seleccion={filtros.clientes} cambiar={(s) => poner({ clientes: s })} />
          <fieldset>
            <legend>Marca personal</legend>
            {(["todos", "solo", "sin"] as const).map((v) => (
              <label key={v}>
                <input type="radio" name="personal" checked={filtros.personal === v} onChange={() => poner({ personal: v })} />
                {{ todos: "todas las piezas", solo: "solo personales", sin: "sin personales" }[v]}
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend>Aislar</legend>
            <label>
              Proyecto{" "}
              <select value="" onChange={(e) => e.target.value && poner({ aislar: nodosDeRepo(mapa.nodos, e.target.value) })}>
                <option value="">elige un repo…</option>
                {repos(mapa.nodos).map((r) => (
                  <option key={r} value={r}>
                    {r.split("/")[1]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Vecinos a{" "}
              <input type="number" min={0} max={6} value={filtros.saltos} onChange={(e) => poner({ saltos: Math.max(0, Number(e.target.value) || 0) })} />{" "}
              saltos
            </label>
            {filtros.aislar.size > 0 && (
              <>
                <div className="aislados">{[...filtros.aislar].sort().join(", ")}</div>
                <button onClick={() => poner({ aislar: new Set() })}>Quitar aislamiento</button>
              </>
            )}
          </fieldset>
          <button onClick={() => setFiltros(filtrosIniciales(mapa.fases))}>Quitar todos los filtros</button>
        </aside>
        <section
          className="lienzo"
          // Los botones de zoom, el mapa pequeno y el tabulador mueven el mapa sin avisar en onMove.
          onClickCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__controls") && soltar() : undefined}
          onPointerDownCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__minimap") && soltar() : undefined}
          onWheelCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__minimap") && soltar() : undefined}
          onFocusCapture={hayVivo ? (e) => (e.target as Element).matches(".react-flow__node:focus-visible") && soltar() : undefined}
        >
          <ContextoLuces.Provider value={enciende}>
            <ReactFlow
              // En directo aparecen columnas y encuadra Seguir. Sin el, como siempre.
              key={hayVivo ? disposicion?.clave : claveVista}
              nodes={flujo.nodes}
              edges={flujo.edges}
              nodeTypes={tiposNodo}
              nodesDraggable={false}
              nodesConnectable={false}
              fitView={!hayVivo}
              minZoom={0.05}
              onNodeClick={(_, n) => n.type === "pieza" && setElegido(n.id)}
              onPaneClick={() => setElegido(null)}
              // Los movimientos de Seguir llegan sin evento; los de la persona, con el suyo.
              onMove={hayVivo ? (e) => e && soltar() : undefined}
            >
              <Background />
              {hayVivo && (
                <>
                  <Zoom />
                  <Seguir grupos={grupos} pos={pos} todo={todo} activo={siguiendo && elegido === null} reanudado={reanudado} ultimo={vistos?.[0] ? puntas(vistos[0].evento) : []} />
                  {!siguiendo && (
                    <Rincon position="bottom-center">
                      <button
                        className="seguir"
                        onClick={() => {
                          setSiguiendo(true);
                          setElegido(null);
                          setReanudado(reanudado + 1);
                        }}
                      >
                        Seguir la actividad
                      </button>
                    </Rincon>
                  )}
                </>
              )}
              <Controls showInteractive={false} />
              <MiniMap pannable zoomable nodeClassName={(n) => (n.type === "pieza" ? `mini-${(n.data as DatosPieza).nodo.estado}` : "mini-carril")} />
            </ReactFlow>
          </ContextoLuces.Provider>
        </section>
        {nodoElegido && (
          <aside className="detalle">
            <button className="cerrar" onClick={() => setElegido(null)}>
              ×
            </button>
            <h2>{nodoElegido.nombre}</h2>
            <p className={`chip estado-${nodoElegido.estado}`}>{NOMBRE_ESTADO[nodoElegido.estado]}</p>
            <dl>
              {(["id", "capa", "tipo", "fase", "riesgo", "ejecuta", "identidad", "donde", "dueno"] as const).map((k) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <dd>{String(nodoElegido[k])}</dd>
                </div>
              ))}
              {nodoElegido.issue_url && (
                <div>
                  <dt>issue</dt>
                  <dd>
                    <a href={nodoElegido.issue_url} target="_blank" rel="noreferrer">
                      #{nodoElegido.issue}
                    </a>
                  </dd>
                </div>
              )}
              {(nodoElegido.mejoras ?? []).length > 0 && (
                <div>
                  <dt>mejoras</dt>
                  <dd>{nodoElegido.mejoras!.map((x) => `#${x}`).join(", ")}</dd>
                </div>
              )}
              {nodoElegido.enlaces?.repo && (
                <div>
                  <dt>repo</dt>
                  <dd>{nodoElegido.enlaces.repo}</dd>
                </div>
              )}
              {(nodoElegido.cubre ?? []).length > 0 && (
                <div>
                  <dt>cubre</dt>
                  <dd>
                    {nodoElegido.cubre!.map((c) => (
                      <div key={c}>{c}</div>
                    ))}
                  </dd>
                </div>
              )}
            </dl>
            <h3>Llamadas</h3>
            <ul className="llamadas">
              {mapa.aristas
                .filter((a) => a.de === nodoElegido.id || a.a === nodoElegido.id)
                .map((a, i) => {
                  const otro = a.de === nodoElegido.id ? a.a : a.de;
                  return (
                    <li key={i}>
                      {a.de === nodoElegido.id ? "→" : "←"} <button onClick={() => setElegido(otro)}>{otro}</button> ({a.tipo}: {a.protocolo})
                    </li>
                  );
                })}
            </ul>
            {hayVivo && (
              <>
                <h3>Actividad reciente</h3>
                {sucesosElegido.length === 0 ? (
                  <p className="vacio">Sin datos: nada entre lo último que ha llegado.</p>
                ) : (
                  <ol className="sucesos">
                    {sucesosElegido.map(({ evento }) => (
                      <Suceso key={evento.id} evento={evento} cortos={cortos} completo={nombreCompleto} abrir={setElegido} ahora={ahora} />
                    ))}
                  </ol>
                )}
              </>
            )}
            <button onClick={() => poner({ aislar: new Set([...filtros.aislar, nodoElegido.id]) })}>Añadir al aislamiento</button>{" "}
            <button onClick={() => poner({ aislar: new Set([nodoElegido.id]) })}>Aislar solo esta</button>
          </aside>
        )}
        {enVivo && !nodoElegido && <Panel vivo={enVivo} mapa={mapa} cortos={cortos} faltan={faltan} abrir={setElegido} ahora={ahora} />}
      </main>
    </div>
  );
}
