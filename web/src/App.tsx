import { Background, Controls, Handle, MiniMap, NodeToolbar, Panel as Rincon, Position, ReactFlow, useReactFlow, useStore, useStoreApi, type Rect, type Node, type NodeProps } from "@xyflow/react";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { crearCargador, type Cargador, type Fallo } from "./carga";
import { ALTO, ANCHO, contorno, disponer, type Disposicion } from "./disposicion";
import { Ficha } from "./Ficha";
import { useFlujo, type DatosCarril, type DatosPieza } from "./flujo";
import { alCerrar, conTeclado, enfocar, FICHA, selectorBoton, selectorPieza, TITULO_PANEL } from "./foco";
import {
  aislarPieza,
  aislarProyecto,
  alternar,
  avisos,
  ESTADOS,
  filtrosIniciales,
  marcado,
  NOMBRE_ESTADO,
  recuento,
  repos,
  SIN_CLIENTE,
  visibles,
  type Filtros,
  type Mapa,
  type Seleccion,
} from "./modelo";
import { nombresCortos } from "./nombres";
import { Panel, type Abrir } from "./Panel";
import { BAJO, crearSeguidor, hueco, LEGIBLE, puntas, rotulo, type Posiciones } from "./seguir";
import { SinMapa } from "./SinMapa";
import { abreFicha, cierraFicha } from "./teclado";
import { useEnVivo } from "./useEnVivo";
import { CAPA_SIN_DECLARAR, conSinDeclarar, costeSuelto, gasto, luces, sinDeclarar, type Luces } from "./vivo";

const RELOJ_MS = 30_000;
const RELOJ_VIVO_MS = 5_000; // con el directo, «hace 12 s» tiene que moverse
const MEDIA_ETIQUETA = 125; // px: a menos de esto del borde, la etiqueta centrada se saldria del mapa
const ACERCARSE_MS = 900;
const APAGADAS: Luces = { piezas: new Map(), conexiones: new Map(), encendidos: [], apagado: null };

// Las piezas leen aqui si estan encendidas: asi un evento no rehace los nodos del mapa.
const ContextoLuces = createContext<{ luces: Luces; pos: Posiciones; cortos: Map<string, string> }>({ luces: APAGADAS, pos: new Map(), cortos: new Map() });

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
  inicial: boolean; // todavia no se ha cambiado lo que se ve
  activo: boolean;
  reanudado: number;
  ultimo: string[];
}

/** Mueve el mapa hacia lo que se enciende. Las reglas, en seguir.ts. */
function Seguir({ grupos, pos, todo, inicial, activo, reanudado, ultimo }: Seguimiento) {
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
  const encuadrado = useRef(false);
  // Al empezar, y cada vez que cambia lo que se ve (entonces React Flow se monta de nuevo), se encuadra todo, tambien
  // con una ficha abierta o sin seguir la actividad. Despues, hasta que pasa algo, se mantiene encuadrado, tambien si
  // le sale la columna de lo que falta por declarar. No sirve el fitView de React Flow: llega tarde y desharia el
  // primer acercamiento.
  useEffect(() => {
    if (!todo || ancho === 0 || alto === 0) return;
    if (!encuadrado.current) {
      encuadrado.current = true;
      if (!inicial) seguidor.esperar(); // que de tiempo a ver lo que se ha elegido
      void fitBounds(todo);
    } else if (activo && !seguidor.haMovido()) void fitBounds(todo);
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
  seleccion: Seleccion;
  cambiar: (s: Seleccion) => void;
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
  const [fallo, setFallo] = useState<Fallo | null>(null);
  const [leyendo, setLeyendo] = useState(true);
  const cargador = useRef<Cargador | null>(null);
  const [filtros, setFiltros] = useState<Filtros | null>(null);
  const [elegido, setElegido] = useState<string | null>(null);
  const [ahora, setAhora] = useState(() => new Date());
  const [disposicion, setDisposicion] = useState<(Disposicion & { clave: string; inicial: boolean }) | null>(null);
  const [siguiendo, setSiguiendo] = useState(true);
  const [reanudado, setReanudado] = useState(0);
  const abierta = useRef<string | null>(null); // el selector de lo que abrio la ficha
  const foco = useRef<{ a: string[]; teclado: boolean } | null>(null); // a donde va el foco cuando la ficha se abra o se cierre
  const enfocando = useRef(false);

  function ponerFoco(a: string[], teclado: boolean) {
    enfocando.current = true; // el foco que se mueve solo no cuenta como que la persona ha cogido el mapa
    enfocar(a, teclado);
    enfocando.current = false;
  }

  /** `desde` es el selector de lo que la abre, o null si es un boton de la propia ficha: entonces vale el de antes. */
  function abrirFicha(id: string, desde: string | null, teclado: boolean) {
    if (desde) abierta.current = desde;
    if (id === elegido) {
      if (teclado) ponerFoco([FICHA], true); // ya estaba abierta: no hay nada que esperar
      return;
    }
    foco.current = teclado ? { a: [FICHA], teclado } : null;
    setElegido(id);
  }

  function cerrarFicha(teclado: boolean, a = alCerrar(abierta.current)) {
    if (elegido === null) return;
    foco.current = { a, teclado };
    setElegido(null);
  }

  const abrirDesdeBoton: Abrir = (id, clic) => {
    const marca = clic.currentTarget.closest(FICHA) ? undefined : clic.currentTarget.dataset.abre;
    abrirFicha(id, marca ? selectorBoton(marca) : null, conTeclado(clic));
  };

  useEffect(() => {
    if (foco.current) ponerFoco(foco.current.a, foco.current.teclado);
    foco.current = null;
  }, [elegido]);

  useEffect(() => {
    const c = crearCargador({
      leyendo: () => setLeyendo(true),
      mapa: (m) => {
        setLeyendo(false);
        setLeido(m);
        setFallo(null);
        setFiltros((f) => f ?? filtrosIniciales(m.fases));
      },
      fallo: (f) => {
        setLeyendo(false);
        setFallo(f);
      },
    });
    cargador.current = c;
    return c.cerrar;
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

  useEffect(() => {
    if (elegido === null) return;
    const alPulsar = (e: KeyboardEvent) => cierraFicha(e, (e.target as Element | null)?.tagName) && cerrarFicha(true);
    document.addEventListener("keydown", alPulsar);
    return () => document.removeEventListener("keydown", alPulsar);
  }, [elegido]);

  const vista = useMemo(() => (mapa && filtros ? visibles(mapa, filtros) : null), [mapa, filtros]);
  const claveVista = vista ? vista.nodos.map((n) => n.id).join(",") + "|" + vista.aristas.length : "";
  // Lo que ha elegido ver la persona: una pieza nueva sin declarar no lo cambia, asi que no reinicia el mapa.
  const claveFiltros = vista ? vista.nodos.flatMap((n) => (n.capa === CAPA_SIN_DECLARAR ? [] : [n.id])).join(",") : "";

  useEffect(() => {
    if (!mapa || !vista) return;
    let vivo = true;
    disponer(mapa.capas, vista.nodos, vista.aristas).then((d) => {
      if (vivo) setDisposicion((antes) => ({ ...d, clave: claveFiltros, inicial: antes === null || (antes.inicial && antes.clave === claveFiltros) }));
    });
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

  const flujo = useFlujo(vista, disposicion, elegido, encendidas);

  if (!mapa || !filtros || !vista) {
    return <SinMapa fallo={fallo} leyendo={leyendo} reintentar={() => cargador.current?.reintentar()} />;
  }

  const lista = avisos(mapa, ahora, fallo);
  const cuenta = recuento(vista.nodos);
  const soltar = () => setSiguiendo(false);
  const nodoElegido = mapa.nodos.find((n) => n.id === elegido) ?? null;
  const tipos = [...new Set(mapa.nodos.map((n) => n.tipo))].sort();
  const clientes = [...new Set(mapa.nodos.map((n) => n.cliente ?? SIN_CLIENTE))].sort();
  const nombresClientes = { [SIN_CLIENTE]: "sin cliente" };
  const quitarFiltros = () => setFiltros(filtrosIniciales(mapa.fases));
  const poner = (cambio: Partial<Filtros>) => setFiltros({ ...filtros, ...cambio });

  return (
    <div className={hayVivo ? "app con-directo" : "app"}>
      <header>
        <h1 tabIndex={-1}>Atlas</h1>
        {hayVivo && (
          <button className="abrir-filtros" aria-expanded={verFiltros} onClick={() => setVerFiltros(!verFiltros)}>
            {verFiltros ? "Ver el mapa" : "Filtrar"}
          </button>
        )}
        <span className="cuenta">
          {vista.nodos.length} de {mapa.nodos.length} piezas{vista.nodos.length > 0 && " · "}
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
              <select value={filtros.proyecto ?? ""} onChange={(e) => setFiltros(aislarProyecto(filtros, mapa.nodos, e.target.value))}>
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
                <button onClick={() => setFiltros(aislarProyecto(filtros, mapa.nodos, ""))}>Quitar aislamiento</button>
              </>
            )}
          </fieldset>
          <button onClick={quitarFiltros}>Quitar todos los filtros</button>
        </aside>
        <section
          className="lienzo"
          // React Flow da el foco a las piezas, pero con el teclado no avisa a onNodeClick.
          onKeyDown={(e) => {
            const pieza = (e.target as Element).closest<HTMLElement>(".react-flow__node-pieza");
            if (!pieza?.dataset.id || !abreFicha(e)) return;
            e.preventDefault();
            abrirFicha(pieza.dataset.id, selectorPieza(pieza.dataset.id), true);
          }}
          // Los botones de zoom, el mapa pequeno y el tabulador mueven el mapa sin avisar en onMove.
          onClickCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__controls") && soltar() : undefined}
          onPointerDownCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__minimap") && soltar() : undefined}
          onWheelCapture={hayVivo ? (e) => (e.target as Element).closest(".react-flow__minimap") && soltar() : undefined}
          onFocusCapture={hayVivo ? (e) => !enfocando.current && (e.target as Element).matches(".react-flow__node:focus-visible") && soltar() : undefined}
        >
          <ContextoLuces.Provider value={enciende}>
            <ReactFlow
              // Al cambiar lo que se ve se monta de nuevo, con la disposicion ya hecha, y se encuadra: en directo lo
              // hace Seguir y, sin el, fitView.
              key={disposicion?.clave}
              nodes={flujo.nodes}
              edges={flujo.edges}
              nodeTypes={tiposNodo}
              nodesDraggable={false}
              nodesConnectable={false}
              edgesFocusable={false}
              fitView={!hayVivo}
              minZoom={0.05}
              onNodeClick={(_, n) => n.type === "pieza" && abrirFicha(n.id, selectorPieza(n.id), false)}
              onPaneClick={() => cerrarFicha(false)}
              // Los movimientos de Seguir llegan sin evento; los de la persona, con el suyo.
              onMove={hayVivo ? (e) => e && soltar() : undefined}
            >
              <Background />
              {vista.nodos.length === 0 && mapa.nodos.length > 0 && (
                <div className="sin-piezas">
                  <p role="status">Ninguna pieza cumple estos filtros</p>
                  <button onClick={quitarFiltros}>Quitar los filtros</button>
                </div>
              )}
              {hayVivo && (
                <>
                  <Zoom />
                  <Seguir grupos={grupos} pos={pos} todo={todo} inicial={disposicion?.inicial ?? true} activo={siguiendo && elegido === null} reanudado={reanudado} ultimo={vistos?.[0] ? puntas(vistos[0].evento) : []} />
                  {!siguiendo && (
                    <Rincon position="bottom-center">
                      <button
                        className="seguir"
                        onClick={(e) => {
                          setSiguiendo(true);
                          cerrarFicha(conTeclado(e), [TITULO_PANEL]); // no a la pieza: el mapa se va a mover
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
          <Ficha
            nodo={nodoElegido}
            mapa={mapa}
            vivo={enVivo}
            cortos={cortos}
            ahora={ahora}
            abrir={abrirDesdeBoton}
            cerrar={(e) => cerrarFicha(conTeclado(e))}
            anadir={() => setFiltros(aislarPieza(filtros, nodoElegido.id, true))}
            aislar={() => setFiltros(aislarPieza(filtros, nodoElegido.id, false))}
          />
        )}
        {enVivo && !nodoElegido && <Panel vivo={enVivo} mapa={mapa} cortos={cortos} faltan={faltan} abrir={abrirDesdeBoton} ahora={ahora} />}
      </main>
    </div>
  );
}
