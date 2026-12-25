"""Shared SICAL UI helpers.

Small utilities used by any module that drives the SICAL II Windows UI
through robocorp's ``windows`` library.
"""

import ctypes
import time
from ctypes import wintypes

from robocorp import windows


def wait_for_window(locator: str, timeout: float = 15.0,
                    poll_interval: float = 0.2,
                    per_call_timeout: float = 0.2):
    """Poll ``windows.find_window`` until it returns a window or the deadline
    expires.

    Workaround for cases where robocorp's own ``timeout=`` parameter is not
    reliably honoured (the call can return ``None`` well before the wait
    elapses). Driving the wait loop ourselves guarantees the effective
    timeout is always respected, regardless of library behaviour.

    Args:
        locator: robocorp window locator (e.g. ``'regex:.*mtec40'``).
        timeout: total seconds to wait before giving up.
        poll_interval: pause between attempts.
        per_call_timeout: timeout passed to each underlying ``find_window``.

    Returns:
        The window object if found, otherwise ``None``.
    """
    deadline = time.monotonic() + timeout
    while True:
        win = windows.find_window(
            locator, timeout=per_call_timeout, raise_error=False)
        if win:
            return win
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll_interval)


# Pausa tras un clic. La libreria duerme 0,5 s por defecto en cada uno; quien
# necesita que algo aparezca lo vigila con `vigilar`, no con una pausa.
PAUSA_CLIC = 0.08

# Cada cuanto se mira mientras se vigila.
INTERVALO_VIGILANCIA = 0.08


def vigilar(condicion, timeout: float, intervalo: float = INTERVALO_VIGILANCIA):
    """Repite `condicion` hasta que devuelva algo cierto; None si se agota.

    Una excepcion cuenta como "todavia no": mientras una ventana se abre o se
    cierra es normal que UIA falle a mitad de una lectura. Siempre se mira al
    menos una vez.
    """
    fin = time.monotonic() + timeout
    while True:
        try:
            valor = condicion()
        except Exception:  # noqa: BLE001 - todavia no
            valor = None
        if valor:
            return valor
        if time.monotonic() >= fin:
            return None
        time.sleep(intervalo)


def habilitado(ventana, locator: str):
    """El control si existe AHORA y acepta clics; si no, None."""
    control = ventana.find(locator, timeout=0, raise_error=False)
    if control and control.ui_automation_control.IsEnabled:
        return control
    return None


def vigilar_control(ventana, locator: str, timeout: float = 10.0):
    """Espera a que el control exista y este habilitado, y lo devuelve.

    Hace falta para lo que se busca por `path`: ahi la libreria NO reintenta
    aunque se le pase timeout (lanza ElementNotFound a la primera), asi que un
    dialogo que tarda un poco mas de la cuenta tumbaba la tarea.
    """
    control = vigilar(lambda: habilitado(ventana, locator), timeout)
    if not control:
        raise windows.ElementNotFound(
            f'No aparecio en {timeout:g} s el control {locator!r}')
    return control


def vigilar_ventana(locator: str, listo: str, timeout: float = 15.0,
                    tiempos: dict = None):
    """Espera a que la ventana aparezca y a que su control `listo` responda.

    Si aparece pero el control no llega a responder se devuelve igualmente:
    ya esta abierta, y pedirla otra vez al menu abriria una segunda.

    En `tiempos` se anota `aparece_s` y `lista_s` (None si no llego).
    """
    tiempos = {} if tiempos is None else tiempos
    inicio = time.monotonic()

    abiertas = vigilar(lambda: windows.find_windows(locator, timeout=0), timeout)
    tiempos['aparece_s'] = (
        round(time.monotonic() - inicio, 3) if abiertas else None)
    tiempos['lista_s'] = None
    if not abiertas:
        return None

    ventana = abiertas[0]
    restante = max(0.0, timeout - (time.monotonic() - inicio))
    if vigilar(lambda: habilitado(ventana, listo), restante):
        tiempos['lista_s'] = round(time.monotonic() - inicio, 3)
    try:
        ventana.foreground_window()
    except Exception:  # noqa: BLE001 - quien la use dara el error util
        pass
    return ventana


# =============================================================================
# ¿QUE HAY DELANTE?
# =============================================================================
#
# UIA da el rectangulo de un control aunque otra ventana lo tape, y Windows
# puede negarse a traer SICAL al frente sin que la libreria lo diga. El raton y
# el teclado van a lo que haya delante, sea SICAL o no. El 25/12/2026 un doble
# clic del menu no abrio nada justo despues de lanzar la tarea desde otro
# programa: por eso se mira antes de pulsar o teclear.

class SicalTapado(RuntimeError):
    """SICAL no esta a la vista: no se ha pulsado ni tecleado nada."""


_user32 = ctypes.WinDLL('user32')
_user32.WindowFromPoint.argtypes = [wintypes.POINT]
_user32.WindowFromPoint.restype = wintypes.HWND
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetAncestor.restype = wintypes.HWND
_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.FindWindowW.restype = wintypes.HWND
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_dwmapi = ctypes.WinDLL('dwmapi')
_dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

_GA_ROOT = 2
_DWMWA_CLOAKED = 14


def ventana_en_punto(x: int, y: int):
    """La ventana que recibiria un clic en ese punto."""
    return _user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))


def ventana_activa():
    """La ventana que recibiria las teclas."""
    return _user32.GetForegroundWindow()


def proceso_de(hwnd) -> int:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def nombre_ventana(hwnd) -> str:
    """Titulo de la ventana principal a la que pertenece, o su clase."""
    if not hwnd:
        return 'ninguna ventana'
    raiz = _user32.GetAncestor(hwnd, _GA_ROOT) or hwnd
    texto = ctypes.create_unicode_buffer(200)
    _user32.GetWindowTextW(raiz, texto, 200)
    if not texto.value:
        _user32.GetClassNameW(raiz, texto, 200)
    return texto.value or 'una ventana sin nombre'


def en_otro_escritorio(titulo: str) -> bool:
    """La ventana existe pero Windows la tiene oculta: esta en otro escritorio
    virtual, y ahi UIA no la encuentra."""
    hwnd = _user32.FindWindowW(None, titulo)
    if not hwnd:
        return False
    oculta = wintypes.DWORD()
    _dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(oculta),
                                  ctypes.sizeof(oculta))
    return bool(oculta.value)


def poner_delante(ventana, control, estorbo, timeout: float = 3.0):
    """Trae `ventana` al frente hasta que `estorbo()` no devuelva nada.

    `estorbo` devuelve el nombre de lo que hay en medio, o None. Si ya esta
    despejado no se toca nada. Devuelve lo que estorbaba al principio (None si
    nada) y lanza SicalTapado si no se consigue.
    """
    fin = time.monotonic() + timeout
    al_principio = actual = estorbo()
    while actual:
        if time.monotonic() >= fin:
            raise SicalTapado(
                f'SICAL no esta a la vista: delante esta "{actual}". No se ha '
                'pulsado nada; deja SICAL despejado y repite la tarea')
        # La segunda llega donde la primera no: Windows puede negar el frente
        # a un programa que no es el que se esta usando.
        for traer in (ventana.foreground_window, control.SetFocus):
            try:
                traer()
            except Exception:  # noqa: BLE001 - se comprueba mirando
                pass
        time.sleep(INTERVALO_VIGILANCIA)
        actual = estorbo()
    return al_principio
