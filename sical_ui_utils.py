"""Shared SICAL UI helpers.

Small utilities used by any module that drives the SICAL II Windows UI
through robocorp's ``windows`` library.
"""

import time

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
