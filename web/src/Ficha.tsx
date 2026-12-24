import type { MouseEvent } from "react";
import type { Mapa, Nodo } from "./modelo";
import { NOMBRE_ESTADO } from "./modelo";
import { Suceso, type Abrir } from "./Panel";
import type { EnVivo } from "./useEnVivo";
import { CAPA_SIN_DECLARAR, NO_LEIDO } from "./vivo";

interface Datos {
  nodo: Nodo;
  mapa: Mapa;
  vivo: EnVivo | null; // null sin recolector
  cortos: Map<string, string>;
  ahora: Date;
  abrir: Abrir;
  cerrar: (clic: MouseEvent<HTMLElement>) => void;
  anadir: () => void;
  aislar: () => void;
}

const CAMPOS = ["id", "capa", "tipo", "fase", "cliente", "riesgo", "ejecuta", "identidad", "donde", "dueno"] as const;

function Actividad({ nodo, mapa, vivo, cortos, ahora, abrir }: Omit<Datos, "vivo"> & { vivo: EnVivo }) {
  const sucesos = vivo.vistos.filter(({ evento: e }) => e.origen === nodo.id || e.destino === nodo.id).slice(0, 5);
  const completo = (id: string) => mapa.nodos.find((n) => n.id === id)?.nombre ?? id;
  return (
    <>
      <h3>Actividad reciente</h3>
      {sucesos.length === 0 ? (
        <p className="vacio">{vivo.lectura === "bien" ? "Sin datos: nada entre lo último que ha llegado." : NO_LEIDO[vivo.lectura]}</p>
      ) : (
        <ol className="sucesos">
          {sucesos.map(({ evento }) => (
            <Suceso key={evento.id} evento={evento} cortos={cortos} completo={completo} abrir={abrir} ahora={ahora} />
          ))}
        </ol>
      )}
    </>
  );
}

/** Todo lo que se sabe de una pieza. */
export function Ficha(datos: Datos) {
  const { nodo, mapa, vivo, abrir, cerrar, anadir, aislar } = datos;
  return (
    // Recibe el foco al abrirla con el teclado: el siguiente tabulador es «Cerrar».
    <aside className="detalle" tabIndex={-1} aria-labelledby="titulo-ficha">
      <button className="cerrar" aria-label="Cerrar" onClick={cerrar}>
        ×
      </button>
      <h2 id="titulo-ficha">{nodo.nombre}</h2>
      <p className={`chip estado-${nodo.estado}`}>{NOMBRE_ESTADO[nodo.estado]}</p>
      <dl>
        {CAMPOS.filter((k) => k !== "cliente" || nodo.cliente).map((k) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{String(nodo[k])}</dd>
          </div>
        ))}
        {nodo.issue_url && (
          <div>
            <dt>issue</dt>
            <dd>
              <a href={nodo.issue_url} target="_blank" rel="noreferrer">
                #{nodo.issue}
              </a>
            </dd>
          </div>
        )}
        {(nodo.mejoras ?? []).length > 0 && (
          <div>
            <dt>mejoras</dt>
            <dd>{nodo.mejoras!.map((x) => `#${x}`).join(", ")}</dd>
          </div>
        )}
        {nodo.enlaces?.repo && (
          <div>
            <dt>repo</dt>
            <dd>{nodo.enlaces.repo}</dd>
          </div>
        )}
        {(nodo.cubre ?? []).length > 0 && (
          <div>
            <dt>cubre</dt>
            <dd>
              {nodo.cubre!.map((c) => (
                <div key={c}>{c}</div>
              ))}
            </dd>
          </div>
        )}
      </dl>
      <h3>Llamadas</h3>
      {nodo.capa === CAPA_SIN_DECLARAR && <p className="vacio">Sin datos: la pieza no está en el manifiesto.</p>}
      <ul className="llamadas">
        {mapa.aristas
          .filter((a) => a.de === nodo.id || a.a === nodo.id)
          .map((a, i) => {
            const otro = a.de === nodo.id ? a.a : a.de;
            return (
              <li key={i}>
                {a.de === nodo.id ? "→" : "←"} <button onClick={(e) => abrir(otro, e)}>{otro}</button> ({a.tipo}: {a.protocolo})
              </li>
            );
          })}
      </ul>
      {vivo && <Actividad {...datos} vivo={vivo} />}
      <button onClick={anadir}>Añadir al aislamiento</button> <button onClick={aislar}>Aislar solo esta</button>
    </aside>
  );
}
