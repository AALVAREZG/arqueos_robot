# Standard library imports
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Dict, Any, Optional, Callable

# Third-party imports
from robocorp import windows
from robocorp.tasks import task

# Optional task callback for GUI integration (progress updates)
TASK_CALLBACK: Optional[Callable] = None

# Latido a RabbitMQ (spec §6.3). Va en una ranura APARTE de TASK_CALLBACK, no
# compartiendola: la GUI registra la suya en arqueos_gui.py y el consumidor
# registra el latido, y con una sola ranura el ultimo en llegar borraba al
# otro. Dos ranuras y un unico `notify_step` que llama a las dos.
HEARTBEAT_CALLBACK: Optional[Callable] = None


def set_task_callback(callback: Optional[Callable] = None):
    """Set the task callback function for GUI integration."""
    global TASK_CALLBACK
    TASK_CALLBACK = callback


def set_heartbeat_callback(callback: Optional[Callable] = None):
    """Registra el publicador de latidos del consumidor."""
    global HEARTBEAT_CALLBACK
    HEARTBEAT_CALLBACK = callback


# Marca del paso anterior, para poder decir cuanto tardo cada uno.
_ultimo_paso = {'t': None, 'nombre': None}


def notify_step(step: str, **kwargs) -> None:
    """
    Un paso del robot: a la GUI local, a RabbitMQ y al rastro en disco.

    Publicarlo da tres cosas de golpe (spec §6.3): el timeout por silencio
    -que deja de matar tareas vivas-, el progreso real en el Task Monitor y
    los tiempos por fase en vivo. Nunca lanza: un latido perdido no puede
    tumbar una operacion contable.

    En el rastro cada paso lleva **cuanto tardo el anterior**. Es lo que
    convierte una lista de pasos en un diagnostico: sin esa cifra se ve que el
    robot llego hasta cierto punto, con ella se ve donde se quedo parado.
    """
    ahora = time.time()
    previo = _ultimo_paso['t']
    run_trace.event(
        'step', step=step,
        paso_anterior=_ultimo_paso['nombre'],
        segundos_del_anterior=None if previo is None else round(ahora - previo, 3),
        **kwargs)
    _ultimo_paso['t'] = ahora
    _ultimo_paso['nombre'] = step

    if TASK_CALLBACK:
        try:
            TASK_CALLBACK('step', step=step, **kwargs)
        except Exception:  # noqa: BLE001
            pass
    if HEARTBEAT_CALLBACK:
        try:
            HEARTBEAT_CALLBACK(step, **kwargs)
        except Exception:  # noqa: BLE001
            pass


###########
### ARQUEO 1.5
## se pretende hacer uso de rabbitMq para la comunicación entre los procesos
###########

partidas_cuentaPG = {
    '130'   : '727', #IAE
    '300'   : '740', #SERVICIO ABAST AGUA
    '302'   : '740', #SERVICIO DE BASURAS      
    '32900' : '740', #TASAS CEMENTERIO
    '32901' : '740', #PISCINA MUNICIPAL
    '32905' : '740', #TASAS GIMNASIO MUNICIPAL
    '325'   : '740', #TASAS EXPED. DOCUMENTOS
    '332'   : '742', #TOPV EMPRESAS SUMINISTRADORAS
    '389'   : '775', #REINTEGROS
    '399'   : '777', #OTROS INGRESOS DIVERSOS
    '42000' : '7501', #PIE. PARTICIP TRIB ESTADO
    '45000' : '7501', #PATRICA
    '45002' : ['9411', '24000014'], #SUBVENCION GUARDERIA MUNICIPAL
    '290'   : '733', #ICIO OBRAS
    '549'   : '776', #OTRAS RENTAS BIENES INMUEBLES
    '20104' : '561', #FIANZA OBRAS
    '30012' : '554', #INGRESOS CTAS OP PEND APLICACION
    '30016' : '554', #INGRESOS AGENTES RECAUDADORES PEND APLICACION
}

ROBOT_DIR = Path(__file__).parent.absolute()
DATA_FOLDER_NAME = 'data'
DATA_DIR = os.path.join(ROBOT_DIR, DATA_FOLDER_NAME)
PENDING_DIR = os.path.join(DATA_DIR, 'pending')
PROCESSED_DIR = os.path.join(DATA_DIR, 'processed')
FAILED_DIR = os.path.join(DATA_DIR, 'z_failed')

# SICAL Window Patterns
SICAL_WINDOWS = {
    'main_menu': 'regex:.*FMenuSical',
    'arqueo': 'regex:.*SICAL II 4.2 mtec40',
    'ado220': 'regex:.*SICAL II 4.2 new30',
    'pmp450': 'regex:.*SICAL II 4.2 new30',  # TODO: Update when PMP450 window pattern is known
    'consulta': 'regex:.*SICAL II 4.2 ConOpera',
    'tesoreria': 'regex:.*SICAL II 4.2 TesPagos',
    'filtros': 'regex:.*SICAL II 4.2 FilOpera',
    'confirm_dialog': 'regex:.*Confirm',
    'information_dialog': 'regex:.*Information',
    'error_dialog': 'regex:.*mtec40',
    'visual_documentos': 'regex:.*Visualizador de Documentos de SICAL v2',
    'print_dialog': 'regex:.*Imprimir',
}

# SICAL Menu Paths
SICAL_MENU_PATHS = {
    'ado220': ('GASTOS', 'OPERACIONES DE PRESUPUESTO CORRIENTE'),
    'pmp450': ('GASTOS', 'OPERACIONES DE PRESUPUESTO CORRIENTE'),  # TODO: Verify actual path for PMP450
    'consulta': ('CONSULTAS AVANZADAS', 'CONSULTA DE OPERACIONES'),
    'tesoreria_pagos': ('TESORERIA', 'GESTION DE PAGOS', 'PROCESO DE ORDENACION Y PAGO'),
    'arqueo': ('TESORERIA', 'GESTION DE COBROS', 'ARQUEOS. APLICACION DIRECTA',
               'TRATAMIENTO INDIVIDUALIZADO/RESUMEN'),
}

# =============================================================================
# CONSULTA OPERATION PATHS - UI element locators for consultation window
# =============================================================================

CONSULTA_FORM_PATHS = {
    'id_operacion': 'class:"TEdit" and path:"1|38"',
    'imprimir_button': 'class:"TBitBtn" and name:"Imprimir"',
    'estado_documento': 'class:"TEdit" and path:"1|3"',
    'filtros_button': 'class:"TBitBtn" and name:"Filtros"',
    'salir_button': 'class:"TBitBtn" and name:"Salir"',
}

# =============================================================================
# FILTROS OPERATION PATHS - UI element locators for filters window
# =============================================================================

FILTROS_FORM_PATHS = {
    'arqueos_option': 'class:"TGroupButton" and name:"Arqueos"',
    'tercero': 'class:"TEdit" and path:"2|29"',
    'fecha_desde': 'control:"EditControl" and path:"2|24"',
    'fecha_hasta': 'control:"EditControl" and path:"2|17"',
    'funcional': 'class:"TEdit" and path:"2|34"',
    'economica': 'class:"TEdit" and path:"2|33"',
    'importe_desde': 'class:"TEdit" and path:"2|5"',
    'importe_hasta': 'class:"TEdit" and path:"2|4"',
    'caja': 'class:"Edit" and path:"2|15|1"',
    'consultar_button': 'class:"TBitBtn" and name:"Consultar"',
    'num_registros': 'class:"TEdit" and path:"1|1|2"',
    'texto_operacion': 'class:"TEdit" and path:"2|14"',
    'cerrar_button': 'control:"ButtonControl" and name:"Cerrar"',
}


# =============================================================================
# VISUAL DOCUMENTOS PATHS - UI element locators for document viewer
# =============================================================================

VISUAL_DOCUMENTOS_PATHS = {
    'imprimir_button': 'class:"TBitBtn" and path:"2|2|7"',
    'guardar_pdf_button': 'class:"TBitBtn" and path:"2|2|3"',
    'salir_button': 'class:"TBitBtn" and path:"2|2|6"',
}


# Common Dialog Paths
COMMON_DIALOG_PATHS = {
    'ok_button': 'path:"1|1"',
    'yes_button': 'path:"1|2"',
    'no_button': 'path:"1|3"'
}


# Modo de documento: lo decide el productor y viaja en el mensaje (spec §4).
import document_mode
import run_trace

# Centralized phase-oriented logging (see logging_setup.py).
from logging_setup import (
    get_logger, configure_logging, phase as log_phase, ok as log_ok,
    warn as log_warn, fail as log_fail, detail as log_detail,
)

configure_logging()  # idempotent; entrypoints may also call it
arqueo_logger = get_logger(__name__)

# Plazos maximos de lo que se vigila: se sigue en cuanto aparece.
PLAZO_VENTANA = 15.0
PLAZO_DIALOGO = 10.0
PLAZO_CONSULTA = 15.0   # resultado de Consultar
PLAZO_VALIDAR = 30.0    # SICAL graba la operacion entre el Yes y el OK

BOTON_NUEVO = 'class:"TBitBtn" and name:"Nuevo"'
BOTON_CONFIRMAR_NUEVO = 'class:"TButton" and path:"1|2"'

# Finalization flag constant
FINALIZE_SUFFIX = '_FIN'

from sical_ui_utils import (
    PAUSA_CLIC, vigilar, vigilar_control, vigilar_ventana, wait_for_window,
    SicalTapado,
    en_otro_escritorio,
    nombre_ventana,
    poner_delante,
    proceso_de,
    ventana_activa,
    ventana_en_punto,
)

def check_finalize_flag(texto: str) -> tuple:
    """
    Check if operation text ends with finalize flag and extract clean text.

    Args:
        texto: Operation text that may contain _FIN suffix

    Returns:
        Tuple of (cleaned_text, should_finalize)
    """
    if texto and texto.endswith(FINALIZE_SUFFIX):
        return texto[:-len(FINALIZE_SUFFIX)].strip(), True
    return texto, False

# 1. First, make the Enum JSON-serializable
class OperationStatus(Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    INCOMPLETED = "INCOMPLETED"
    FAILED = "FAILED"
    P_DUPLICATED = "P_DUPLICATED"  # Possible duplicate detected

    def to_json(self):
        """Convert enum to string for JSON serialization"""
        return self.value

# 2. Create a custom JSON encoder
class OperationEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, OperationStatus):
            return obj.value
        if isinstance(obj, OperationResult):
            return {
                'status': obj.status.value,
                'init_time': obj.init_time,
                'end_time': obj.end_time,
                'duration': obj.duration,
                'error': obj.error,
                'num_operacion': obj.num_operacion,
                'total_operacion': obj.total_operacion,
                'suma_aplicaciones': obj.suma_aplicaciones,
                'sical_is_open': obj.sical_is_open,
                'similiar_records_encountered': obj.similiar_records_encountered,
                'duplicate_details': obj.duplicate_details,
                'duplicate_check_metadata': obj.duplicate_check_metadata,
                'duplicate_confirmation_token': obj.duplicate_confirmation_token,
                'duplicate_token_expires_at': obj.duplicate_token_expires_at,
                'capture_status': obj.capture_status,
                'capture_error': obj.capture_error
            }
        return super().default(obj)

@dataclass
class OperationResult:
    status: OperationStatus
    init_time: str
    end_time: Optional[str] = None
    duration: Optional[str] = None
    error: Optional[str] = None
    num_operacion: Optional[str] = None
    total_operacion: Optional[float] = None
    suma_aplicaciones: Optional[float] = None
    sical_is_open: bool = False
    similiar_records_encountered: int = 0
    # Duplicate detection details (populated when status is P_DUPLICATED)
    duplicate_details: Optional[list] = field(default_factory=list)
    duplicate_check_metadata: Optional[dict] = field(default_factory=dict)
    # Confirmation token the producer must send back to force_create. Without
    # these two fields sical-robot has nothing to store, and its "Confirm
    # duplicate" action fails with "No duplicate confirmation token found".
    duplicate_confirmation_token: Optional[str] = None
    duplicate_token_expires_at: Optional[float] = None
    # Attachment-finalization ack (None when the task carried no attachment).
    # Contable-document capture ack (spec v2). The captured PDF itself is
    # carried out-of-band on the result message, not in this dataclass.
    capture_status: Optional[str] = None  # 'CAPTURED' | 'FAILED'
    capture_error: Optional[str] = None

class SicalWindowManager:
    def __init__(self):
        self.ventana_arqueo = None

    def find_arqueo_window(self, timeout: float = 5.0):
        return vigilar_ventana(SICAL_WINDOWS['arqueo'], BOTON_NUEVO, timeout)

    def close_window(self):
        if self.ventana_arqueo:
            try:
                boton_cerrar = self.ventana_arqueo.find('name:"Cerrar"', search_depth=8, raise_error=False)
                if boton_cerrar:
                    boton_cerrar.click()
                    self.ventana_arqueo.find('class:"TButton" and name:"No"').click()
            except Exception as e:
                arqueo_logger.exception("Error closing window: %s", str(e))

def _validate_force_create(operation_data: Dict[str, Any],
                           detalle: Dict[str, Any],
                           result: OperationResult) -> OperationResult:
    """
    Validate a force_create request before opening any SICAL window.

    force_create means the duplicate check is deliberately skipped, so it is
    only honoured when accompanied by a valid single-use token issued by a
    prior Phase 1 check on this same operation. An invalid or missing token
    fails the operation rather than silently falling back to creating it.

    Args:
        operation_data: Full operation dict (carries the token at its root)
        detalle: The untransformed operation detail the token is bound to
        result: Current operation result

    Returns:
        The result, set to FAILED when validation does not pass
    """
    from sical_security import get_confirmation_manager, audit_log_force_create

    token_id = operation_data.get('duplicate_confirmation_token')

    is_valid, error_msg = get_confirmation_manager().validate_token(token_id, detalle)
    audit_log_force_create({**detalle,
                            'duplicate_confirmation_token': token_id},
                           is_valid, error_msg)

    if not is_valid:
        log_fail(arqueo_logger, 'SECURITY', f'invalid force_create: {error_msg}')
        result.status = OperationStatus.FAILED
        result.error = f'Security validation failed: {error_msg}'
        return result

    return result


# =============================================================================
# CAMPOS DE FECHA DE LA VENTANA DE FILTROS (FilOpera)
# =============================================================================
#
# SICAL valida el rango al salir de `fecha_desde`: si la fecha que se escribe
# es POSTERIOR a la `fecha_hasta` que el campo ya tenia, levanta un modal de
# Error y bloquea la consulta. Y ese modal se cuela como hijo 1 de la ventana,
# desplazando todos los `path:"2|N"` a `3|N`, asi que la busqueda siguiente
# (justamente `fecha_hasta`, 2|17) agota 10 s y se reporta un `path` en vez
# del mensaje de SICAL. Ocho de los nueve fallos del 31/08/2026 son eso.
#
# Pasaba porque FilOpera se REUTILIZABA y conservaba la fecha de la tarea
# anterior. Desde el 01/09/2026 se abre siempre nueva, pero no se da por hecho
# lo que trae: se LEEN los dos campos y se elige el orden (`_orden_de_fechas`).
# Un orden fijo no vale: falla en uno de los dos casos, fecha nueva anterior o
# posterior a la que habia.
#
# Si no se entiende lo que hay, se ENSANCHA PRIMERO Y SE ESTRECHA DESPUES, que
# es correcto en los dos casos a costa de una escritura mas:
#
#   1. `hasta` = 31/12/2099   -> cualquier `desde` heredado es <= ese tope
#   2. `desde` = fecha        -> <= 31/12/2099
#   3. `hasta` = fecha        -> == `desde`
#
# VACIAR los campos no es una salida: `{Ctrl}a` no lo procesa un TMaskEdit de
# Delphi. La escritura va con ocho retrocesos por delante, que es lo unico que
# deja el cursor en la primera posicion de la mascara; ver `_escribir_fecha`.


def _fecha_solo_digitos(fecha: Any, etiqueta: str) -> str:
    """Normaliza a los 8 digitos DDMMAAAA que espera la mascara.

    El productor ya publica la fecha sin barras (`sanitizeArqueoFecha`), asi
    que esto es cinturon: si algun dia vuelve a llegar con separadores por un
    camino nuevo, se para aqui con el valor delante en vez de mascarse contra
    la mascara.
    """
    digitos = re.sub(r'\D', '', str(fecha if fecha is not None else ''))
    if len(digitos) != 8:
        raise ValueError(
            f'{etiqueta}: se esperaban 8 digitos DDMMAAAA y llego "{fecha}"')
    return digitos


def _fecha_con_barras(digitos: str) -> str:
    """DDMMAAAA -> DD/MM/AAAA, que es como lo devuelve el campo al leerlo."""
    return f'{digitos[0:2]}/{digitos[2:4]}/{digitos[4:8]}'


# Tope superior provisional del paso 1. Cualquier fecha de un arqueo real es
# anterior, que es lo unico que se le pide.
FECHA_TOPE_SUPERIOR = '31122099'

# Ocho retrocesos: una por cada posicion de digito de la mascara DD/MM/AAAA.
# Se construye repitiendo `{BACK}` en vez de usar la forma con contador
# (`{BACK 8}`) para no depender de como la parsea la libreria.
BORRAR_CAMPO_FECHA = '{BACK}' * 8


def _componentes_fecha(leido: Optional[str]) -> Optional[tuple]:
    """Lo que dice un campo de fecha: (año, mes, dia), () si esta en blanco, o
    None si no se entiende (ilegible o a medias).

    SICAL rellena los grupos con espacios, no con ceros: al salir del campo
    deja "20/ 7/2026", que es exactamente 20/07/2026.
    """
    texto = leido or ''
    partes = [p.strip() for p in texto.split('/')]
    if len(partes) != 3:
        return None
    if not any(partes):
        return ()
    if not all(p.isdigit() for p in partes) or len(partes[2]) != 4:
        return None
    dia, mes, anio = (int(p) for p in partes)
    return anio, mes, dia


def _misma_fecha(leido: Optional[str], digitos: str) -> Optional[bool]:
    """Compara lo leido del campo con la fecha pedida, por COMPONENTES.

    Comparar quitando los no-digitos daba "2072026" -- siete digitos -- y no
    igualaba nunca, asi que la comprobacion rechazaba fechas bien escritas.

    None solo si el campo no se puede LEER, para que quien llame lo acepte en
    vez de tumbar la operacion. Si se ve la mascara se ha leido: en blanco o a
    medias es False. El 25/12/2026 quedo "31/1 /    " y se dio por bueno.
    """
    if '/' not in (leido or ''):
        return None
    return _componentes_fecha(leido) == (
        int(digitos[4:8]), int(digitos[2:4]), int(digitos[0:2]))


# Cuanto se espera a que SICAL procese las teclas antes de dar por malo lo
# leido. Las procesa por su cuenta: leer al momento puede dar la fecha a medias.
PLAZO_LECTURA_FECHA = 0.5


def _comprobar_fecha(campo, digitos: str) -> tuple:
    """(coincide, leido), con `coincide` como en `_misma_fecha`. Vuelve en
    cuanto coincide o si el campo no se puede leer."""
    visto = {}

    def decidido():
        try:
            visto['leido'] = campo.get_value()
        except Exception as e:  # noqa: BLE001 - leer no debe tumbar la tarea
            visto['leido'] = f'({e})'
            visto['coincide'] = None
            return True
        visto['coincide'] = _misma_fecha(visto['leido'], digitos)
        return visto['coincide'] is not False

    vigilar(decidido, PLAZO_LECTURA_FECHA)
    return visto['coincide'], visto['leido']


def _escribir_fecha(campo, digitos: str, etiqueta: str, wait_time: float) -> None:
    """Escribe la fecha y comprueba que el campo quedo con ella.

    La comprobacion no bloquea cuando el campo no se puede LEER: tumbar una
    operacion buena por eso seria peor que el fallo del que protege. Mismo
    criterio que `nombra_operacion` en la captura de contables. Se falla cuando
    se lee algo y no es la fecha pedida.

    El segundo intento usa la pausa larga de siempre, por si la corta fue la
    causa de que se perdiera algun digito.
    """
    esperado = _fecha_con_barras(digitos)

    for intento, pausa in ((1, PAUSA_CLIC), (2, 0.5)):
        # Ocho retrocesos y luego los ocho digitos.
        #
        # Los retrocesos borran hacia atras y arrastran el cursor con ellos,
        # asi que ocho -- las posiciones de digito de la mascara -- lo dejan
        # en la primera, caiga el clic donde caiga. Es lo unico que asegura
        # que lo que se escriba empiece por el principio.
        #
        # Las tres alternativas ya se probaron y ninguna sirve en este
        # control:
        #   - `double_click()`: selecciona SOLO una parte del campo, asi que
        #     los digitos entran por un punto medio.
        #   - `{Ctrl}a`: un TMaskEdit de Delphi no lo procesa.
        #   - `{Home}`: la mascara se come el `0` inicial del mes. Medido el
        #     01/09/2026 -- pidiendo 20/07/2026 el campo quedaba en
        #     "20/ 7/2026", dos intentos seguidos.
        campo.click(wait_time=pausa)
        campo.send_keys(BORRAR_CAMPO_FECHA, interval=0.01, wait_time=wait_time)
        campo.send_keys(digitos, interval=0.01, wait_time=wait_time,
                        send_enter=True)

        coincide, leido = _comprobar_fecha(campo, digitos)
        if coincide:
            return
        if coincide is None:
            log_warn(arqueo_logger, 'DUP-CHECK',
                     f'{etiqueta}: no se pudo leer el campo ("{leido}") tras '
                     f'escribir {esperado}; se acepta y sigue')
            return

        log_warn(arqueo_logger, 'DUP-CHECK',
                 f'{etiqueta}: quedo "{leido}" y se pedia "{esperado}" '
                 f'(intento {intento})')

    raise ValueError(
        f'{etiqueta}: no se pudo escribir {esperado} en el campo de fecha')


def _orden_de_fechas(desde: Optional[tuple], hasta: Optional[tuple],
                     nueva: tuple) -> str:
    """En que orden escribir `nueva` en los dos campos sin que `desde` quede
    nunca por encima de `hasta`, que es lo que hace saltar el modal de Error.

    'tope' -- ensanchar antes el `hasta` -- vale siempre, pero cuesta una
    escritura mas: solo cuando no se sabe que hay en los campos.
    """
    if desde is None or hasta is None:
        return 'tope'
    if not hasta or nueva <= hasta:
        return 'desde-hasta'
    if not desde or desde <= nueva:
        return 'hasta-desde'
    return 'tope'


def _escribir_rango_fechas(desde_field, hasta_field, fecha: str,
                           wait_time: float) -> None:
    """Deja `fecha` en los dos campos, con las escrituras justas."""
    inicio = time.monotonic()

    def leer(campo):
        try:
            return campo.get_value()
        except Exception:  # noqa: BLE001 - ilegible: se va al orden 'tope'
            return None

    antes = leer(desde_field), leer(hasta_field)
    orden = _orden_de_fechas(
        *(_componentes_fecha(v) for v in antes),
        (int(fecha[4:8]), int(fecha[2:4]), int(fecha[0:2])))

    if orden == 'tope':
        _escribir_fecha(hasta_field, FECHA_TOPE_SUPERIOR, 'tope provisional',
                        wait_time)
    pasos = [(desde_field, 'fecha desde'), (hasta_field, 'fecha hasta')]
    if orden == 'hasta-desde':
        pasos.reverse()
    for campo, etiqueta in pasos:
        _escribir_fecha(campo, fecha, etiqueta, wait_time)

    # Escribir el segundo pudo cambiar el primero: lo que busca SICAL es lo que
    # haya al final, no lo que se comprobo por el camino.
    campo, etiqueta = pasos[0]
    coincide, leido = _comprobar_fecha(campo, fecha)
    if coincide is False:
        raise ValueError(f'{etiqueta}: al terminar quedo "{leido}" y se pedia '
                         f'"{_fecha_con_barras(fecha)}"')

    run_trace.event('fechas', orden=orden, desde_antes=antes[0],
                    hasta_antes=antes[1],
                    segundos=round(time.monotonic() - inicio, 3))


# =============================================================================
# CICLO DE VIDA DE ConOpera / FilOpera
# =============================================================================
#
# `arqueos_robot` reutilizaba la ConOpera que encontrara abierta
# ('Consulta window already open, reusing') y no cerraba nada al fallar, asi
# que una tarea heredaba la ventana de la anterior: sus campos con la fecha
# vieja, y a veces un modal de Error encima. Con el modal, todos los
# `path:"2|N"` se desplazan a `3|N` y la busqueda siguiente agota 10 s.
#
# `gastos_robot` no tiene el problema porque abre ConOpera SIEMPRE desde el
# menu (`_setup_consulta_window` llama a `open_menu_option` sin condicion) y
# la cierra al terminar. Se adopta lo mismo, mas un `finally` para que un
# fallo tampoco deje nada abierto: sin el, un fallo envenena a la siguiente y
# la cadena no se corta sola.


def _despachar_modales(ventana, intentos: int = 3) -> int:
    """Cierra los modales que haya encima de `ventana`. Devuelve cuantos.

    Se registra el texto porque es lo unico que dice POR QUE SICAL rechazo
    algo; sin esto el fallo llega como un `path` inexistente y no hay forma de
    saber que paso.
    """
    cerrados = 0
    for _ in range(intentos):
        modal = ventana.find('class:"TMessageForm"', timeout=0,
                             raise_error=False)
        if not modal:
            break

        texto = ''
        try:
            for hijo in modal.iter_children(max_depth=3):
                nombre = (hijo.name or '').strip()
                if nombre and nombre not in ('OK', 'Cerrar', 'Yes', 'No'):
                    texto = nombre
                    break
        except Exception:  # noqa: BLE001 - leer el texto no debe tumbar nada
            pass

        boton = (modal.find('class:"TButton" and name:"OK"', timeout=0.3,
                            raise_error=False)
                 or modal.find('class:"TButton"', timeout=0.3,
                               raise_error=False))
        if not boton:
            break

        log_warn(arqueo_logger, 'DUP-CHECK',
                 'modal de SICAL descartado: ' + (texto or '(sin texto)'))
        try:
            boton.click(wait_time=PAUSA_CLIC)
        except Exception:  # noqa: BLE001
            break
        cerrados += 1
        vigilar(lambda: not ventana.find('class:"TMessageForm"', timeout=0,
                                         raise_error=False), timeout=1.0)

    return cerrados


def _ventana_abierta(patron: str):
    """La ventana si esta abierta AHORA, sin esperar; si no, None.

    `wait_for_window` sirve para esperar a que una ventana aparezca: usada para
    comprobar que NO esta, agota su plazo entero cada vez (medido: 1,6 s para
    comprobar dos ventanas que no estaban).
    """
    try:
        vs = windows.find_windows(patron, timeout=0)
    except Exception:  # noqa: BLE001
        return None
    return vs[0] if vs else None


def _esperar_cierre(ventana, patron: str, timeout: float) -> bool:
    """Espera a que la ventana desaparezca, contestando No si SICAL pregunta.

    Vuelve en cuanto la ventana se va, en vez de agotar un plazo fijo.
    """
    fin = time.monotonic() + timeout
    while True:
        if not _ventana_abierta(patron):
            return True
        try:
            conf = ventana.find('class:"TButton" and name:"No"', timeout=0,
                                raise_error=False)
            if conf:
                conf.click(wait_time=PAUSA_CLIC)
        except Exception:  # noqa: BLE001 - la ventana puede irse a mitad
            pass
        if time.monotonic() >= fin:
            return False
        time.sleep(0.1)


def _cerrar_ventana_sical(patron: str, etiqueta: str, fase: str = 'DUP-CHECK') -> bool:
    """Cierra la ventana si esta abierta y COMPRUEBA que se fue.

    Comprobarlo importa: el localizador `name:"Cerrar"` es ambiguo -- con un
    modal encima hay dos, el de la barra de titulo del modal (primero en orden
    de arbol) y el de la ventana --, asi que un click puede cerrar el modal y
    dejar la ventana abierta creyendo que se cerro.
    """
    ventana = _ventana_abierta(patron)
    if not ventana:
        return True

    crono = _Cronometro()
    modales = _despachar_modales(ventana)
    crono.marca('modales_s')

    def cerrada(boton_usado):
        run_trace.event('cierre', ventana=etiqueta, modales=modales,
                        boton=boton_usado, **crono.tramos)
        return boton_usado is not None

    for locator in ('class:"TBitBtn" and name:"Salir"', 'name:"Cerrar"'):
        try:
            boton = ventana.find(locator, search_depth=8, timeout=0,
                                 raise_error=False)
        except Exception:  # noqa: BLE001
            boton = None
        nombre = 'salir' if 'Salir' in locator else 'cerrar'
        crono.marca(f'buscar_{nombre}_s')
        if not boton:
            continue

        try:
            boton.click(wait_time=PAUSA_CLIC)
        except Exception:  # noqa: BLE001
            continue

        cerro = _esperar_cierre(ventana, patron, timeout=3.0)
        crono.marca(f'esperar_{nombre}_s')
        if cerro:
            return cerrada(nombre)

    log_warn(arqueo_logger, fase,
             'no se pudo cerrar la ventana ' + etiqueta)
    return cerrada(None)


def _dejar_sical_sin_ventanas_de_consulta() -> None:
    """Cierra FilOpera y ConOpera, en ese orden (la hija primero)."""
    _cerrar_ventana_sical(SICAL_WINDOWS['filtros'], 'Filtros')
    _cerrar_ventana_sical(SICAL_WINDOWS['consulta'], 'Consulta')


def _abrir_desde_menu(clave: str, listo: str, rapido: bool = True):
    """Abre una ventana desde el menu y la vigila hasta que responde.

    Devuelve (menu_ok, ventana). Deja en el rastro cuanto fue del menu y
    cuanto de SICAL: `aparece_s` y `lista_s` cuentan desde el doble clic.
    """
    inicio = time.monotonic()
    menu_ok = abrir_ventana_opcion_en_menu(SICAL_MENU_PATHS[clave], rapido=rapido)
    tiempos = {'menu_s': round(time.monotonic() - inicio, 3)}
    ventana = None
    if menu_ok:
        ventana = vigilar_ventana(SICAL_WINDOWS[clave], listo,
                                  PLAZO_VENTANA, tiempos)
    run_trace.event('apertura', ventana=clave, rapido=rapido, **tiempos)
    return menu_ok, ventana


def _registros_encontrados(filtros_window) -> int:
    """El numero de registros que muestra FilOpera ahora; 0 si no hay."""
    campo = filtros_window.find(FILTROS_FORM_PATHS['num_registros'],
                                timeout=0, raise_error=False)
    texto = (campo.get_value() or '').strip() if campo else ''
    return int(texto) if texto.isdigit() else 0


def _esperar_resultado_consulta(filtros_window, timeout: float = PLAZO_CONSULTA):
    """Vigila el resultado de Consultar: 0 (aviso de SICAL) o N registros.

    None si no llega ninguna de las dos señales: entonces NO se sabe si hay
    duplicado, y quien llame no debe contabilizar.
    """
    def resultado():
        if filtros_window.find('class:"TMessageForm" and name:"Error"',
                               timeout=0, raise_error=False):
            return (0,)
        n = _registros_encontrados(filtros_window)
        return (n,) if n else None

    visto = vigilar(resultado, timeout)
    return visto[0] if visto else None


def _check_for_duplicates(datos_arqueo: Dict[str, Any], result: OperationResult,
                          original_data: Optional[Dict[str, Any]] = None) -> OperationResult:
    """
    Check for duplicate operations using the Consulta window.

    When similar records are found the operation is aborted with P_DUPLICATED
    and a confirmation token is issued, so the producer can resend the same
    operation with duplicate_policy='force_create' to override the check.

    Args:
        datos_arqueo: Operation data to search for (transformed for SICAL)
        result: Current operation result
        original_data: The untransformed `detalle` the token is bound to. The
            producer resends this verbatim in Phase 2, so hashing it (rather
            than the transformed copy) keeps validation stable. Falls back to
            datos_arqueo when not supplied.

    Returns:
        Updated operation result with duplicate check status
    """
    log_phase(arqueo_logger, 'DUP-CHECK', 'checking for similar operations')
    notify_step('Checking for duplicate operations')

    try:
        # Punto de partida CONOCIDO: se cierra lo que haya quedado de una
        # tarea anterior en vez de reutilizarlo. Cual localizador resuelve no
        # dice en que estado esta la ventana.
        _dejar_sical_sin_ventanas_de_consulta()

        # Y se abre siempre desde el menu, como hace `gastos_robot`.
        ventana_consulta = None
        for attempt in (1, 2):
            menu_ok, ventana_consulta = _abrir_desde_menu(
                'consulta', CONSULTA_FORM_PATHS['filtros_button'],
                rapido=attempt == 1)
            if not menu_ok:
                if attempt == 2:
                    result.status = OperationStatus.FAILED
                    result.error = 'Failed to open Consulta window'
                    return result
                time.sleep(1.0)
                continue

            if ventana_consulta:
                break

            log_warn(arqueo_logger, 'DUP-CHECK',
                     f'Consulta window not found on attempt {attempt}, retrying...')

        if not ventana_consulta:
            result.status = OperationStatus.FAILED
            result.error = 'Consulta window not found after retry'
            return result

        # Open filters window
        filtros_btton = ventana_consulta.find(CONSULTA_FORM_PATHS['filtros_button'],timeout=2.0, raise_error=False)
        if not filtros_btton:
            result.status = OperationStatus.FAILED
            result.error = 'Filtros button not found'
            return result
        else:
            filtros_btton.click(wait_time=PAUSA_CLIC)

        tiempos = {}
        filtros_window = vigilar_ventana(
            SICAL_WINDOWS['filtros'], FILTROS_FORM_PATHS['importe_desde'],
            PLAZO_VENTANA, tiempos)
        run_trace.event('apertura', ventana='filtros', **tiempos)

        if not filtros_window:
            result.status = OperationStatus.FAILED
            result.error = 'Failed to open Filters window'
            return result

        # Fill filter criteria
        wait_time = 0.02
        interval = 0.02
        # Arqueo operation type
        arqueo_option = filtros_window.find(FILTROS_FORM_PATHS['arqueos_option'])
        arqueo_option.click(wait_time=PAUSA_CLIC)

        # Tercero
        tercero_field = filtros_window.find(FILTROS_FORM_PATHS['tercero'])
        tercero_field.double_click(wait_time=PAUSA_CLIC)
        tercero_field.send_keys(datos_arqueo['tercero'], interval=interval, wait_time=wait_time, send_enter=True)

        # Date range (same date for from and to)
        fecha = _fecha_solo_digitos(datos_arqueo['fecha'], 'fecha del arqueo')
        _escribir_rango_fechas(
            filtros_window.find(FILTROS_FORM_PATHS['fecha_desde']),
            filtros_window.find(FILTROS_FORM_PATHS['fecha_hasta']),
            fecha, wait_time)

        # Caja
        caja_field = filtros_window.find(FILTROS_FORM_PATHS['caja'])
        caja_field.click(wait_time=PAUSA_CLIC)
        caja_field.send_keys(datos_arqueo['caja'], interval=0.01, wait_time=wait_time, send_enter=True)

        # Total of aplicaciones
        notify_step(f'processing aplicaciones: {datos_arqueo.get("aplicaciones")}')
        
        if datos_arqueo.get('aplicaciones') and len(datos_arqueo['aplicaciones']) > 0:
            total_importe = sum(
                float(app['importe'].replace(',', '.'))
                for app in datos_arqueo.get('aplicaciones')
            )
        else:
            total_importe=0.0
            result.status = OperationStatus.FAILED
            result.error = 'Total aplicaciones calculado == 0'
            return result

        if isinstance(total_importe, (int, float)):
            total_importe_str = str(total_importe).replace('.', ',')
        else:
            total_importe_str = str(total_importe)
        
        # Amount range
        importe_desde = filtros_window.find(FILTROS_FORM_PATHS['importe_desde'])
        importe_desde.double_click(wait_time=PAUSA_CLIC)
        importe_desde.send_keys(total_importe_str, interval=0.01, wait_time=wait_time, send_enter=True)

        importe_hasta = filtros_window.find(FILTROS_FORM_PATHS['importe_hasta'])
        importe_hasta.double_click(wait_time=PAUSA_CLIC)
        importe_hasta.send_keys(total_importe_str, interval=0.01, wait_time=wait_time, send_enter=True)

        # Un aviso o un numero ANTERIORES a Consultar se tomarian por su
        # resultado: con cualquiera de los dos ya no se puede saber.
        if _esperar_resultado_consulta(filtros_window, timeout=0) is not None:
            result.status = OperationStatus.FAILED
            result.error = ('Duplicate check error: SICAL ya mostraba un aviso '
                            'o registros antes de consultar')
            return result

        # Execute search
        inicio_consulta = time.monotonic()
        filtros_window.find(FILTROS_FORM_PATHS['consultar_button']).click(
            wait_time=PAUSA_CLIC)
        num_registros = _esperar_resultado_consulta(filtros_window)
        run_trace.event('consulta_duplicados', registros=num_registros,
                        segundos=round(time.monotonic() - inicio_consulta, 3))

        if num_registros is None:
            log_fail(arqueo_logger, 'DUP-CHECK', 'Consultar no dio resultado')
            result.status = OperationStatus.FAILED
            result.error = ('Duplicate check error: Consultar no dio aviso ni '
                            f'registros en {PLAZO_CONSULTA:g} s')
            return result

        if num_registros:
            # Records found - potential duplicate
            log_warn(arqueo_logger, 'DUP-CHECK', f'{num_registros} similar record(s) found - possible duplicate')
            result.similiar_records_encountered = num_registros

            # Issue a confirmation token so the producer can override this
            # abort via duplicate_policy='force_create'. Bound to the original
            # (untransformed) data for hash consistency with Phase 2.
            from sical_security import get_confirmation_manager

            token_data = original_data if original_data is not None else datos_arqueo
            token_id, expires_at = get_confirmation_manager().generate_token(token_data)

            result.duplicate_details = []  # SICAL grid extraction not implemented
            result.duplicate_confirmation_token = token_id
            result.duplicate_token_expires_at = expires_at
            result.duplicate_check_metadata = {
                'check_id': datos_arqueo.get('duplicate_check_id'),
                'check_timestamp': datetime.now().isoformat(),
                'search_criteria': {
                    'tercero': datos_arqueo.get('tercero'),
                    'fecha': datos_arqueo.get('fecha'),
                    'caja': datos_arqueo.get('caja'),
                    'importe': total_importe_str,
                },
            }

            result.status = OperationStatus.P_DUPLICATED
            result.error = f'Possible duplicate operation found, similar records: {result.similiar_records_encountered}'

            # Las ventanas las cierra el `finally`, para que el camino de
            # fallo y el de exito no puedan divergir.
            log_warn(arqueo_logger, 'DUP-CHECK', f'aborting (possible duplicate): {result.error}')

        else:
            # No records found - safe to proceed
            result.similiar_records_encountered = 0
            log_ok(arqueo_logger, 'DUP-CHECK', 'no similar records - proceeding')

            # El modal de "sin registros" y las dos ventanas los cierra el
            # `finally`.

    except windows.ElementNotFound as e:
        log_fail(arqueo_logger, 'DUP-CHECK', f'SICAL element not found: {e}')
        result.status = OperationStatus.FAILED
        result.error = f'Duplicate check error: {str(e)}'
    except Exception as e:
        log_fail(arqueo_logger, 'DUP-CHECK', str(e))
        result.status = OperationStatus.FAILED
        result.error = f'Duplicate check error: {str(e)}'
    finally:
        # Pase lo que pase. Un fallo que deja el modal y FilOpera abiertos
        # envenena a la tarea siguiente, y la cadena no se corta sola.
        try:
            _dejar_sical_sin_ventanas_de_consulta()
        except Exception as e:  # noqa: BLE001 - limpiar no cambia el resultado
            log_warn(arqueo_logger, 'DUP-CHECK', 'limpieza de ventanas: ' + str(e))

    return result

@task
def operacion_arqueo(operation_data: Dict[str, Any],
                     task_id: Optional[str] = None,
                     doc_mode: Optional[str] = None) -> OperationResult:
    """
    Process an arqueo operation in SICAL system based on received message data.

    Args:
        operation_data: Dictionary containing the operation details from RabbitMQ message
        task_id: Optional task id (used for logging/correlation).
        doc_mode: Modo de documento pedido por el productor en el mensaje
            (spec §4): 'legacy_print' | 'inline_capture' | 'deferred'. None =
            el mensaje no lo trae y se cae a CONTABLE_CAPTURE_ENABLED, que a
            partir de aqui es reserva y no interruptor.

    Returns:
        OperationResult: Object with operation status. When the contable
        capture flag is ON and the operation is finalized, the captured
        contable PDF envelope is stashed on the result as
        ``result._contable_document`` for the consumer to attach to the
        result message (kept off the dataclass to avoid bloating asdict).
    """
    # NOTE: COM initialization is now handled at the consumer thread level
    # to avoid COM state issues between successive task executions

    log_detail(arqueo_logger, 'PARSED', f'raw operation_data: {operation_data}')
    init_time = datetime.now()
    result = OperationResult(
        status=OperationStatus.PENDING,
        init_time=str(init_time),
        sical_is_open=False
    )

    window_manager = SicalWindowManager()

    try:
        # Prepare operation data
        notify_step('Preparing operation data')

        # Extract tipo and detalle from operation_data
        # operation_data structure: {"tipo": "arqueo", "detalle": {...}}
        operation_type = operation_data.get('tipo', 'arqueo')
        detalle = operation_data.get('detalle', {})

        datos_arqueo = create_arqueo_data(detalle)
        # Duplicate-policy fields travel at the message root, not inside
        # `detalle`; carry them alongside the transformed data so the check has
        # them available.
        duplicate_policy = operation_data.get('duplicate_policy', 'abort_on_duplicate')
        datos_arqueo['duplicate_check_id'] = operation_data.get('duplicate_check_id')
        log_detail(arqueo_logger, 'PARSED', f'type={operation_type} datos_arqueo={datos_arqueo}')

        # Check for duplicates BEFORE opening arqueo window (if finalization flag is set)
        finalizar_operacion = datos_arqueo.get('finalizar_operacion', False)
        if finalizar_operacion:
            if duplicate_policy == 'force_create':
                # Phase 2: the operator already saw the duplicates and confirmed.
                # Validate the token issued in Phase 1 instead of re-checking.
                result = _validate_force_create(operation_data, detalle, result)
                if result.status == OperationStatus.FAILED:
                    log_fail(arqueo_logger, 'DUP-CHECK',
                             'force_create rejected - SICAL window not opened')
                    return result
                log_ok(arqueo_logger, 'DUP-CHECK',
                       'force_create confirmed - skipping duplicate check')
            else:
                result = _check_for_duplicates(datos_arqueo, result, original_data=detalle)

                # If duplicates found or check failed, abort before opening window
                if result.status == OperationStatus.P_DUPLICATED:
                    log_warn(arqueo_logger, 'DUP-CHECK', 'aborting - SICAL window not opened')
                    return result

                if result.status == OperationStatus.FAILED:
                    log_fail(arqueo_logger, 'DUP-CHECK', 'check failed - SICAL window not opened')
                    return result

            # Reset status to continue with operation
            result.status = OperationStatus.PENDING

        # Setup SICAL window
        notify_step('Opening SICAL window')

        try:
            abierta = setup_sical_window(window_manager)
        except SicalTapado as e:
            result.status = OperationStatus.FAILED
            result.error = str(e)
            return result

        if not abierta:
            result.status = OperationStatus.FAILED
            result.error = "Failed to open SICAL window"
            log_fail(arqueo_logger, 'SICAL-OPEN', 'could not open the arqueo window')
            return result
        else:
            result.sical_is_open = True
            result.status = OperationStatus.IN_PROGRESS
            log_ok(arqueo_logger, 'SICAL-OPEN', 'arqueo window open')

        # Process operation (includes validation and printing if _FIN flag is set)
        # Note: Duplicate check is now performed above, before opening the window
        notify_step('Processing arqueo operation')

        result = process_arqueo_operation(window_manager.ventana_arqueo, datos_arqueo,
                                          result, task_id, doc_mode=doc_mode)

        # Sin _FIN o con fallo la ventana se deja abierta para revisarla a mano.
        if result.status == OperationStatus.COMPLETED and finalizar_operacion:
            if _cerrar_ventana_sical(SICAL_WINDOWS['arqueo'], 'Arqueo', fase='CLOSE'):
                log_ok(arqueo_logger, 'CLOSE', 'arqueo window closed')



    except Exception as e:
        log_fail(arqueo_logger, 'FAILED', f'unhandled error in arqueo operation: {e}', exc=True)
        result.status = OperationStatus.FAILED
        result.error = str(e)

        if result.sical_is_open:
            handle_error_cleanup(window_manager.ventana_arqueo)
    
    finally:
        # Cleanup
        # arqueo_logger.info("Finalize manually until develop is complete")
        #window_manager.close_window()

        # Calculate duration
        end_time = datetime.now()
        result.end_time = str(end_time)
        result.duration = str(end_time - init_time)

        # NOTE: COM uninitialization is now handled at the consumer thread level

    return result

def create_arqueo_data(operation_data: Dict[str, Any]) -> Dict[str, Any]:
    """Transform operation data from message into SICAL-compatible format"""
    # Extract aplicaciones from new structure
    aplicaciones_data = operation_data.get('aplicaciones', [])

    # Extract texto and check for finalization flag
    texto_sical = operation_data.get('texto_sical', [{}])
    texto_operacion = texto_sical[0].get('tcargo', '') if texto_sical else ''

    # Check if operation should be finalized (ends with _FIN)
    texto_operacion, finalizar_operacion = check_finalize_flag(texto_operacion)
    arqueo_logger.debug("finalizar operacion?...")
    arqueo_logger.debug(finalizar_operacion)
    
    return {
        'fecha': operation_data.get('fecha'),
        'caja': operation_data.get('caja'),
        'expediente': operation_data.get('expediente', 'rbt-apunte-arqueo'),
        'tercero': operation_data.get('tercero'),
        'naturaleza': operation_data.get('naturaleza', '4'),
        'resumen': texto_operacion,
        'finalizar_operacion': finalizar_operacion,
        'aplicaciones': create_aplicaciones(aplicaciones_data),
        'descuentos': operation_data.get('descuentos', []),
        'aux_data': operation_data.get('aux_data', {}),
        'metadata': operation_data.get('metadata', {})
    }

def clean_value(value):
    arqueo_logger.debug("Processing value: %s (type: %s)", value, type(value).__name__)
    if isinstance(value, bool):
        return value  # Return boolean values as-is
    elif isinstance(value, str) and value.lower() == 'false':
        return False
    elif isinstance(value, str) and value.lower() == 'true':
        return True
    elif isinstance(value, str):
        return value.lower()
    elif isinstance(value, int):
        return str(value)
    # Return the original value if it's not a string or int
    return bool(value)

def create_aplicaciones(aplicaciones_data: list) -> list:
    """Transform aplicaciones data into SICAL-compatible format"""
    aplicaciones = []

    # Process all aplicaciones (no Total row in new structure)
    for aplicacion in aplicaciones_data:
        # Extract economica (was 'partida' in old structure)
        economica = str(aplicacion.get('economica', ''))

        # Extract importe (was 'IMPORTE_PARTIDA' in old structure)
        importe = aplicacion.get('importe', 0.0)
        # Convert to string with comma decimal separator for SICAL
        if isinstance(importe, (int, float)):
            importe = str(importe).replace('.', ',')
        else:
            importe = str(importe)

        # Extract contraido (NEW structure: boolean or 7-digit integer)
        contraido = aplicacion.get('contraido', False)
        # Keep as-is: boolean or integer (no float support)
        if isinstance(contraido, bool):
            contraido_value = contraido
        elif isinstance(contraido, int):
            contraido_value = contraido
        else:
            # Fallback: convert float to int if needed, otherwise to bool
            if isinstance(contraido, float):
                # Convert float like 1.0 to int 1, or 0.0 to int 0
                contraido_value = int(contraido)
            else:
                contraido_value = bool(contraido)

        # Extract proyecto (same name as before)
        proyecto = aplicacion.get('proyecto', False)

        # Extract year (new field)
        year = aplicacion.get('year', '')

        # Get cuenta from mapping
        cuenta = partidas_cuentaPG.get(economica, '000')

        aplicaciones.append({
            'partida': economica,  # Keep internal name as 'partida' for SICAL compatibility
            'importe': importe,
            'contraido': contraido_value,
            'proyecto': proyecto,
            'year': year,
            'cuenta': cuenta,
            'otro': False,
            'base_imponible': aplicacion.get('base_imponible', 0.0),
            'tipo': aplicacion.get('tipo', 0.0),
            'cuenta_pgp': aplicacion.get('cuenta_pgp', '')
        })

    return aplicaciones

def setup_sical_window(window_manager: SicalWindowManager) -> bool:
    """Setup SICAL window for operation.

    The mtec40 arqueo window can take a while to open. Reuse it if already
    open, otherwise open via menu with one retry and a longer wait.
    """
    # Reuse the window if it is already open (avoids opening a duplicate
    # session via the menu).
    ventana = _ventana_abierta(SICAL_WINDOWS['arqueo'])
    if ventana:
        log_phase(arqueo_logger, 'SETUP', 'Arqueo (mtec40) window already open, reusing')
        window_manager.ventana_arqueo = ventana
        return True

    for attempt in (1, 2):
        menu_ok, ventana = _abrir_desde_menu('arqueo', BOTON_NUEVO,
                                             rapido=attempt == 1)
        if not menu_ok:
            if attempt == 2:
                return False
            time.sleep(1.0)
            continue

        if ventana:
            window_manager.ventana_arqueo = ventana
            return True

        log_warn(arqueo_logger, 'SETUP',
                 f'Arqueo (mtec40) window not found on attempt {attempt}, retrying...')

    return False

def process_arqueo_operation(ventana_arqueo, datos_arqueo: Dict[str, Any],
                           result: OperationResult,
                           task_id: Optional[str] = None,
                           doc_mode: Optional[str] = None) -> OperationResult:
    """Process the arqueo operation in SICAL.

    `doc_mode` es el modo de documento que trae el mensaje (spec §4). Llega
    como parametro y no se lee del ambito de `operacion_arqueo`: el bloque de
    finalizacion vive aqui, y darlo por heredado costo una operacion real
    creada en SICAL (26000964) que el productor registro como FALLIDA.
    """
    finalizar_operacion = datos_arqueo.get('finalizar_operacion', False)
    log_detail(arqueo_logger, 'FILL', f'finalizar_operacion={finalizar_operacion}')

    try:
        # Phase 1: Initialize form and fill data
        # Note: Duplicate check is now performed in operacion_arqueo() before opening this window
        log_phase(arqueo_logger, 'FILL', f'writing main panel + {len(datos_arqueo.get("aplicaciones", []))} aplicacion line(s)')
        fill_main_panel_data(ventana_arqueo, datos_arqueo, result)

        if result.status != OperationStatus.FAILED:
            result.status = OperationStatus.COMPLETED
            log_ok(arqueo_logger, 'FILL', f'data written (total={result.total_operacion})')
        else:
            log_fail(arqueo_logger, 'FILL', result.error or 'error writing data')

        # Phase 2: Validate and finalize if requested
        if result.status == OperationStatus.COMPLETED and finalizar_operacion:
            # Validate operation
            notify_step('Validating operation')
            result = validate_operation(ventana_arqueo, result)

            # Finalize: lo decide el modo de documento que viene en el
            # mensaje (spec §4); CONTABLE_CAPTURE_ENABLED solo actua de reserva
            # cuando el mensaje no lo trae.
            if result.status == OperationStatus.COMPLETED:
                fallback = _contable_capture_enabled()
                if document_mode.should_capture(doc_mode, fallback):
                    notify_step('Capturing contable document')
                    result = finalize_capture(ventana_arqueo, result, task_id)
                elif document_mode.should_print(doc_mode, fallback):
                    notify_step('Printing operation document')
                    result = print_operation_document(ventana_arqueo, result)
                else:
                    # `deferred`: el robot de operaciones no toca documentos.
                    # El Talon de Cargo queda pendiente y lo encola el
                    # productor. El invariante cambia -COMPLETED ya no implica
                    # que el documento exista- y por eso el atraso tiene que
                    # verse en el Task Monitor (spec §5).
                    log_ok(arqueo_logger, 'CONTABLE',
                           'document_mode=deferred: documento aplazado al robot de documentos')
        else:
            log_ok(arqueo_logger, 'FILL', 'operation filled but not finalized (no _FIN)')

    except Exception as e:
        run_trace.exception('operation_error', e,
                            num_operacion=result.num_operacion)
        log_fail(arqueo_logger, 'FILL', f'error processing operation: {e}', exc=True)
        result.status = OperationStatus.FAILED
        result.error = str(e)

    return result

# Ramas que este robot deja desplegadas a la vez. Medido el 21/10/2026 con
# las dos abiertas: las dos hojas caben en la parte visible del arbol (la de
# Consulta, a ~20 px del borde inferior), asi que cada tarea puede ir directa
# a su hoja. Desplegar solo la propia haria que Consulta y Arqueo se plegaran
# la una a la otra y nunca hubiera atajo.
RAMAS_DEL_ROBOT = ('consulta', 'arqueo')


# Ramas de primer nivel que se pliegan en el recorrido completo.
RAICES_DEL_MENU = (
    'GASTOS', 'INGRESOS', 'OPERACIONES NO PRESUPUESTARIAS', 'TESORERIA',
    'CONTABILIDAD GENERAL', 'TERCEROS',
    'GASTOS CON FINANCIACION AFECTADA \\ PROYECTO',
    'PAGOS A JUSTIFICAR Y ANTICIPOS DE CAJA FIJA', 'ADMINISTRACION DEL SISTEMA',
    'TRANSACCIONES ESPECIALES', 'CONSULTAS AVANZADAS', 'FACTURAS',
    'OFICINA DE PRESUPUESTO', 'INVENTARIO CONTABLE',
)


class _ArbolMenu:
    """El arbol del menu, leido UNA vez.

    Medido el 25/12/2026 sobre el menu real: sus 182 items cuelgan todos
    directamente del arbol -las hojas no son hijas de su rama-, estan en la
    lista aunque su rama este plegada, y ninguno dice si esta desplegado. Lo
    unico que distingue a uno que se puede pulsar es su rectangulo: vacio si
    esta plegado o fuera de la parte visible.

    Leerlos cuesta ~0,4 s, lo mismo que buscar uno solo: por eso se leen una
    vez y no se busca cada item.
    """

    def __init__(self, app):
        self.control = app.find('control:"TreeControl"',
                                timeout=2.0).ui_automation_control
        self.items = [(c.Name, c) for c in self.control.GetChildren()
                      if c.ControlTypeName == 'TreeItemControl']

    def ruta(self, nombres):
        """Los items de la ruta, buscando cada uno a partir del anterior: asi
        un nombre repetido en otra rama no puede confundirse."""
        encontrados, desde = [], 0
        for nombre in nombres:
            for i in range(desde, len(self.items)):
                if self.items[i][0] == nombre:
                    encontrados.append(self.items[i][1])
                    desde = i + 1
                    break
            else:
                raise windows.ElementNotFound(
                    f'"{nombre}" no esta en el menu de SICAL (ruta {nombres})')
        return encontrados

    def a_la_vista(self, item) -> bool:
        """Entero dentro de la parte visible: si no, el doble clic falla o cae
        en otro sitio."""
        r, a = item.BoundingRectangle, self.control.BoundingRectangle
        return r.bottom > r.top and a.top <= r.top and r.bottom <= a.bottom

    def tapa_el_clic(self, item):
        """Que ventana recibiria el clic en `item`, o None si es el menu."""
        r = item.BoundingRectangle
        hay = ventana_en_punto((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        if hay == self.control.NativeWindowHandle:
            return None
        return nombre_ventana(hay)

    def quita_el_teclado(self):
        """Que ventana recibiria las teclas, o None si es de SICAL."""
        activa = ventana_activa()
        if activa and proceso_de(activa) == proceso_de(
                self.control.NativeWindowHandle):
            return None
        return nombre_ventana(activa)

    def desplegar(self, nombres):
        for rama in self.ruta(nombres[:-1]):
            rama.SendKeys('{ADD}', waitTime=0.01)

    def plegar_todo(self):
        for nombre, item in self.items:
            if nombre in RAICES_DEL_MENU:
                item.SendKeys('{SUBTRACT}', waitTime=0.01)


def abrir_ventana_opcion_en_menu(menu_a_buscar, rapido: bool = True):
    '''Abre la opcion de menu `menu_a_buscar` (tupla rama..., hoja).

    Prueba tres caminos, del mas corto al mas largo:
      directo   la hoja ya esta a la vista: doble clic.
      rama      se despliega solo su rama, sin tocar el resto.
      completo  se pliega todo y se despliegan las RAMAS_DEL_ROBOT, para que
                la siguiente apertura si encuentre su hoja a la vista.
    Con `rapido=False` va al completo sin intentar los otros dos.

    Nunca hace doble clic en una hoja que no este a la vista, ni pulsa ni teclea
    si lo que hay delante no es SICAL: lanza SicalTapado.'''
    inicio = time.monotonic()
    app = windows.find_window('regex:.*FMenuSical', raise_error=False,
                              timeout=10.0, wait_time=PAUSA_CLIC)
    if not app and en_otro_escritorio('FMenuSical'):
        raise SicalTapado('SICAL esta en otro escritorio de Windows: ponte en '
                          'el suyo y repite la tarea')
    if not app:
        log_fail(arqueo_logger, 'SICAL-OPEN', 'SICAL main menu window not found - app may be closed')
        return False
    menu_encontrado = time.monotonic()

    menu_a_buscar = menu_a_buscar or SICAL_MENU_PATHS['arqueo']
    arbol = _ArbolMenu(app)
    hoja = arbol.ruta(menu_a_buscar)[-1]
    arbol_leido = time.monotonic()

    def visible(plazo):
        return vigilar(lambda: arbol.a_la_vista(hoja), plazo)

    estorbaba = []

    def despejar(estorbo):
        try:
            habia = poner_delante(app, arbol.control, estorbo)
        except SicalTapado as e:
            log_fail(arqueo_logger, 'SICAL-OPEN', str(e))
            run_trace.event('menu', opcion=menu_a_buscar[-1], camino=None,
                            tapado=str(e))
            raise
        if habia:
            estorbaba.append(habia)

    camino = 'directo' if rapido and visible(0) else None
    if not camino:
        despejar(arbol.quita_el_teclado)
    if rapido and not camino:
        arbol.desplegar(menu_a_buscar)
        camino = 'rama' if visible(0.5) else None
    if not camino:
        arbol.plegar_todo()
        rutas = [SICAL_MENU_PATHS[r] for r in RAMAS_DEL_ROBOT]
        if menu_a_buscar not in rutas:
            rutas.append(menu_a_buscar)
        for ruta in rutas:
            arbol.desplegar(ruta)
        camino = 'completo' if visible(1.0) else None

    if camino:
        despejar(lambda: arbol.tapa_el_clic(hoja))
        hoja.DoubleClick(simulateMove=False, waitTime=PAUSA_CLIC)
    else:
        log_warn(arqueo_logger, 'SICAL-OPEN',
                 f'"{menu_a_buscar[-1]}" no queda a la vista en el menu')

    run_trace.event(
        'menu', opcion=menu_a_buscar[-1], camino=camino,
        buscar_menu_s=round(menu_encontrado - inicio, 3),
        leer_arbol_s=round(arbol_leido - menu_encontrado, 3),
        recorrer_s=round(time.monotonic() - arbol_leido, 3),
        estorbaba=estorbaba or None)
    return camino is not None


# Desde la actualizacion de SICAL el orden UIA del panel principal cambia al
# editar campos (un TDBEdit salta a la posicion 1 y corre los demas), asi que
# los path posicionales de ese panel no son fiables: se localiza por clase y,
# para los TDBEdit, por columna y fila en pantalla.
_DBEDITS_PANEL = {
    'caja': ('izq', 0),
    'tercero': ('izq', 1),
    'pagos_justificar': ('der', 0),
    'expediente': ('der', 1),
}


def _dbedit_panel(ventana_arqueo, campo: str):
    columna, fila = _DBEDITS_PANEL[campo]
    edits = ventana_arqueo.find_many('class:"TDBEdit"', search_strategy="all")
    xs = [e.rectangle[0] for e in edits]
    if not xs:
        raise RuntimeError('no hay TDBEdit en la ventana de arqueo')
    corte = (min(xs) + max(xs)) / 2
    izq = sorted((e for e in edits if e.rectangle[0] < corte), key=lambda e: e.rectangle[1])
    der = sorted((e for e in edits if e.rectangle[0] >= corte), key=lambda e: e.rectangle[1])
    if len(izq) != 2 or len(der) != 2:
        raise RuntimeError(
            f'disposicion de TDBEdit inesperada ({len(izq)} izq / {len(der)} der): '
            'puede haber un dialogo abierto o SICAL ha cambiado la pantalla')
    return (izq if columna == 'izq' else der)[fila]


def _panel_listo(ventana_arqueo) -> bool:
    """Sin dialogo encima y con los campos del panel ya editables."""
    if ventana_arqueo.find('class:"TMessageForm"', timeout=0, raise_error=False):
        return False
    fecha = ventana_arqueo.find('class:"TDBDateEdit"', timeout=0,
                                raise_error=False)
    return bool(fecha and fecha.ui_automation_control.IsEnabled
                and _dbedit_panel(ventana_arqueo, 'caja'))


def _campo_num_orden(ventana_arqueo):
    edits = ventana_arqueo.find_many('class:"TEdit"', search_strategy="all")
    return min(edits, key=lambda e: e.rectangle[1])


class _Cronometro:
    """Tiempo de cada tramo, para el rastro.

    En el panel, `buscar_*` es localizar el campo y `escribir_*` el clic y las
    teclas. SICAL procesa las teclas por su cuenta: si va retrasado, lo que
    tarde se nota en el tramo SIGUIENTE, no en el que las mando.
    """

    def __init__(self):
        self.tramos = {}
        self._t = time.monotonic()

    def marca(self, tramo: str) -> None:
        ahora = time.monotonic()
        self.tramos[tramo] = round(ahora - self._t, 3)
        self._t = ahora


def fill_main_panel_data(ventana_arqueo, datos_arqueo: Dict[str, Any], result: OperationResult) -> OperationResult:
    """Fill the main panel data in SICAL form"""
    # Implementation of filling main panel data
    # (Keeping existing logic but with improved error handling)
    crono = _Cronometro()
    try:
        default_wait_time = 0.02
        ## HACER CLICK EN BOTON NUEVO PARA INICIALIZAR EL FORMULARIO
        vigilar_control(ventana_arqueo, BOTON_NUEVO).click(wait_time=PAUSA_CLIC)
        crono.marca('pulsar_nuevo')
        vigilar_control(ventana_arqueo, BOTON_CONFIRMAR_NUEVO,
                        PLAZO_DIALOGO).click(wait_time=PAUSA_CLIC)
        crono.marca('confirmar_nuevo')
        # El panel no vale hasta que el dialogo se ha ido: con el encima,
        # `_dbedit_panel` no ve la disposicion que espera.
        if not vigilar(lambda: _panel_listo(ventana_arqueo), PLAZO_DIALOGO):
            raise RuntimeError('el panel de arqueo no quedo listo tras Nuevo')
        crono.marca('panel_listo')

        ## INTRODUCIR DATOS PANEL PRINCIPAL
        fecha_element = ventana_arqueo.find('class:"TDBDateEdit"')
        crono.marca('buscar_fecha')
        fecha_element.double_click(wait_time=PAUSA_CLIC)
        fecha_element.send_keys(
            datos_arqueo["fecha"], interval=0.05, wait_time=default_wait_time
        )
        crono.marca('escribir_fecha')

        caja_element = _dbedit_panel(ventana_arqueo, 'caja')
        crono.marca('buscar_caja')
        caja_element.send_keys(datos_arqueo["caja"], wait_time=default_wait_time)
        crono.marca('escribir_caja')

        expediente_element = _dbedit_panel(ventana_arqueo, 'expediente')
        crono.marca('buscar_expediente')
        expediente_element.double_click(wait_time=PAUSA_CLIC)
        expediente_element.send_keys(
            datos_arqueo["expediente"], wait_time=default_wait_time
        )
        crono.marca('escribir_expediente')

        tercero_element = _dbedit_panel(ventana_arqueo, 'tercero')
        crono.marca('buscar_tercero')
        tercero_element.double_click(wait_time=PAUSA_CLIC)
        tercero_element.send_keys(datos_arqueo["tercero"], wait_time=default_wait_time)
        crono.marca('escribir_tercero')

        naturaleza_element = ventana_arqueo.find('class:"TComboBox"')
        crono.marca('buscar_naturaleza')
        naturaleza_element.click(wait_time=default_wait_time)
        naturaleza_element.send_keys(
            datos_arqueo.get('naturaleza', '4'), wait_time=default_wait_time)

        naturaleza_element.send_keys(keys="{Enter}", wait_time=default_wait_time)

        time.sleep(0.05)
        crono.marca('escribir_naturaleza')
        descripcion_element = ventana_arqueo.find('class:"TDBMemo"')
        crono.marca('buscar_descripcion')
        descripcion_element.double_click(wait_time=PAUSA_CLIC)
        descripcion_element.send_keys(keys="{Ctrl}{A}", wait_time=default_wait_time)
        crono.marca('seleccionar_descripcion')
        descripcion_element.send_keys(datos_arqueo["resumen"], wait_time=default_wait_time)
        crono.marca('escribir_descripcion')
        descripcion_element.send_keys(keys="{Enter}", wait_time=default_wait_time)
        crono.marca('cerrar_descripcion')

        run_trace.event('panel', letras_descripcion=len(datos_arqueo["resumen"]),
                        total_s=round(sum(crono.tramos.values()), 3),
                        **crono.tramos)

        ## INTRODUCIR DATOS APLICACIONES CONTABLES

        #aplicaciones_element = ventana_arqueo.find('path:"3|1|1|1"').double_click()
        #grid_element = ventana_arqueo.find('path:"3|1|1|1|1"')
        suma_aplicaciones = 0

        for i, aplicacion in enumerate(datos_arqueo["aplicaciones"]):

            log_detail(arqueo_logger, 'FILL', f'aplicacion[{i}] = {aplicacion}')

            # Report progress to GUI (y a RabbitMQ: cada linea es una noticia
            # mas que rearma la ventana de silencio del productor).
            partida = aplicacion.get("partida", "N/A")
            importe = aplicacion.get("importe", "0.00")
            notify_step(
                f'Processing line item {i+1} of {len(datos_arqueo["aplicaciones"])}',
                current_line_item=i + 1,
                line_item_details=f"Budget: {partida}, Amount: €{importe}")

            if (float(aplicacion["importe"].replace(",", ".")) > 0.0):  
                # si el importe de la partida es mayor que cero
                
                new_button_element = ventana_arqueo.find('path:"3|2|2" and class:"TBitBtn"').click()
                naturaleza_operacion =  datos_arqueo.get('naturaleza', '4')

                if datos_arqueo.get('naturaleza') == '4':
                    ventana_arqueo.send_keys(
                        keys=aplicacion["partida"],
                        interval=0.01,
                        wait_time=default_wait_time,
                        send_enter=False,
                    )

                    if not aplicacion.get("contraido", False):
                    # Code runs if "contraido" doesn't exist or has any falsy value:
                        time.sleep(0.2)
                        ventana_arqueo.send_keys(
                            keys="{Tab}{Tab}{Tab}", wait_time=default_wait_time, interval=0.1
                        )
                        ventana_arqueo.send_keys(
                            keys=aplicacion["importe"],
                            interval=0.1,
                            wait_time=default_wait_time,
                            send_enter=False,
                        )
                        #hacemos enter para aceptar la casilla cuenta
                        ventana_arqueo.send_keys(keys="{Enter}", wait_time=0.02)
                        check_button_element = ventana_arqueo.find('path:"3|2|4"').click()
                        suma_aplicaciones = suma_aplicaciones + float(
                            aplicacion["importe"].replace(",", ".")
                        )

                elif (naturaleza_operacion == '5'):
                    
                    ventana_arqueo.send_keys(
                        keys=aplicacion["partida"],
                        interval=0.01,
                        wait_time=default_wait_time,
                        send_enter=False,
                    )
                    _contraido = aplicacion.get("contraido", False)
                    if not _contraido:
                        log_detail(arqueo_logger, 'FILL', 'naturaleza 5, sin contraido - {Tab}')
                        ventana_arqueo.send_keys(keys="{Tab}", wait_time=0.02, interval=0.02)
                    else:
                        log_detail(arqueo_logger, 'FILL', f'naturaleza 5, contraido={_contraido}')
                        #NOS POSICIONAMOS EN LA CELDA CONTRAIDO
                        time.sleep(1)
                        ventana_arqueo.send_keys(keys="{Tab}", wait_time=0.02, interval=0.02)
                        time.sleep(1)

                        if clean_value(_contraido) == True: #nuevo contraido
                            log_detail(arqueo_logger, 'FILL', 'nuevo contraido: ALT+DOWN, END, ENTER')
                            ventana_arqueo.send_keys(keys="{Alt}{Down}", wait_time=1 )
                            ventana_arqueo.send_keys(keys="{End}", wait_time=1 )
                            ventana_arqueo.send_keys(keys="{Enter}", wait_time=1 )
                        else: #~contraido existente
                            log_detail(arqueo_logger, 'FILL', f'contraido existente: {_contraido}')
                            ventana_arqueo.send_keys(keys=_contraido)

                    ventana_arqueo.send_keys(keys="{Tab}{Tab}{Tab}", wait_time=0.02, interval=0.02)
                    ventana_arqueo.send_keys(
                        keys=aplicacion["importe"],
                        interval=0.02,
                        wait_time=0.02,
                        send_enter=False,
                    )
                    #hacemos enter para aceptar la casilla cuenta
                    ventana_arqueo.send_keys(keys="{Enter}", wait_time=0.02)
                    check_button_element = ventana_arqueo.find('path:"3|2|4"').click()
                    suma_aplicaciones = suma_aplicaciones + float(
                        aplicacion["importe"].replace(",", ".")
                    )

                elif (naturaleza_operacion == '2'):
                    ventana_arqueo.send_keys(
                        keys=aplicacion["year"],
                        interval=0.01,
                        wait_time=default_wait_time,
                        send_enter=True,
                    )

                    ventana_arqueo.send_keys(
                        keys=aplicacion["partida"],
                        interval=0.01,
                        wait_time=default_wait_time,
                        send_enter=False,
                    )

                    if aplicacion.get("proyecto", False):
                        ventana_arqueo.send_keys(
                            keys="{Tab}", wait_time=0.02, interval=0.02
                        )
                        ventana_arqueo.send_keys(
                            keys=aplicacion["proyecto"],
                            interval=0.01,
                            wait_time=default_wait_time,
                            send_enter=True,
                        )

                    if not aplicacion.get("contraido", False):
                    # Code runs if "contraido" doesn't exist or has any falsy value:
                        time.sleep(0.2)
                        ventana_arqueo.send_keys(
                            keys="{Tab}{Tab}{Tab}", wait_time=default_wait_time, interval=0.1
                        )
                        ventana_arqueo.send_keys(
                            keys=aplicacion["importe"],
                            interval=0.1,
                            wait_time=default_wait_time,
                            send_enter=False,
                        )
                        #LA NATURALEZA 2 NO ACEPTA el campo cuenta
                        
                        check_button_element = ventana_arqueo.find('path:"3|2|4"').click()
                        suma_aplicaciones = suma_aplicaciones + float(
                            aplicacion["importe"].replace(",", ".")
                        )

                else:
                    log_warn(arqueo_logger, 'FILL', f'unhandled naturaleza: {naturaleza_operacion}')
                
        total_aplicaciones = ventana_arqueo.find('path:"3|3|1"').get_value().replace(",", ".")

        result.total_operacion = total_aplicaciones
        result.suma_aplicaciones = suma_aplicaciones
        

    except Exception as e:
        log_fail(arqueo_logger, 'FILL', f'exception filling operation data: {e}', exc=True)
        result.status = OperationStatus.FAILED
        result.error = f"Validation error: {str(e)}"

    return result
        

def process_aplicaciones(ventana_arqueo, aplicaciones: list, 
                        result: OperationResult) -> OperationResult:
    """Process aplicaciones in SICAL form"""
    # Implementation of processing aplicaciones
    # (Keeping existing logic but with improved error handling)
    pass

def _leer_num_orden(ventana_arqueo) -> str:
    try:
        return (_campo_num_orden(ventana_arqueo).get_value() or '').strip()
    except Exception:  # noqa: BLE001 - es solo la referencia para comparar
        return ''


def _numero_nuevo(ventana_arqueo, antes: str) -> Optional[str]:
    valor = _campo_num_orden(ventana_arqueo).get_value()
    limpio = (valor or '').strip()
    return valor if limpio and limpio != antes else None


def validate_operation(ventana_arqueo, result: OperationResult) -> OperationResult:
    """Validate the operation in SICAL"""
    try:
        num_antes = _leer_num_orden(ventana_arqueo)
        ventana_arqueo.find('class:"TBitBtn" and name:"Validar"').click(
            wait_time=PAUSA_CLIC)
        vigilar_control(ventana_arqueo,
                        'class:"TButton" and name:"Yes" and path:"1|2"',
                        PLAZO_DIALOGO).click(wait_time=PAUSA_CLIC)
        vigilar_control(ventana_arqueo,
                        'class:"TButton" and name:"OK" and path:"1|1"',
                        PLAZO_VALIDAR).click(wait_time=PAUSA_CLIC)

        # Desde la actualizacion de SICAL, tras validar pregunta
        # "Desea Adjuntar Documentacion a la Operacion?"; los documentos van
        # por otro camino, asi que se contesta No.
        dialogo_adjuntar = ventana_arqueo.find(
            'class:"TMessageForm" and name:"Confirm"', timeout=5, raise_error=False)
        if dialogo_adjuntar:
            dialogo_adjuntar.find('class:"TButton" and name:"No"').click(
                wait_time=PAUSA_CLIC)
            log_detail(arqueo_logger, 'VALIDATE', 'dialogo adjuntar documentacion -> No')

        # SICAL puede tardar en pintar el numero: se espera a que cambie, y si
        # no cambia se toma lo que haya, como siempre.
        num_operacion = vigilar(
            lambda: _numero_nuevo(ventana_arqueo, num_antes), timeout=3.0
        ) or _campo_num_orden(ventana_arqueo).get_value()
        result.num_operacion = num_operacion
        run_trace.event('validated', num_operacion=num_operacion)
        log_ok(arqueo_logger, 'VALIDATE', f'operation validated -> num_operacion={num_operacion}')

    except Exception as e:
        run_trace.exception('validate_error', e)
        log_fail(arqueo_logger, 'VALIDATE', str(e), exc=True)
        result.status = OperationStatus.FAILED
        result.error = f"Validation error: {str(e)}"

    return result

def _contable_capture_enabled() -> bool:
    """
    Consumer-side rollout guard (spec v2). Default False: until this is ON
    the legacy in-app print runs unchanged. Must be ON in tandem with
    sical-robot's contableAssemblyEnabled flag for the new flow to work
    end-to-end.
    """
    try:
        import config
        return bool(getattr(config, 'CONTABLE_CAPTURE_ENABLED', False))
    except Exception:
        return False


def finalize_capture(ventana_arqueo, result: OperationResult,
                     task_id: Optional[str] = None) -> OperationResult:
    """
    Capture the SICAL contable document to a PDF and stash the
    `contable_document` envelope on the result for the consumer to attach
    to the result message. sical-robot does the merge/print/portafirmas.

    The SICAL operation is already committed by validate_operation(), so any
    failure here only sets capture_status -- result.status is NEVER
    regressed (mirrors print_operation_document's "completed whether
    printed or not" semantics).
    """
    try:
        import config
        from doc_pipeline.capture_and_return import capture_and_return
        envelope = capture_and_return(
            ventana_arqueo, result.num_operacion, config)
        result.capture_status = envelope.get('capture_status')
        result.capture_error = envelope.get('capture_error')
        # Out-of-band: not a dataclass field (keeps OperationEncoder small);
        # the consumer reads this via getattr and puts it on the result msg.
        setattr(result, '_contable_document', envelope)
        run_trace.event('contable',
                        via='finalize_capture',
                        num_operacion=result.num_operacion,
                        capture_status=envelope.get('capture_status'),
                        capture_error=envelope.get('capture_error'),
                        sha256=envelope.get('sha256'),
                        size_bytes=envelope.get('size_bytes'),
                        page_count=envelope.get('page_count'),
                        filename=envelope.get('filename'))
        if envelope.get('capture_status') == 'CAPTURED':
            log_ok(arqueo_logger, 'CONTABLE',
                   f"captured {envelope.get('page_count')}p / "
                   f"{envelope.get('size_bytes')} B / "
                   f"sha={(envelope.get('sha256') or '')[:12]} "
                   f"-> returning to producer")
        else:
            log_fail(arqueo_logger, 'CONTABLE',
                     envelope.get('capture_error') or 'capture failed')
    except Exception as e:
        log_fail(arqueo_logger, 'CONTABLE', f'unexpected: {e}', exc=True)
        result.capture_status = 'FAILED'
        result.capture_error = str(e)
        setattr(result, '_contable_document', {
            'capture_status': 'FAILED', 'capture_error': str(e), 'data': None
        })

    # The committed operation stays COMPLETED regardless of capture outcome.
    if result.status != OperationStatus.FAILED:
        result.status = OperationStatus.COMPLETED
    return result


def print_operation_document(ventana_arqueo, result: OperationResult) -> OperationResult:
    """Print TALÓN DE CARGO in SICAL"""
    try:
        # Check if the FseleccionTipoDoc window is already open; only click
        # "Documento" if it isn't, to avoid opening duplicates.
        ventana_seleccion_tipo_doc = wait_for_window(
            'regex:.*FseleccionTipoDoc', timeout=0.5)
        if not ventana_seleccion_tipo_doc:
            ventana_arqueo.find('class:"TBitBtn" and name:"Documento"').click()
            ventana_seleccion_tipo_doc = wait_for_window(
                'regex:.*FseleccionTipoDoc', timeout=15.0)
        if not ventana_seleccion_tipo_doc:
            raise windows.ElementNotFound(
                'FseleccionTipoDoc window did not open within 15s')
        ventana_seleccion_tipo_doc.find('class:"TCheckBox" and path:"1|3" and name:"Talón de Cargo"').click()
        time.sleep(0.05)
        #deseleccionar carta de pago y seleccionar talón de cargo
        ventana_seleccion_tipo_doc.find('class:"TCheckBox" and path:"1|4"').click()
        time.sleep(0.05)
        ventana_seleccion_tipo_doc.find('class:"TButton" and name:"OK" and path:"1|2"').click()
        time.sleep(1)

        #imprimir y guardar como pdf
        ventana_visualizador_documentos = windows.find_window('regex:.*Visualizador de Documentos de SICAL v2')
        boton_imprimir_click = ventana_visualizador_documentos.find('class:"TBitBtn" and path:"2|2|7"').click()
        time.sleep(0.1)
        boton_salir_click = ventana_visualizador_documentos.find('class:"TBitBtn" and path:"2|2|6"').click()
        #boton_guardar_pdf = ventana_visualizador_documentos.find('class:"TBitBtn" and path:"2|2|2"').click()
        result.status = OperationStatus.COMPLETED
        log_ok(arqueo_logger, 'CONTABLE', 'Talon de Cargo printed in SICAL (legacy in-app)')
        return result

    except Exception as e:
        result.status = OperationStatus.COMPLETED #OPERATION IS COMPLETED although doc iS PRINTER OR NOT
        result.error = f"Print document error: {str(e)}"
        log_warn(arqueo_logger, 'CONTABLE', f'legacy print error (operation still COMPLETED): {e}')
    return result

def handle_error_cleanup(ventana_arqueo):
    """Clean up SICAL windows in case of error"""
    try:
        modal_dialog = windows.find_window("regex:.*mtec40")
        if modal_dialog:
            modal_dialog.find('class:"TButton" and name:"OK"').click()
        
        # Additional cleanup as needed
    except Exception as e:
        arqueo_logger.exception("Error during cleanup: %s", str(e))