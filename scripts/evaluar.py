"""Evalúa episodios anotados a mano frente a las alertas registradas en los videos."""
import argparse
import csv
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

EVENTOS_PRINCIPALES = ("celular", "microsueno", "sin_cinturon")


def numero(valor, campo):
    """Lee cantidades decimales conservando los límites temporales escritos en CSV."""
    try:
        n = Decimal(str(valor))
    except InvalidOperation:
        raise ValueError(f"{campo}: número inválido {valor!r}") from None
    if not n.is_finite() or n < 0:
        raise ValueError(f"{campo}: se esperaba un número finito y no negativo")
    return n


def comparar(anotados, detectados, duraciones, margen=1.0):
    """Empareja un aviso por episodio. Las claves de duraciones definen las clases."""
    margen = numero(margen, "margen")
    duraciones = {ev: numero(t, f"duración de {ev}") for ev, t in duraciones.items()}
    resultado = {ev: dict(total=0, aciertos=0, falsas=0, anticipadas=0, demoras=[])
                 for ev in duraciones}
    episodios = defaultdict(list)
    for a in anotados:
        ev = a["evento"]
        if ev not in duraciones:
            continue
        inicio, fin = numero(a["inicio"], "inicio"), numero(a["fin"], "fin")
        if fin < inicio:
            raise ValueError(f"{a['video']} ({ev}): el fin precede al inicio")
        exigible = inicio + duraciones[ev]
        episodios[a["video"], ev].append((inicio, exigible, fin))
        if exigible <= fin:
            resultado[ev]["total"] += 1

    avisos = defaultdict(list)
    for d in detectados:
        ev = d["evento"]
        if ev in duraciones:
            avisos[d["video"], ev].append(numero(d["segundo"], "segundo"))

    for (video, ev), tiempos in avisos.items():
        r = resultado[ev]
        tramos = episodios[video, ev]
        # Si dos episodios admiten el mismo aviso, tiene prioridad el que termina primero.
        pendientes = sorted((fin + margen, exigible) for _, exigible, fin in tramos
                            if exigible <= fin)
        for t in sorted(tiempos):
            for i, (limite, exigible) in enumerate(pendientes):
                if exigible <= t <= limite:
                    pendientes.pop(i)
                    r["demoras"].append(float(t - exigible))
                    break
            else:
                r["falsas"] += 1
                if any(inicio <= t <= fin and t < exigible for inicio, exigible, fin in tramos):
                    r["anticipadas"] += 1
        r["aciertos"] = len(r["demoras"])
    return resultado, sum(r["falsas"] for r in resultado.values())


def leer(ruta, columnas=(), eventos=None):
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        lector = csv.DictReader(f)
        faltan = set(columnas) - set(lector.fieldnames or ())
        if faltan:
            raise ValueError(f"{ruta}: faltan columnas: {', '.join(sorted(faltan))}")
        filas = []
        for fila in lector:
            for c in columnas:
                fila[c] = (fila[c] or "").strip()
                if not fila[c]:
                    raise ValueError(f"{ruta}, línea {lector.line_num}: falta {c}")
            if eventos is not None and fila["evento"] not in eventos:
                raise ValueError(f"{ruta}, línea {lector.line_num}: evento desconocido {fila['evento']!r}")
            filas.append(fila)
        return filas


def tabla_resultados(resultado, falsas, duraciones, minutos, fps):
    def calificar(texto, cumple):
        return f"{texto} ({'Cumple' if cumple else 'No cumple'})"

    lineas = ["# Evaluación por eventos", "", f"Se evaluaron {minutos:.2f} minutos de video.", "",
              "| Evento | Regla (s) | Episodios | Aciertos | Sensibilidad (≥80 %) | Falsas | Anticipadas | Demora máxima (≤1 s) |",
              "|---|---:|---:|---:|---|---:|---:|---|"]
    for ev, r in resultado.items():
        sensibilidad = demora = "Sin datos"
        if r["total"]:
            tasa = r["aciertos"] / r["total"]
            sensibilidad = calificar(f"{tasa:.1%}", tasa >= 0.8)
        if r["demoras"]:
            maxima = max(r["demoras"])
            demora = calificar(f"{maxima:.2f} s", maxima <= 1)
        lineas.append(f"| {ev} | {duraciones[ev]} | {r['total']} | {r['aciertos']} | "
                      f"{sensibilidad} | {r['falsas']} | {r['anticipadas']} | {demora} |")
    tasa_falsas = 5 * falsas / minutos
    tasa = calificar(f"{tasa_falsas:.2f}", tasa_falsas <= 1)
    velocidad = "Sin datos" if fps is None else calificar(f"{fps:g} FPS", fps >= 10)
    lineas.extend(["", "| Medida conjunta | Meta | Resultado |", "|---|---|---|",
                   f"| Falsas alarmas por 5 min ({falsas} en total) | ≤1 | {tasa} |",
                   f"| Velocidad con ventana | ≥10 FPS | {velocidad} |",
                   "", "Las anticipadas están incluidas en las falsas. "
                   "La demora se mide desde que se cumple la duración de la regla. "
                   "La tasa de falsas alarmas supone que se revisaron todas las clases evaluadas en todos los videos."])
    return "\n".join(lineas)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("anotaciones", type=Path)
    ap.add_argument("detectados", type=Path)
    ap.add_argument("--minutos", required=True, help="duración total real de los videos")
    ap.add_argument("--config", type=Path, default=Path("config.yaml"), help="configuración usada para detectar")
    ap.add_argument("--todos", action="store_true", help="incluir todos los eventos configurados")
    ap.add_argument("--fps", help="FPS medidos con ventana en el equipo de la demo")
    ap.add_argument("--informe", type=Path, help="guardar la tabla de resultados en Markdown")
    args = ap.parse_args(argv)
    try:
        minutos = numero(args.minutos, "minutos")
        if minutos == 0:
            raise ValueError("los minutos deben ser mayores que cero")
        fps = None if args.fps is None else numero(args.fps, "FPS")
        eventos = yaml.safe_load(args.config.read_text(encoding="utf-8-sig"))["eventos"]
        clases = eventos if args.todos else EVENTOS_PRINCIPALES
        duraciones = {ev: eventos[ev]["duracion"] for ev in clases}
        anotados = leer(args.anotaciones, ("video", "evento", "inicio", "fin"), eventos)
        detectados = leer(args.detectados, ("video", "evento", "segundo"), eventos)
        resultado, falsas = comparar(anotados, detectados, duraciones)
        tabla = tabla_resultados(resultado, falsas, duraciones, minutos, fps)
        tabla += (f"\n\nAnotaciones `{args.anotaciones}` · Detecciones `{args.detectados}` "
                  f"· Configuración `{args.config}`.")
        if args.informe:
            if args.informe.resolve() in {p.resolve() for p in (args.config, args.anotaciones, args.detectados)}:
                raise ValueError("el informe necesita una ruta distinta de los archivos de entrada")
            args.informe.parent.mkdir(parents=True, exist_ok=True)
            args.informe.write_text(tabla + "\n", encoding="utf-8")
    except (ValueError, OSError, yaml.YAMLError) as e:
        ap.error(str(e))
    except (KeyError, TypeError) as e:
        ap.error(f"configuración de eventos incompleta: {e}")
    print(tabla)


if __name__ == "__main__":
    main()
