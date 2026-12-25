# -*- coding: utf-8 -*-
"""Regresion de los campos de fecha de la ventana de filtros (FilOpera).

El 31/08/2026 fallaron 9 arqueos, 8 de ellos exactamente en el mismo sitio: la
busqueda de `fecha_hasta` (`2|17`) justo despues de escribir `fecha_desde`.

La causa: FilOpera se reutiliza, asi que llega con la fecha de la tarea
anterior en los dos campos. SICAL valida el rango al salir de `fecha_desde`,
levanta un modal de Error si la fecha nueva es POSTERIOR a la que hay en
`fecha_hasta`, y ese modal se cuela como hijo 1 desplazando todos los
localizadores `2|N` a `3|N`.

Se lee lo que hay en los campos y se elige el orden que nunca invierte el rango;
si no se puede leer, se ensancha antes el tope superior. Estas pruebas fijan
los dos casos: fecha nueva posterior y fecha nueva anterior a la que habia.
"""

import inspect
import re

import pytest

import arqueo_tasks


class CampoFalso:
    """Sustituto de un elemento robocorp que registra lo que se le hace.

    Modela lo justo de un TMaskEdit: ocho retrocesos dejan el cursor en la
    primera posicion y entonces los ocho digitos entran enteros. NO modela
    `double_click()` (selecciona solo una parte del campo), ni `{Ctrl}a`
    (Delphi no lo procesa), ni `{Home}` + digitos (se come el `0` inicial del
    mes); ninguna prueba debe sugerir que alguna de las tres sirve.
    """

    def __init__(self, valor_inicial='', lecturas=None):
        self.valor = valor_inicial
        self.acciones = []
        # Cola de valores que devolvera get_value(); si se agota se repite el
        # ultimo. None = el campo devuelve su valor real.
        self._lecturas = list(lecturas) if lecturas is not None else None

    def click(self, *a, **k):
        self.acciones.append(('click', None))
        return self

    def send_keys(self, keys=None, **k):
        self.acciones.append(('send_keys', keys))
        if keys == arqueo_tasks.BORRAR_CAMPO_FECHA:
            self._al_principio = True
        elif re.fullmatch(r'\d{8}', keys or ''):
            # Sin haber vuelto al principio, la mascara recibiria los digitos
            # por donde estuviera el cursor: eso es el fallo, no una escritura.
            if getattr(self, '_al_principio', False):
                d = keys
                self.valor = f'{d[0:2]}/{d[2:4]}/{d[4:8]}'
                self._al_principio = False
        return self

    def get_value(self, *a, **k):
        self.acciones.append(('get_value', None))
        if self._lecturas is None:
            return self.valor
        if len(self._lecturas) > 1:
            return self._lecturas.pop(0)
        return self._lecturas[0]

    def escrituras(self):
        return [k for (a, k) in self.acciones if a == 'send_keys']


# ---------------------------------------------------------------------------
# _fecha_solo_digitos
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize('entrada, esperado', [
    ('03072026', '03072026'),
    ('03/07/2026', '03072026'),   # el caso que motivo sanitizeArqueoFecha
    ('03-07-2026', '03072026'),
    (' 03072026 ', '03072026'),
])
def test_normaliza_a_ocho_digitos(entrada, esperado):
    assert arqueo_tasks._fecha_solo_digitos(entrada, 'fecha') == esperado


@pytest.mark.unit
@pytest.mark.parametrize('entrada', ['', None, '0307202', '3/7/2026', 'abc'])
def test_rechaza_lo_que_no_son_ocho_digitos(entrada):
    """No se rellena con ceros: '3/7/2026' son 6 digitos, y adivinar el relleno
    seria inventarse una fecha. Mejor parar nombrando el valor recibido."""
    with pytest.raises(ValueError) as exc:
        arqueo_tasks._fecha_solo_digitos(entrada, 'fecha desde')
    assert 'fecha desde' in str(exc.value)


@pytest.mark.unit
def test_fecha_con_barras():
    assert arqueo_tasks._fecha_con_barras('03072026') == '03/07/2026'


# ---------------------------------------------------------------------------
# _misma_fecha
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize('leido, esperado', [
    ('20/07/2026', True),
    ('20/ 7/2026', True),    # SICAL rellena con ESPACIO, no con cero
    (' 2/ 7/2026', False),
    ('01/07/2026', False),
    (None, None),            # ilegible -> quien llama lo acepta
    ('', None),
    ('  /  /    ', False),   # se ve la mascara: no se escribio nada
    ('31/1 /    ', False),   # a medias (25/12/2026)
    ('20/ 7/2', False),
    ('basura', None),
])
def test_compara_por_componentes_no_por_digitos(leido, esperado):
    """Al salir del campo, SICAL deja "20/ 7/2026" -- que ES 20/07/2026.

    Comparar quitando los no-digitos daba "2072026", siete digitos, que no
    iguala nunca a "20072026": la comprobacion rechazaba fechas perfectamente
    escritas y tumbaba la tarea. Medido el 01/09/2026 en sesion limpia.
    """
    assert arqueo_tasks._misma_fecha(leido, '20072026') is esperado


@pytest.mark.unit
def test_el_tope_superior_es_posterior_a_cualquier_arqueo_real():
    tope = arqueo_tasks.FECHA_TOPE_SUPERIOR
    assert arqueo_tasks._fecha_solo_digitos(tope, 'tope') == tope
    from datetime import date
    anio = int(tope[4:8])
    assert anio >= date.today().year + 50, (
        'el tope debe quedar muy por encima de cualquier arqueo real')


# ---------------------------------------------------------------------------
# _escribir_fecha
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_retrocede_al_principio_antes_de_escribir():
    """Ocho retrocesos -- una por posicion de digito -- dejan el cursor en la
    primera, caiga el clic donde caiga. Es lo unico que asegura que los
    digitos entren por el principio."""
    campo = CampoFalso('01/07/2026')
    arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha desde', 0.02)

    assert campo.escrituras() == [arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026']
    assert campo.valor == '03/07/2026'
    assert not any(a == 'double_click' for (a, _) in campo.acciones)


@pytest.mark.unit
def test_son_ocho_retrocesos_uno_por_digito_de_la_mascara():
    assert arqueo_tasks.BORRAR_CAMPO_FECHA.count('{BACK}') == 8
    assert arqueo_tasks.BORRAR_CAMPO_FECHA.replace('{BACK}', '') == ''


@pytest.mark.unit
def test_escribe_una_vez_cuando_el_campo_queda_bien():
    campo = CampoFalso(lecturas=['03/07/2026'])
    arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha desde', 0.02)

    assert campo.escrituras() == [arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026']


@pytest.mark.unit
def test_reintenta_cuando_el_campo_quedo_con_otra_cosa():
    """La primera escritura se pierde; la segunda entra."""
    class PierdeLaPrimera(CampoFalso):
        def get_value(self, *a, **k):
            return ('31/1 /    ' if len(self.escrituras()) < 4
                    else '03/07/2026')

    campo = PierdeLaPrimera()
    arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha desde', 0.02)

    assert campo.escrituras() == [arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026',
                                 arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026']


@pytest.mark.unit
def test_falla_si_el_campo_no_acepta_la_fecha():
    campo = CampoFalso(lecturas=['01/07/2026'])
    with pytest.raises(ValueError) as exc:
        arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha hasta', 0.02)

    assert '03/07/2026' in str(exc.value)
    assert 'fecha hasta' in str(exc.value)


@pytest.mark.unit
@pytest.mark.parametrize('lectura', [None, ''])
def test_no_bloquea_cuando_el_campo_no_se_puede_leer(lectura):
    """Distinguir 'no legible' de 'vacio' no es posible, y tumbar una operacion
    buena por no poder leer un campo seria peor que el fallo del que protege.
    Mismo criterio que nombra_operacion en la captura de contables."""
    campo = CampoFalso(lecturas=[lectura])
    arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha desde', 0.02)

    assert campo.escrituras() == [arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026']


@pytest.mark.unit
def test_no_bloquea_si_get_value_revienta():
    class CampoQueRevienta(CampoFalso):
        def get_value(self, *a, **k):
            raise RuntimeError('no soportado')

    campo = CampoQueRevienta()
    arqueo_tasks._escribir_fecha(campo, '03072026', 'fecha desde', 0.02)

    assert campo.escrituras() == [arqueo_tasks.BORRAR_CAMPO_FECHA, '03072026']


# ---------------------------------------------------------------------------
# El orden: `desde` nunca por encima de `hasta`
# ---------------------------------------------------------------------------

class Filtros:
    """Los dos campos juntos: apunta si en algun momento el rango se invierte,
    que es lo que en SICAL levanta el modal de Error."""

    def __init__(self, desde, hasta, legible=True):
        self.invertido, self.escritas = False, []
        filtros = self

        class Campo(CampoFalso):
            def __init__(self, nombre, valor):
                super().__init__(valor)
                self.nombre = nombre

            def send_keys(self, keys=None, **k):
                super().send_keys(keys, **k)
                if keys != arqueo_tasks.BORRAR_CAMPO_FECHA:
                    filtros.escritas.append((self.nombre, keys))
                    filtros.mirar()
                return self

            def get_value(self, *a, **k):
                return self.valor if legible else None

        self.desde, self.hasta = Campo('desde', desde), Campo('hasta', hasta)

    def mirar(self):
        d, h = (arqueo_tasks._componentes_fecha(c.valor)
                for c in (self.desde, self.hasta))
        self.invertido |= bool(d and h and d > h)

    def escribir(self, fecha):
        arqueo_tasks._escribir_rango_fechas(self.desde, self.hasta, fecha, 0.02)


BLANCO = '  /  /    '


@pytest.mark.unit
@pytest.mark.parametrize('desde, hasta, escrituras', [
    (BLANCO, BLANCO, 2),
    ('01/01/2026', '31/12/2026', 2),
    ('01/01/2026', BLANCO, 2),
    (BLANCO, '05/06/2026', 2),
    ('05/06/2026', '05/06/2026', 2),   # heredada ANTERIOR (31/08/2026)
    ('14/08/2026', '14/08/2026', 2),   # heredada POSTERIOR (el simetrico)
    (' 1/ 7/2026', ' 1/ 7/2026', 2),
    ('31/1 /    ', '31/12/2026', 3),   # a medias: no se sabe, tope
])
def test_el_rango_nunca_se_invierte(desde, hasta, escrituras):
    f = Filtros(desde, hasta)
    f.escribir('01072026')

    assert not f.invertido
    assert f.desde.valor == f.hasta.valor == '01/07/2026'
    assert len(f.escritas) == escrituras


@pytest.mark.unit
def test_si_no_se_pueden_leer_se_ensancha_el_tope_como_antes():
    f = Filtros('05/06/2026', '05/06/2026', legible=False)
    f.escribir('01072026')

    assert f.escritas == [('hasta', arqueo_tasks.FECHA_TOPE_SUPERIOR),
                          ('desde', '01072026'), ('hasta', '01072026')]
    assert not f.invertido


@pytest.mark.unit
def test_falla_si_escribir_un_campo_cambia_el_otro():
    """Lo que busca SICAL es lo que hay al final en los DOS campos."""
    f = Filtros(BLANCO, BLANCO)
    escribir_hasta = f.hasta.send_keys

    def y_estropea_desde(keys=None, **k):
        escribir_hasta(keys, **k)
        f.desde.valor = '01/01/2026'
        return f.hasta

    f.hasta.send_keys = y_estropea_desde
    with pytest.raises(ValueError) as exc:
        f.escribir('01072026')
    assert 'fecha desde' in str(exc.value)


@pytest.mark.unit
def test_no_reaparecen_las_dos_formas_de_escribir_que_no_funcionan():
    """Las dos se probaron y las dos fallan en este control:

    - `{Ctrl}a`: un TMaskEdit de Delphi no lo procesa, asi que el campo se
      quedaria con la fecha anterior y volveria el fallo del 31/08/2026.
    - `{Home}` + digitos: se come el `0` inicial del mes (01/09/2026).
    - `double_click()`: selecciona solo una parte del campo, asi que los
      digitos entran por un punto medio.
    """
    fuente = inspect.getsource(arqueo_tasks._escribir_fecha)
    # Solo el codigo: los comentarios SI las nombran, para explicar por que no
    # se usan.
    codigo = '\n'.join(l for l in fuente.splitlines()
                       if not l.lstrip().startswith('#'))

    assert '{Ctrl}a' not in codigo
    assert '{Home}' not in codigo
    assert 'double_click' not in codigo


# ---------------------------------------------------------------------------
# Ciclo de vida de las ventanas: lo que hace gastos_robot
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_no_se_reutiliza_la_ventana_de_consulta():
    """Reutilizar la ConOpera que hubiera abierta es la causa raiz: la tarea
    heredaba los campos de la anterior, y a veces un modal encima. gastos_robot
    la abre siempre desde el menu y por eso no le pasa."""
    fuente = inspect.getsource(arqueo_tasks._check_for_duplicates)

    assert 'already open, reusing' not in fuente
    assert '_dejar_sical_sin_ventanas_de_consulta()' in fuente
    assert '_abrir_desde_menu(' in fuente
    assert 'abrir_ventana_opcion_en_menu(' in inspect.getsource(
        arqueo_tasks._abrir_desde_menu)


@pytest.mark.unit
def test_las_ventanas_se_cierran_tambien_cuando_falla():
    """Sin `finally`, un fallo deja el modal y FilOpera abiertos y envenena a
    la tarea siguiente: la cadena no se corta sola."""
    fuente = inspect.getsource(arqueo_tasks._check_for_duplicates)

    assert 'finally:' in fuente
    # Una al entrar (estado conocido) y otra al salir (pase lo que pase).
    assert fuente.count('_dejar_sical_sin_ventanas_de_consulta()') >= 2

    # Y los cierres a mano de cada rama desaparecen, o los dos caminos
    # volverian a poder divergir.
    assert "CONSULTA_FORM_PATHS['salir_button']" not in fuente
    assert "FILTROS_FORM_PATHS['cerrar_button']" not in fuente


@pytest.mark.unit
def test_cerrar_una_ventana_comprueba_que_se_fue():
    """`name:"Cerrar"` es ambiguo -- con un modal encima hay dos, y el primero
    en orden de arbol es el del modal. Clicar y dar por cerrada la ventana es
    justo como se quedaba abierta."""
    fuente = inspect.getsource(arqueo_tasks._cerrar_ventana_sical)

    assert '_esperar_cierre' in fuente
    assert '_ventana_abierta' in inspect.getsource(arqueo_tasks._esperar_cierre)
    assert 'TBitBtn' in fuente, 'debe intentar primero el boton real de la ventana'
