from pathlib import Path

import pytest

from scripts.evaluar import comparar, main


def anotacion(inicio, fin, evento="celular", video="a"):
    return {"video": video, "evento": evento, "inicio": str(inicio), "fin": str(fin)}


def aviso(segundo, evento="celular", video="a"):
    return {"video": video, "evento": evento, "segundo": str(segundo)}


def test_aciertos_y_falsas_alarmas():
    res, falsas = comparar([anotacion(10, 15)], [aviso(11.2), aviso(40)], {"celular": 1})
    assert res["celular"]["aciertos"] == 1 and falsas == 1


def test_anticipadas_y_duplicados_no_mejoran_la_demora():
    res, falsas = comparar([anotacion(10, 15)], [aviso(13), aviso(10.5), aviso(12)],
                           {"celular": 2})
    celular = res["celular"]
    assert (celular["total"], celular["aciertos"], celular["demoras"]) == (1, 1, [0])
    assert celular["anticipadas"] == 1
    assert celular["falsas"] == falsas == 2


def test_separa_videos_y_clases_e_ignora_los_eventos_fuera_del_alcance():
    anotados = [anotacion(0, 4), anotacion(0, 4, evento="bebida")]
    detectados = [aviso(2, video="b"), aviso(2, evento="microsueno"), aviso(2, evento="bebida")]
    res, falsas = comparar(anotados, detectados, {"celular": 2, "microsueno": 2})
    assert set(res) == {"celular", "microsueno"}
    assert res["celular"]["total"] == 1 and res["celular"]["aciertos"] == 0
    assert res["microsueno"]["total"] == 0 and res["microsueno"]["demoras"] == []
    assert res["celular"]["falsas"] == res["microsueno"]["falsas"] == 1
    assert falsas == 2


def test_episodio_corto_no_exige_alerta_y_un_aviso_en_el_es_falso():
    res, falsas = comparar([anotacion(10, 11)], [aviso(10.9)], {"celular": 2})
    assert res["celular"]["total"] == res["celular"]["aciertos"] == 0
    assert res["celular"]["falsas"] == falsas == 1


def test_acepta_limites_decimales_y_rechaza_un_aviso_fuera_del_margen():
    anotados = [anotacion(0.1, 0.3), anotacion(10, 13), anotacion(10, 13, video="b")]
    detectados = [aviso(0.3), aviso(13.5), aviso(13.51, video="b")]
    res, falsas = comparar(anotados, detectados, {"celular": 0.2}, margen=0.5)
    assert res["celular"]["total"] == 3 and res["celular"]["aciertos"] == 2
    assert res["celular"]["anticipadas"] == 0 and falsas == 1


def test_acierto_del_episodio_previo_tiene_prioridad_sobre_un_aviso_anticipado():
    anotados = [anotacion(12.25, 15), anotacion(10, 12)]
    detectados = [aviso(14.5), aviso(12.75)]
    res, falsas = comparar(anotados, detectados, {"celular": 2})
    assert res["celular"]["aciertos"] == 2
    assert sorted(res["celular"]["demoras"]) == [0.25, 0.75]
    assert res["celular"]["anticipadas"] == falsas == 0


@pytest.fixture
def argumentos_cli(tmp_path):
    anotados, detectados = tmp_path / "anotaciones.csv", tmp_path / "detectados.csv"
    anotados.write_text("video,evento,inicio,fin\na.mp4,celular,0,5\n", encoding="utf-8-sig")
    detectados.write_text("video,segundo,evento\na.mp4,2,celular\n", encoding="utf-8")
    config = Path(__file__).resolve().parents[1] / "config.yaml"
    return [str(anotados), str(detectados), "--minutos", "5", "--config", str(config)]


@pytest.mark.parametrize("opciones, lectura_fps", [
    ([], "sin datos"),
    (["--todos", "--fps", "12.5"], "12.5"),
])
def test_cli_exporta_tabla_y_fps(tmp_path, argumentos_cli, capsys, opciones, lectura_fps):
    salida = tmp_path / "resultados" / "informe.md"
    main([*argumentos_cli, "--informe", str(salida), *opciones])
    informe = salida.read_text(encoding="utf-8")
    assert informe == capsys.readouterr().out
    assert all(evento in informe for evento in ("celular", "microsueno", "sin_cinturon"))
    assert ("bostezo" in informe) == ("--todos" in opciones)
    assert any("fps" in linea and lectura_fps in linea for linea in informe.lower().splitlines())


def test_cli_protege_el_csv_de_entrada_al_exportar(argumentos_cli):
    anotados = Path(argumentos_cli[0])
    original = anotados.read_bytes()
    with pytest.raises(SystemExit) as error:
        main([*argumentos_cli, "--informe", str(anotados)])
    assert error.value.code == 2
    assert anotados.read_bytes() == original
