import { NOMBRE_FALLO, REINTENTO_MS, type Fallo } from "./carga";

/** Lo que se ve mientras no ha llegado ningun mapa. */
export function SinMapa({ fallo, leyendo, reintentar }: { fallo: Fallo | null; leyendo: boolean; reintentar: () => void }) {
  if (!fallo) return <div className="cargando">Cargando el mapa…</div>;
  return (
    <div className="cargando">
      <p role="alert">
        No se pudo cargar el mapa. {NOMBRE_FALLO[fallo]} Se vuelve a intentar solo cada {REINTENTO_MS / 1000} segundos.
      </p>
      <button onClick={reintentar}>{leyendo ? "Reintentando…" : "Reintentar"}</button>
    </div>
  );
}
