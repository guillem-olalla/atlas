import { useState, type MouseEvent } from "react";
import { marcaBoton } from "./foco";
import type { Mapa } from "./modelo";
import type { EnVivo } from "./useEnVivo";
import { cantidad, dolares, duracion, final, frase, gasto, haceCuanto, NO_LEIDO, SIN_DATOS, type Evento, type GastoModelo } from "./vivo";

const POCOS = 5;

function hora(d: Date): string {
  return d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
}

function Conexion({ vivo, ahora }: { vivo: EnVivo; ahora: Date }) {
  const ultimo = vivo.vistos[0]?.evento;
  return (
    <p className={`conexion conexion-${vivo.situacion}`} role="status">
      {vivo.situacion === "en-vivo" && <>En directo. {ultimo ? `Lo último, ${haceCuanto(ultimo.ts, ahora.getTime())}.` : vivo.lectura === "bien" && "Todavía no ha llegado nada."}</>}
      {vivo.situacion === "conectando" && "Conectando…"}
      {vivo.situacion === "cortado" && (
        <>Sin directo{vivo.cortadoDesde && ` desde las ${hora(vivo.cortadoDesde)}`}. El mapa sigue funcionando y esto se reconecta solo.</>
      )}
    </p>
  );
}

/** Abre la ficha de una pieza desde un boton. */
export type Abrir = (id: string, clic: MouseEvent<HTMLElement>) => void;

interface Nombres {
  cortos: Map<string, string>;
  completo: (id: string) => string;
  abrir: Abrir;
}

/** La frase, con el nombre corto de cada pieza. Al pulsarlo se abre la pieza, que ensena el completo. */
function Frase({ evento, cortos, completo, abrir }: { evento: Evento } & Nombres) {
  // Las piezas van marcadas para partir la frase por ellas: un id no puede llevar ese caracter.
  const trozos = frase(evento, (id) => `\u0001${id}\u0001`).split("\u0001");
  return trozos.map((t, i) =>
    i % 2 === 0 ? (
      t
    ) : (
      <button key={i} className="nombre" title={completo(t)} data-abre={marcaBoton(evento.id, i)} onClick={(e) => abrir(t, e)}>
        {cortos.get(t) ?? t}
      </button>
    ),
  );
}

export function Suceso({ evento, ahora, ...nombres }: { evento: Evento; ahora: Date } & Nombres) {
  const g = gasto(evento);
  const mal = final(evento);
  return (
    <li className={mal ? "suceso suceso-mal" : "suceso"}>
      <div className="suceso-frase">
        <Frase evento={evento} {...nombres} />
        {mal && <strong>: {mal}</strong>}
      </div>
      {g && (
        <dl className="suceso-gasto">
          <div>
            <dt>Motor</dt>
            <dd>{g.motor}</dd>
          </div>
          <div>
            <dt>Modelo</dt>
            <dd>{g.modelo}</dd>
          </div>
          <div>
            <dt>Coste estimado</dt>
            <dd>{g.coste}</dd>
          </div>
        </dl>
      )}
      {evento.regla_router && <div className="suceso-pie">Lo eligió la regla «{evento.regla_router}»</div>}
      <div className="suceso-pie">
        <time dateTime={evento.ts}>{haceCuanto(evento.ts, ahora.getTime())}</time>
        {evento.latencia_ms !== undefined && <span>tardó {duracion(evento.latencia_ms)}</span>}
      </div>
    </li>
  );
}

function Gasto({ g, tope }: { g: GastoModelo; tope: number }) {
  return (
    <li className="gasto">
      <div className="gasto-cabeza">
        <span className="gasto-modelo">{g.modelo}</span>
        <span className={g.coste_estimado === null ? "gasto-valor vacio" : "gasto-valor"}>{dolares(g.coste_estimado)}</span>
      </div>
      {g.coste_estimado !== null && tope > 0 && (
        <div className="gasto-carril" aria-hidden="true">
          <div className="gasto-barra" style={{ width: `${(100 * g.coste_estimado) / tope}%` }} />
        </div>
      )}
      <div className="suceso-pie">
        <span>con {g.motor ?? `motor ${SIN_DATOS}`}</span>
        <span>
          {g.eventos} {g.eventos === 1 ? "vez" : "veces"}
        </span>
        <span>
          tokens: {cantidad(g.tokens_entrada)} de entrada, {cantidad(g.tokens_salida)} de salida
        </span>
        {g.sin_coste > 0 && g.coste_estimado !== null && <span>{g.sin_coste} sin dato de coste, no sumadas</span>}
      </div>
    </li>
  );
}

export function Panel({ vivo, mapa, cortos, faltan, abrir, ahora }: { vivo: EnVivo; mapa: Mapa; cortos: Map<string, string>; faltan: string[]; abrir: Abrir; ahora: Date }) {
  const [todos, setTodos] = useState(false);
  const nombres = new Map(mapa.nodos.map((n) => [n.id, n.nombre]));
  const completo = (id: string) => nombres.get(id) ?? id;
  const r = vivo.resumen;
  const sucesos = todos ? vivo.vistos : vivo.vistos.slice(0, POCOS);
  const tope = Math.max(0, ...(r?.por_modelo ?? []).map((g) => g.coste_estimado ?? 0));
  const conProblemas = (r?.emisores ?? []).filter((e) => (e.rechazados ?? 0) + (e.frenados ?? 0) + (e.sin_guardar ?? 0) > 0);
  const periodo = r ? (r.horas === 24 ? "últimas 24 horas" : `últimas ${r.horas} horas`) : "";

  return (
    <aside className="directo" aria-label="Actividad en directo">
      <Conexion vivo={vivo} ahora={ahora} />
      {vivo.error && <p className="directo-aviso">El registro de actividad avisa: {vivo.error}.</p>}
      {r?.error_emisores && <p className="directo-aviso">Nadie puede mandar actividad: el archivo de emisores no se entiende ({r.error_emisores}).</p>}

      <section>
        <h2 id="titulo-panel" tabIndex={-1}>
          Qué está pasando
        </h2>
        {vivo.vistos.length === 0 ? (
          <p className="vacio">{vivo.lectura === "bien" ? "Todavía no hay actividad. Aparecerá aquí en cuanto una pieza haga algo." : NO_LEIDO[vivo.lectura]}</p>
        ) : (
          <ol className="sucesos">
            {sucesos.map(({ evento }) => (
              <Suceso key={evento.id} evento={evento} cortos={cortos} completo={completo} abrir={abrir} ahora={ahora} />
            ))}
          </ol>
        )}
        {vivo.vistos.length > POCOS && <button onClick={() => setTodos(!todos)}>{todos ? "Ver menos" : `Ver los ${vivo.vistos.length} últimos`}</button>}
      </section>

      {faltan.length > 0 && (
        <section>
          <h2>Faltan por declarar</h2>
          <p>
            {faltan.length === 1 ? "Esta pieza tiene actividad y no está" : "Estas piezas tienen actividad y no están"} en el manifiesto. En el mapa {faltan.length === 1 ? "sale" : "salen"} en su
            propia columna.
          </p>
          <ul className="faltan">
            {faltan.map((id) => (
              <li key={id}>{id}</li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h2>Cuánto cuesta cada modelo</h2>
        {!r ? (
          <p className="vacio">Coste: {SIN_DATOS}.</p>
        ) : (
          <>
            <p>
              Total de las {periodo}: <strong>{dolares(r.coste_estimado)}</strong>
              {r.coste_estimado !== null && ". Es una estimación, no la factura"}
              {r.coste_estimado !== null && r.sin_coste > 0 && `; ${r.sin_coste === 1 ? "falta el coste de 1 llamada" : `falta el coste de ${r.sin_coste} llamadas`}`}.
            </p>
            <ul className="gastos">
              {r.por_modelo.map((g) => (
                <Gasto key={`${g.modelo} ${g.motor}`} g={g} tope={tope} />
              ))}
            </ul>
          </>
        )}
      </section>

      <section>
        <h2>Quién eligió el modelo</h2>
        {!r || r.por_regla.length === 0 ? (
          <p className="vacio">{vivo.lectura === "bien" ? `Reglas del router: ${SIN_DATOS}. Ninguna llamada ha dicho qué regla la eligió.` : NO_LEIDO[vivo.lectura]}</p>
        ) : (
          <table className="reglas">
            <thead>
              <tr>
                <th>Regla</th>
                <th>Modelo elegido</th>
                <th>Veces</th>
              </tr>
            </thead>
            <tbody>
              {r.por_regla.map((x) => (
                <tr key={`${x.regla_router} ${x.modelo}`}>
                  <td>{x.regla_router}</td>
                  <td>{x.modelo ?? SIN_DATOS}</td>
                  <td>{x.eventos}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {conProblemas.length > 0 && (
        <section>
          <h2>Avisos que no han entrado</h2>
          <ul className="faltan">
            {conProblemas.map((e) => (
              <li key={e.emisor}>
                {e.emisor}:{" "}
                {[
                  e.rechazados ? `${e.rechazados} con algo no permitido` : "",
                  e.frenados ? `${e.frenados} por ir demasiado rápido` : "",
                  e.sin_guardar ? `${e.sin_guardar} sin poder guardarse` : "",
                ]
                  .filter(Boolean)
                  .join(", ")}
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  );
}
