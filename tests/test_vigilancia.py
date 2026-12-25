# -*- coding: utf-8 -*-
"""Vigilar en vez de dormir: el arqueo completo contra un SICAL simulado.

`SicalFalso` lleva un reloj virtual: los clics cuestan lo que duerme la
libreria (0,5 s si no se le dice otra cosa) y las ventanas, los dialogos y el
resultado de Consultar tardan lo que diga cada prueba. Reproduce ademas lo que
tumbaba tareas reales en diciembre de 2026: buscar por `path` no reintenta.

No sustituye a un arqueo real: no modela el foco ni el teclado de Delphi.
"""

import re
from types import SimpleNamespace

import pytest

import arqueo_tasks
import sical_ui_utils

ERROR = 'class:"TMessageForm" and name:"Error"'


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        self.t += 0.001
        return self.t

    time = monotonic

    def sleep(self, s):
        self.t += s


class Control:
    def __init__(self, sical, al_pulsar=None, valor='', rect=(0, 0, 1, 1)):
        self.sical, self.al_pulsar, self.valor = sical, al_pulsar, valor
        self.rectangle = rect
        self.ui_automation_control = SimpleNamespace(IsEnabled=True)

    def click(self, *a, wait_time=0.5, **k):
        if self.al_pulsar:
            self.al_pulsar()
        self.sical.reloj.sleep(wait_time)
        return self

    double_click = click

    def send_keys(self, keys=None, interval=0.01, wait_time=0.5,
                  send_enter=False, **k):
        self.sical.reloj.sleep(wait_time * (2 if send_enter else 1))
        if re.fullmatch(r'\d{8}', keys or ''):
            if self.sical.pierde_digitos:
                self.sical.pierde_digitos -= 1
                self.valor = f'{keys[:2]}/{keys[2]} /    '
                return self
            self.valor = f'{keys[:2]}/{keys[2:4]}/{keys[4:]}'
        return self

    def get_value(self, *a, **k):
        return self.valor() if callable(self.valor) else self.valor


class Modal(Control):
    def __init__(self, sical, ventana, botones):
        super().__init__(sical)
        self.ventana, self.botones = ventana, botones

    def iter_children(self, **k):
        return iter(())

    def find(self, locator, **k):
        for nombre, accion in self.botones.items():
            if f'name:"{nombre}"' in locator or 'name:' not in locator:
                return Control(self.sical, lambda a=accion: self._pulsa(a))
        return None

    def _pulsa(self, accion):
        self.ventana.modal = None
        if accion:
            accion()


class Ventana(Control):
    def __init__(self, sical, clave):
        super().__init__(sical)
        self.clave, self.modal, self.modal_en = clave, None, 0
        self.campos = {
            arqueo_tasks.FILTROS_FORM_PATHS[c]: Control(sical, valor=v)
            for c, v in zip(('fecha_desde', 'fecha_hasta'), sical.fechas)}

    def foreground_window(self):
        return self

    def poner_modal(self, nombre, botones, tarda=0.0):
        self.modal = Modal(self.sical, self, botones)
        self.modal.nombre = nombre
        self.modal_en = self.sical.reloj.t + tarda

    def find(self, locator, search_depth=8, timeout=10.0, raise_error=True, **k):
        fin = self.sical.reloj.t + timeout
        while True:
            c = self._busca(locator)
            if c:
                return c
            # Por path la libreria no reintenta aunque se le pase timeout.
            if 'path:' in locator or self.sical.reloj.t >= fin:
                break
            self.sical.reloj.sleep(0.05)
        if raise_error:
            raise arqueo_tasks.windows.ElementNotFound(locator)
        return None

    def find_many(self, locator, **k):
        if 'TDBEdit' in locator:
            return [Control(self.sical, rect=(x, y, x, y))
                    for x in (0, 900) for y in (10, 50)]
        return [Control(self.sical, valor=self.sical.num_orden, rect=(0, 5, 0, 0))]

    def _busca(self, loc):
        s = self.sical
        modal = self.modal if self.modal and s.reloj.t >= self.modal_en else None
        if 'TMessageForm' in loc:
            pide = re.search(r'name:"(\w+)"', loc)
            return modal if modal and (not pide or pide[1] == modal.nombre) else None
        if 'class:"TButton"' in loc:
            if not modal:
                return None
            nombre = re.search(r'name:"(\w+)"', loc)
            nombre = nombre[1] if nombre else 'Yes'
            return modal.find(f'name:"{nombre}"') if nombre in modal.botones else None
        if 'name:"Salir"' in loc:
            return (Control(s, lambda: s.cerrar(self.clave))
                    if self.clave != 'filtros' else None)
        if 'name:"Cerrar"' in loc:
            return Control(s, lambda: s.cerrar(self.clave))
        if modal and 'path:' in loc:
            return None    # el modal desplaza todos los path
        if 'name:"Filtros"' in loc:
            return Control(s, lambda: s.abrir('filtros'))
        if 'name:"Consultar"' in loc:
            return Control(s, s.consultar)
        if loc == arqueo_tasks.FILTROS_FORM_PATHS['num_registros']:
            return Control(s, valor=s.registros_visibles)
        if 'name:"Nuevo"' in loc:
            return Control(s, s.nuevo)
        if 'name:"Validar"' in loc:
            return Control(s, s.validar)
        if '3|3|1' in loc:
            return Control(s, valor='180')
        return self.campos.setdefault(loc, Control(s))


class SicalFalso:
    ElementNotFound = arqueo_tasks.windows.ElementNotFound

    def __init__(self, abre=2.0, dialogo=0.2, consulta=0.5, registros=0,
                 responde=True, no_abre=(), pierde_digitos=0,
                 fechas=('01/01/2026', '31/12/2026')):
        self.reloj = Reloj()
        self.abre, self.dialogo, self.consulta = abre, dialogo, consulta
        self.registros, self.responde, self.no_abre = registros, responde, no_abre
        self.ventanas, self.consultado_en = {}, None
        self.pierde_digitos, self.fechas = pierde_digitos, fechas
        self.nuevos, self.validadas, self.orden = 0, 0, ''

    def abrir(self, clave):
        if clave not in self.no_abre:
            self.ventanas[clave] = (self.reloj.t + self.abre, Ventana(self, clave))

    def cerrar(self, clave):
        self.ventanas.pop(clave, None)

    def find_windows(self, patron, timeout=None, **k):
        self.reloj.sleep(0.05)
        for clave, (desde, v) in self.ventanas.items():
            if arqueo_tasks.SICAL_WINDOWS[clave] == patron and self.reloj.t >= desde:
                return [v]
        return []

    def find_window(self, patron, timeout=10.0, wait_time=0.5, **k):
        fin = self.reloj.t + timeout
        while True:
            vs = self.find_windows(patron)
            if vs:
                self.reloj.sleep(wait_time)
                return vs[0]
            if self.reloj.t >= fin:
                return None

    def menu(self, ruta, rapido=True):
        self.reloj.sleep(1.0)
        clave = {v: k for k, v in arqueo_tasks.SICAL_MENU_PATHS.items()}[ruta]
        self.abrir(clave)
        return True

    def consultar(self):
        if not self.responde:
            return
        self.consultado_en = self.reloj.t + self.consulta
        if not self.registros:
            self.ventanas['filtros'][1].poner_modal('Error', {'OK': None},
                                                    self.consulta)

    def registros_visibles(self):
        ya = self.consultado_en and self.reloj.t >= self.consultado_en
        return str(self.registros) if ya and self.registros else ''

    def nuevo(self):
        self.nuevos += 1
        self.ventanas['arqueo'][1].poner_modal('Confirm', {'Yes': None, 'No': None},
                                               self.dialogo)

    def validar(self):
        v = self.ventanas['arqueo'][1]

        def graba():
            self.validadas += 1
            v.poner_modal('Information', {'OK': adjuntar}, self.dialogo)

        def adjuntar():
            v.poner_modal('Confirm', {'Yes': None, 'No': numera}, self.dialogo)

        def numera():
            self.orden, self.orden_en = '26001999', self.reloj.t + self.dialogo

        v.poner_modal('Confirm', {'Yes': graba, 'No': None}, self.dialogo)

    def num_orden(self):
        return self.orden if self.orden and self.reloj.t >= self.orden_en else ''


OPERACION = {'tipo': 'arqueo', 'detalle': {
    'fecha': '18122026', 'caja': '207', 'tercero': '43000000M',
    'naturaleza': '4', 'texto_sical': [{'tcargo': 'PRUEBA _FIN'}],
    'aplicaciones': [{'year': '2026', 'economica': '32905', 'importe': 180}]}}


@pytest.fixture
def ejecutar(monkeypatch):
    def _ejecutar(**k):
        sical = SicalFalso(**k)
        eventos = []
        monkeypatch.setattr(sical_ui_utils, 'windows', sical)
        monkeypatch.setattr(sical_ui_utils, 'time', sical.reloj)
        monkeypatch.setattr(arqueo_tasks, 'windows', sical)
        monkeypatch.setattr(arqueo_tasks, 'time', sical.reloj)
        monkeypatch.setattr(arqueo_tasks, 'abrir_ventana_opcion_en_menu', sical.menu)
        monkeypatch.setattr(arqueo_tasks.run_trace, 'event',
                            lambda n, **c: eventos.append((n, c)))
        inicio = sical.reloj.t
        r = arqueo_tasks.operacion_arqueo(OPERACION, 'sim', doc_mode='deferred')
        return SimpleNamespace(r=r, sical=sical, eventos=eventos,
                               segundos=sical.reloj.t - inicio)
    return _ejecutar


@pytest.mark.unit
@pytest.mark.parametrize('abre, dialogo, consulta', [
    (0.0, 0.0, 0.0),
    (2.0, 0.2, 0.5),
    (12.0, 3.0, 8.0),    # dialogos mas lentos que la pausa de 0,5 s antigua
])
def test_contabiliza_una_vez_vaya_rapido_o_lento(ejecutar, abre, dialogo, consulta):
    e = ejecutar(abre=abre, dialogo=dialogo, consulta=consulta)

    assert e.r.status == arqueo_tasks.OperationStatus.COMPLETED, e.r.error
    assert e.r.num_operacion == '26001999'
    assert e.sical.nuevos == 1
    assert e.sical.validadas == 1
    assert e.sical.ventanas == {}


@pytest.mark.unit
@pytest.mark.parametrize('consulta', [0.0, 0.5, 8.0])
def test_un_duplicado_para_antes_de_abrir_arqueo(ejecutar, consulta):
    e = ejecutar(registros=3, consulta=consulta)

    assert e.r.status == arqueo_tasks.OperationStatus.P_DUPLICATED
    assert e.r.similiar_records_encountered == 3
    assert e.r.duplicate_confirmation_token
    assert e.sical.nuevos == e.sical.validadas == 0
    assert e.sical.ventanas == {}


@pytest.mark.unit
def test_sin_resultado_de_consultar_no_se_contabiliza(ejecutar):
    """Ni aviso ni registros: no se sabe si hay duplicado."""
    e = ejecutar(responde=False)

    assert e.r.status == arqueo_tasks.OperationStatus.FAILED
    assert 'Consultar no dio' in e.r.error
    assert e.sical.nuevos == e.sical.validadas == 0
    assert e.sical.ventanas == {}


@pytest.mark.unit
@pytest.mark.parametrize('clave', ['consulta', 'filtros', 'arqueo'])
def test_una_ventana_que_no_abre_falla_con_plazo(ejecutar, clave):
    e = ejecutar(no_abre=(clave,))

    assert e.r.status == arqueo_tasks.OperationStatus.FAILED
    assert e.sical.validadas == 0
    assert e.segundos < 60


@pytest.mark.unit
def test_una_fecha_a_medias_se_reescribe(ejecutar):
    e = ejecutar(pierde_digitos=1)
    assert e.r.status == arqueo_tasks.OperationStatus.COMPLETED, e.r.error


@pytest.mark.unit
def test_si_la_fecha_no_entra_no_se_contabiliza(ejecutar):
    e = ejecutar(pierde_digitos=99)

    assert e.r.status == arqueo_tasks.OperationStatus.FAILED
    assert 'no se pudo escribir' in e.r.error
    assert e.sical.consultado_en is None
    assert e.sical.nuevos == e.sical.validadas == 0
    assert e.sical.ventanas == {}


@pytest.mark.unit
def test_cada_cierre_queda_cronometrado(ejecutar):
    cierres = [c for n, c in ejecutar().eventos if n == 'cierre']

    assert [(c['ventana'], c['boton']) for c in cierres] == [
        ('Filtros', 'cerrar'), ('Consulta', 'salir'), ('Arqueo', 'salir')]


@pytest.mark.unit
def test_cada_apertura_queda_cronometrada(ejecutar):
    e = ejecutar(abre=4.0)

    aperturas = {c['ventana']: c for n, c in e.eventos if n == 'apertura'}
    assert set(aperturas) == {'consulta', 'filtros', 'arqueo'}
    for c in aperturas.values():
        assert 3.8 <= c['aparece_s'] <= c['lista_s'] <= 4.5


@pytest.mark.unit
def test_cada_campo_del_panel_queda_cronometrado(ejecutar):
    panel = [c for n, c in ejecutar().eventos if n == 'panel']

    assert len(panel) == 1
    for campo in ('fecha', 'caja', 'expediente', 'tercero', 'naturaleza',
                  'descripcion'):
        assert {f'buscar_{campo}', f'escribir_{campo}'} <= set(panel[0])


@pytest.mark.unit
def test_vigilar_aguanta_errores_mientras_la_ventana_se_abre(monkeypatch):
    monkeypatch.setattr(sical_ui_utils, 'time', Reloj())
    intentos = []

    def condicion():
        intentos.append(1)
        if len(intentos) < 3:
            raise RuntimeError('UIA a medias')
        return 'lista'

    assert sical_ui_utils.vigilar(condicion, timeout=5) == 'lista'
    assert sical_ui_utils.vigilar(lambda: None, timeout=1) is None


# ---------------------------------------------------------------------------
# El menu: arbol plano, como el real (leido el 25/12/2026)
# ---------------------------------------------------------------------------

RUTA_ARQUEO = arqueo_tasks.SICAL_MENU_PATHS['arqueo']
RUTA_CONSULTA = arqueo_tasks.SICAL_MENU_PATHS['consulta']

# (nombre, nivel). La hoja de Arqueo aparece antes, repetida en otra rama.
MENU = [
    ('GASTOS', 0), ('OPERACIONES DE PRESUPUESTO CORRIENTE', 1),
    ('INGRESOS', 0), (RUTA_ARQUEO[-1], 1),
    ('TESORERIA', 0), ('GESTION DE PAGOS', 1),
    ('PROCESO DE ORDENACION Y PAGO', 2), ('GESTION DE COBROS', 1),
    ('ARQUEOS. APLICACION DIRECTA', 2), (RUTA_ARQUEO[-1], 3),
    ('CONSULTAS AVANZADAS', 0), ('CONSULTA DE OPERACIONES', 1),
]


class ItemMenu:
    ControlTypeName = 'TreeItemControl'

    def __init__(self, menu, i):
        self.menu, self.i, (self.Name, self.nivel) = menu, i, MENU[i]

    @property
    def BoundingRectangle(self):
        filas = self.menu.filas()
        if self.i not in filas[:self.menu.caben]:
            return SimpleNamespace(left=0, right=0, top=0, bottom=0)
        y = filas.index(self.i) * 16
        return SimpleNamespace(left=0, right=100, top=y, bottom=y + 16)

    def SendKeys(self, tecla, waitTime=0.5):
        assert not self.menu.tapado, 'teclas enviadas a otro programa'
        self.menu.teclas.append((tecla, self.Name))
        if tecla == '{ADD}':
            self.menu.abiertas.add(self.i)
        else:
            self.menu.abiertas.discard(self.i)

    def DoubleClick(self, simulateMove=True, waitTime=0.5):
        assert self.BoundingRectangle.bottom, 'doble clic en un item no visible'
        assert not self.menu.tapado, 'doble clic en otro programa'
        self.menu.pulsado = self.i


class MenuFalso:
    """Con `tapado`, otro programa esta delante y Windows ignora ese numero de
    peticiones de traer SICAL al frente."""

    MENU, OTRA = 10, 99      # manejadores de ventana

    def __init__(self, abiertas=(), caben=20, tapado=0):
        self.tapado = tapado
        self.caben, self.teclas, self.pulsado = caben, [], None
        self.items = [ItemMenu(self, i) for i in range(len(MENU))]
        self.abiertas = {i for i, (n, _) in enumerate(MENU) if n in abiertas}

    def filas(self):
        visibles, padres = [], []
        for i, (_, nivel) in enumerate(MENU):
            padres = padres[:nivel]
            if all(p in self.abiertas for p in padres):
                visibles.append(i)
            padres.append(i)
        return visibles

    def foreground_window(self):
        self.tapado = max(0, self.tapado - 1)

    def delante(self, *punto):
        return self.OTRA if self.tapado else self.MENU

    def find(self, locator, **k):
        return SimpleNamespace(ui_automation_control=SimpleNamespace(
            NativeWindowHandle=self.MENU, SetFocus=lambda: None,
            GetChildren=lambda: self.items,
            BoundingRectangle=SimpleNamespace(top=0, bottom=self.caben * 16)))


@pytest.fixture
def abrir(monkeypatch):
    def _abrir(menu, ruta, **k):
        eventos = []
        reloj = Reloj()
        monkeypatch.setattr(sical_ui_utils, 'time', reloj)
        monkeypatch.setattr(arqueo_tasks, 'time', reloj)
        monkeypatch.setattr(arqueo_tasks.windows, 'find_window',
                            lambda *a, **kw: menu)
        for nombre, falso in (
                ('ventana_en_punto', lambda x, y: menu.delante(x, y)),
                ('ventana_activa', lambda: menu.delante()),
                ('proceso_de', lambda h: h),
                ('nombre_ventana', lambda h: 'Otro programa')):
            monkeypatch.setattr(arqueo_tasks, nombre, falso)
        monkeypatch.setattr(arqueo_tasks.run_trace, 'event',
                            lambda n, **c: eventos.append(c))
        return arqueo_tasks.abrir_ventana_opcion_en_menu(ruta, **k), eventos[-1]['camino']
    return _abrir


@pytest.mark.unit
def test_menu_directo_no_toca_el_arbol(abrir):
    menu = MenuFalso(abiertas=RUTA_ARQUEO[:-1])
    assert abrir(menu, RUTA_ARQUEO) == (True, 'directo')
    assert menu.teclas == []
    assert menu.pulsado == 9


@pytest.mark.unit
def test_menu_despliega_solo_la_rama_que_falta(abrir):
    """El caso del 25/12/2026: Consulta a la vista y Arqueo plegado (8,1 s)."""
    menu = MenuFalso(abiertas=RUTA_CONSULTA[:-1])
    assert abrir(menu, RUTA_ARQUEO) == (True, 'rama')
    assert menu.teclas == [('{ADD}', n) for n in RUTA_ARQUEO[:-1]]
    # Y las dos quedan a la vista: la siguiente tarea va directa.
    assert abrir(menu, RUTA_CONSULTA) == (True, 'directo')
    assert abrir(menu, RUTA_ARQUEO) == (True, 'directo')


@pytest.mark.unit
def test_menu_pliega_todo_si_la_rama_no_cabe(abrir):
    menu = MenuFalso(abiertas=('GASTOS', 'INGRESOS', 'GESTION DE PAGOS'), caben=8)
    assert abrir(menu, RUTA_ARQUEO) == (True, 'completo')
    assert menu.pulsado == 9


@pytest.mark.unit
def test_menu_sin_rapido_va_al_completo(abrir):
    menu = MenuFalso(abiertas=RUTA_ARQUEO[:-1])
    assert abrir(menu, RUTA_ARQUEO, rapido=False) == (True, 'completo')


@pytest.mark.unit
def test_menu_no_confunde_la_hoja_repetida_en_otra_rama(abrir):
    menu = MenuFalso(abiertas=('INGRESOS',))
    assert abrir(menu, RUTA_ARQUEO)[0]
    assert menu.pulsado == 9


@pytest.mark.unit
def test_menu_no_pulsa_nada_si_la_hoja_no_llega_a_verse(abrir):
    menu = MenuFalso(caben=2)
    assert abrir(menu, RUTA_ARQUEO) == (False, None)
    assert menu.pulsado is None


@pytest.mark.unit
@pytest.mark.parametrize('abiertas, camino', [
    (RUTA_ARQUEO[:-1], 'directo'), ((), 'rama')])
def test_menu_tapado_se_trae_al_frente_antes_de_tocar(abrir, abiertas, camino):
    """25/12/2026: el doble clic no abrio Consulta y se perdieron 17 s."""
    menu = MenuFalso(abiertas=abiertas, tapado=2)
    assert abrir(menu, RUTA_ARQUEO) == (True, camino)
    assert menu.pulsado == 9


@pytest.mark.unit
@pytest.mark.parametrize('abiertas', [RUTA_ARQUEO[:-1], ()])
def test_menu_que_sigue_tapado_no_se_toca(abrir, abiertas):
    menu = MenuFalso(abiertas=abiertas, tapado=10 ** 6)
    with pytest.raises(arqueo_tasks.SicalTapado, match='Otro programa'):
        abrir(menu, RUTA_ARQUEO)
    assert menu.pulsado is None and menu.teclas == []


@pytest.mark.unit
def test_menu_en_otro_escritorio_lo_dice(abrir, monkeypatch):
    monkeypatch.setattr(arqueo_tasks, 'en_otro_escritorio', lambda t: True)
    with pytest.raises(arqueo_tasks.SicalTapado, match='otro escritorio'):
        abrir(None, RUTA_ARQUEO)


@pytest.mark.unit
@pytest.mark.parametrize('en_la_apertura', [1, 2])   # Consulta, Arqueo
def test_sical_tapado_falla_sin_contabilizar(ejecutar, monkeypatch,
                                             en_la_apertura):
    veces = []
    original = arqueo_tasks._abrir_desde_menu

    def tapado(*a, **k):
        veces.append(a)
        if len(veces) == en_la_apertura:
            raise arqueo_tasks.SicalTapado('delante esta "Otro programa"')
        return original(*a, **k)

    monkeypatch.setattr(arqueo_tasks, '_abrir_desde_menu', tapado)
    e = ejecutar()

    assert e.r.status == arqueo_tasks.OperationStatus.FAILED
    assert 'Otro programa' in e.r.error
    assert len(veces) == en_la_apertura
    assert e.sical.nuevos == e.sical.validadas == 0
    assert e.sical.ventanas == {}
