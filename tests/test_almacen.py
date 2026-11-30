import pandas as pd

from tct import almacen


def _df(filas):
    return pd.DataFrame(filas)


def test_aplicar_correcciones_reemplaza_rut_solo_en_thjg11():
    df = _df({
        "Patente": ["THJG-11", "THJG-11", "SRYH-63"],
        "Rut Chofer": ["18841039-1", "12687773-0", "18841039-1"],
    })
    out = almacen.aplicar_correcciones(df)
    # THJG-11 + 18841039-1 -> 12393967-0; el otro RUT de THJG-11 intacto;
    # y 18841039-1 en OTRA patente (SRYH-63) NO se toca.
    assert list(out["Rut Chofer"]) == ["12393967-0", "12687773-0", "18841039-1"]


def test_reasigna_patente_por_conductor_habitual():
    # TODAS las cargas de 18841039-1 van a WDHG-23, en cualquier patente de origen.
    # Otro chofer en las mismas patentes queda intacto.
    df = _df({
        "Patente": ["SRYH-63", "TBFB-92", "THJV-47", "SRYH-63"],
        "Rut Chofer": ["18841039-1", "18841039-1", "18841039-1", "12687773-0"],
    })
    out = almacen.aplicar_correcciones(df)
    assert list(out["Patente"]) == ["WDHG-23", "WDHG-23", "WDHG-23", "SRYH-63"]


def test_correccion_rut_tiene_prioridad_sobre_patente_habitual():
    # En THJG-11 la carga de 18841039-1 se reatribuye a 12393967-0 PRIMERO, así que
    # ya no es "de Lila" y NO se mueve a WDHG-23: queda en THJG-11 con el RUT bueno.
    df = _df({
        "Patente": ["THJG-11"],
        "Rut Chofer": ["18841039-1"],
    })
    out = almacen.aplicar_correcciones(df)
    assert list(out["Rut Chofer"]) == ["12393967-0"]
    assert list(out["Patente"]) == ["THJG-11"]


def test_fusionar_reasigna_patente_y_deduplica_contra_copia_existente():
    # El maestro ya tiene la carga reasignada a WDHG-23; la re-descarga la trae con
    # su patente original (SRYH-63) y la MISMA guía. Tras fusionar debe quedar UNA
    # sola fila en WDHG-23 (la reasignación va antes del dedup).
    maestro = _df({
        "Patente": ["WDHG-23"],
        "Guía de Despacho": [555],
        "Rut Chofer": ["18841039-1"],
        "Fecha Transacción": [pd.Timestamp("2026-01-15")],
    })
    nuevos = _df({
        "Patente": ["SRYH-63"],
        "Guía de Despacho": [555],
        "Rut Chofer": ["18841039-1"],
        "Fecha Transacción": [pd.Timestamp("2026-01-15")],
    })
    total = almacen.fusionar(maestro, nuevos)
    assert len(total) == 1
    assert list(total["Patente"]) == ["WDHG-23"]


def test_aplicar_correcciones_sin_columnas_no_revienta():
    assert almacen.aplicar_correcciones(_df({"Patente": ["THJG-11"]})) is not None
    assert almacen.aplicar_correcciones(pd.DataFrame()).empty


def test_fusionar_aplica_correccion_rut_a_historico_y_nuevos():
    # Histórico con la carga vieja mal (18841039-1) + descarga nueva también mal.
    maestro = _df({
        "Patente": ["THJG-11"],
        "Guía de Despacho": [111],
        "Rut Chofer": ["18841039-1"],
        "Fecha Transacción": [pd.Timestamp("2026-08-31")],
    })
    nuevos = _df({
        "Patente": ["THJG-11"],
        "Guía de Despacho": [222],
        "Rut Chofer": ["18841039-1"],
        "Fecha Transacción": [pd.Timestamp("2026-09-10")],
    })
    total = almacen.fusionar(maestro, nuevos)
    assert set(total["Rut Chofer"]) == {"12393967-0"}   # ambas corregidas


def test_inicio_incremental_sin_maestro_usa_default():
    assert almacen.inicio_incremental(None, "PDRF-74", "2024-01-01") == "2024-01-01"


def test_inicio_incremental_patente_nueva_usa_default():
    maestro = _df({"Patente": ["OTRA-99"], "Fecha Transacción": [pd.Timestamp("2025-06-01")]})
    assert almacen.inicio_incremental(maestro, "PDRF-74", "2024-01-01") == "2024-01-01"


def test_inicio_incremental_resta_solape_a_ultima_fecha():
    maestro = _df({
        "Patente": ["PDRF-74", "PDRF-74"],
        "Fecha Transacción": [pd.Timestamp("2026-05-01"), pd.Timestamp("2026-05-15")],
    })
    # última = 2026-05-15, solape 7 días -> 2026-05-08
    assert almacen.inicio_incremental(maestro, "PDRF-74", "2024-01-01", overlap_dias=7) == "2026-05-08"


def test_fusionar_deduplica_por_guia_y_conserva_ultima():
    maestro = _df({
        "Patente": ["PDRF-74", "PDRF-74"],
        "Guía de Despacho": [111, 222],
        "Fecha Transacción": [pd.Timestamp("2026-05-01"), pd.Timestamp("2026-05-08")],
        "Monto": [1000, 2000],
    })
    nuevos = _df({
        "Patente": ["PDRF-74", "PDRF-74"],
        "Guía de Despacho": [222, 333],            # 222 repetida + 333 nueva
        "Fecha Transacción": [pd.Timestamp("2026-05-08"), pd.Timestamp("2026-05-15")],
        "Monto": [2000, 3000],
    })
    total = almacen.fusionar(maestro, nuevos)
    assert len(total) == 3                          # 111, 222, 333 (sin duplicar 222)
    assert set(total["Guía de Despacho"]) == {111, 222, 333}


def test_fusionar_no_colapsa_diesel_y_bluemax_misma_guia():
    """Regresión: una misma guía/boleta trae Diésel Y BlueMax (se cargan juntos).
    El dedup NO debe colapsarlas (Producto es parte de la clave); si lo hiciera,
    al fusionar BlueMax se perdería el Diésel de esa guía (keep='last')."""
    maestro = _df({
        "Patente": ["PDRF-74"],
        "Guía de Despacho": [500],
        "Producto": ["Diésel"],
        "Fecha Transacción": [pd.Timestamp("2026-05-01")],
        "Monto": [50000],
    })
    nuevos = _df({
        "Patente": ["PDRF-74"],
        "Guía de Despacho": [500],               # MISMA guía que el Diésel del maestro
        "Producto": ["BlueMax"],
        "Fecha Transacción": [pd.Timestamp("2026-05-01")],
        "Monto": [8000],
    })
    total = almacen.fusionar(maestro, nuevos)
    assert len(total) == 2                        # Diésel y BlueMax conviven
    assert set(total["Producto"]) == {"Diésel", "BlueMax"}


def test_fusionar_dedup_mismo_producto_misma_guia_conserva_ultima():
    """Con Producto en la clave, una re-descarga del MISMO producto/guía sí deduplica."""
    maestro = _df({
        "Patente": ["PDRF-74"],
        "Guía de Despacho": [500],
        "Producto": ["BlueMax"],
        "Fecha Transacción": [pd.Timestamp("2026-05-01")],
        "Monto": [8000],
    })
    nuevos = _df({
        "Patente": ["PDRF-74"],
        "Guía de Despacho": [500],
        "Producto": ["BlueMax"],
        "Fecha Transacción": [pd.Timestamp("2026-05-01")],
        "Monto": [8500],                          # versión corregida, debe ganar
    })
    total = almacen.fusionar(maestro, nuevos)
    assert len(total) == 1
    assert int(total.iloc[0]["Monto"]) == 8500


def test_fusionar_sin_maestro_devuelve_solo_nuevos():
    nuevos = _df({"Patente": ["A-1"], "Guía de Despacho": [9], "Fecha Transacción": [pd.Timestamp("2025-01-01")]})
    total = almacen.fusionar(None, nuevos)
    assert len(total) == 1


def test_guardar_y_leer_parquet_roundtrip(tmp_path):
    ruta = tmp_path / "consolidado.parquet"
    df = _df({"Patente": ["A-1"], "Guía de Despacho": [9], "Monto": [500]})
    almacen.guardar(df, str(ruta))
    leido = almacen.leer_maestro(str(ruta))
    assert leido is not None
    assert len(leido) == 1
    assert leido.iloc[0]["Monto"] == 500


def test_leer_maestro_inexistente_devuelve_none(tmp_path):
    assert almacen.leer_maestro(str(tmp_path / "nada.parquet")) is None


# --- multi-cliente ------------------------------------------------------------

def test_cliente_de_tarjeta_extrae_codigo():
    assert almacen.cliente_de_tarjeta("1-799127-00477-3-3") == "799127"
    assert almacen.cliente_de_tarjeta("1-754405-01311-3-4") == "754405"
    assert almacen.cliente_de_tarjeta("") == ""
    assert almacen.cliente_de_tarjeta(None) == ""


def test_asegurar_cliente_backfill_desde_tarjeta():
    df = _df({
        "Patente": ["THJG-11", "THJG-11"],
        "Tarjeta": ["1-754405-01311-3-4", "1-799127-00477-3-3"],
    })
    out = almacen.asegurar_cliente(df)
    assert list(out["Cliente"]) == ["754405", "799127"]


def test_asegurar_cliente_respeta_valores_existentes():
    df = _df({
        "Patente": ["THJG-11", "THJG-11"],
        "Tarjeta": ["1-754405-01311-3-4", "1-799127-00477-3-3"],
        "Cliente": ["754405", None],           # una ya etiquetada, otra por rellenar
    })
    out = almacen.asegurar_cliente(df)
    assert list(out["Cliente"]) == ["754405", "799127"]


def test_inicio_incremental_filtra_por_cliente():
    # misma patente en dos clientes con fechas distintas
    maestro = _df({
        "Patente": ["THJG-11", "THJG-11"],
        "Cliente": ["754405", "799127"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20"), pd.Timestamp("2026-08-31")],
    })
    # cliente 754405 -> parte de 2026-08-20 menos 7 = 2026-08-13
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", overlap_dias=7) == "2026-08-13"
    # cliente 799127 -> parte de 2026-08-31 menos 7 = 2026-08-24
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="799127", overlap_dias=7) == "2026-08-24"


def test_inicio_incremental_cliente_nuevo_usa_default():
    # maestro solo tiene 754405 -> para 799127 no hay filas -> default (backfill)
    maestro = _df({
        "Patente": ["THJG-11"],
        "Cliente": ["754405"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="799127") == "2024-01-01"


def test_inicio_incremental_patente_ausente_con_cliente_no_revienta():
    # Regresión: patente que NO está en el maestro (típico de 799127, cliente
    # nuevo). Antes `sub` quedaba vacío, asegurar_cliente retornaba sin columna
    # Cliente y el filtro daba KeyError, matando toda la corrida.
    maestro = _df({
        "Patente": ["OTRA-99"],
        "Cliente": ["754405"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2025-01-01",
                                      cliente="799127") == "2025-01-01"


def test_inicio_incremental_maestro_sin_columnas_cliente_ni_tarjeta():
    # Maestro con la patente pero sin Cliente NI Tarjeta: no se puede saber el
    # cliente → backfill (default), sin reventar.
    maestro = _df({
        "Patente": ["THJG-11"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2025-01-01",
                                      cliente="799127") == "2025-01-01"


def test_inicio_incremental_deriva_cliente_desde_tarjeta_si_falta_columna():
    # maestro viejo sin columna Cliente pero con Tarjeta -> se deriva
    maestro = _df({
        "Patente": ["THJG-11"],
        "Tarjeta": ["1-754405-01311-3-4"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", overlap_dias=7) == "2026-08-13"
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="799127") == "2024-01-01"


def test_inicio_incremental_filtra_por_producto():
    # misma patente/cliente con Diésel y BlueMax en fechas distintas: cada producto
    # lleva su propio avance incremental.
    maestro = _df({
        "Patente": ["THJG-11", "THJG-11"],
        "Cliente": ["754405", "754405"],
        "Producto": ["Diésel", "BlueMax"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20"), pd.Timestamp("2026-05-10")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", producto="Diésel",
                                      overlap_dias=7) == "2026-08-13"
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", producto="BlueMax",
                                      overlap_dias=7) == "2026-05-03"


def test_inicio_incremental_producto_nuevo_usa_default():
    # Regresión clave del backfill BlueMax: el maestro solo tiene Diésel (al día),
    # pero para BlueMax no hay filas -> default (backfill completo), NO la fecha de
    # Diésel. Sin el filtro por producto, BlueMax arrancaría tarde y se perdería todo
    # el histórico previo a la última carga de Diésel.
    maestro = _df({
        "Patente": ["THJG-11"],
        "Cliente": ["754405"],
        "Producto": ["Diésel"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", producto="BlueMax") == "2024-01-01"


def test_inicio_incremental_maestro_sin_columna_producto_ignora_filtro():
    # Maestro viejo sin columna Producto: el filtro por producto se omite (no revienta)
    # y se usa el avance por patente/cliente como antes.
    maestro = _df({
        "Patente": ["THJG-11"],
        "Cliente": ["754405"],
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    assert almacen.inicio_incremental(maestro, "THJG-11", "2024-01-01",
                                      cliente="754405", producto="BlueMax",
                                      overlap_dias=7) == "2026-08-13"


def test_fusionar_conserva_columna_cliente_y_ambos_clientes():
    maestro = _df({
        "Patente": ["THJG-11"],
        "Guía de Despacho": [100],
        "Tarjeta": ["1-754405-01311-3-4"],          # sin columna Cliente (maestro viejo)
        "Fecha Transacción": [pd.Timestamp("2026-08-20")],
    })
    nuevos = _df({
        "Patente": ["THJG-11"],
        "Guía de Despacho": [662435710],
        "Cliente": ["799127"],
        "Tarjeta": ["1-799127-00477-3-3"],
        "Fecha Transacción": [pd.Timestamp("2026-08-31")],
    })
    total = almacen.fusionar(maestro, nuevos)
    assert len(total) == 2
    assert set(total["Cliente"]) == {"754405", "799127"}
