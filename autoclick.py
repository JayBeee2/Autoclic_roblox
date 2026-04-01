#!/usr/bin/env python3

import argparse
import sys
import threading
import time

import pyautogui


def format_elapsed(seconds: float) -> str:
    """MM:SS o H:MM:SS segun cuanto lleva en ejecucion."""
    s = max(0, int(seconds))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    if h:
        return f"{h}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Sin argumentos: posicion del mouse en vivo. "
            "--click-hold-w: clics/s + mantener tecla por intervalos. "
            "Con --x, --y y --key: ciclo clasico clic+tecla."
        )
    )
    parser.add_argument(
        "--x",
        type=int,
        default=None,
        help="Coordenada X del clic (junto con --y y --key).",
    )
    parser.add_argument(
        "--y",
        type=int,
        default=None,
        help="Coordenada Y del clic (junto con --x y --key).",
    )
    parser.add_argument(
        "--click-wait",
        type=float,
        default=0.0,
        help="Segundos de espera después del clic.",
    )
    parser.add_argument(
        "--key",
        type=str,
        default=None,
        help="Tecla tras la espera (ej: enter). Requerida junto con --x y --y.",
    )
    parser.add_argument(
        "--key-wait",
        type=float,
        default=0.0,
        help="Segundos de espera después de presionar la tecla.",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=0,
        help=(
            "Ciclos completos (clics+mantener tecla). Por defecto 0 = infinito "
            "hasta Ctrl+C. Solo un numero >0 limita cuantas veces repite."
        ),
    )
    parser.add_argument(
        "--start-delay",
        type=float,
        default=5.0,
        help=(
            "Segundos de espera antes del primer clic (por defecto 5: tiempo para "
            "abrir/enfocar la ventana). Usa 0 para empezar al instante."
        ),
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Duracion del movimiento del mouse hacia el punto de clic (0 = instantaneo).",
    )
    parser.add_argument(
        "--button",
        type=str,
        default="left",
        choices=("left", "middle", "right"),
        help="Boton del mouse a usar para el clic.",
    )
    parser.add_argument(
        "--click-hold-w",
        action="store_true",
        help=(
            "Modo especial: N clics/s en (x,y) durante --click-phase s, "
            "luego mantener --hold-key abajo --hold-duration s; se repite. "
            "Si omites --x/--y usa coordenadas por defecto del script."
        ),
    )
    parser.add_argument(
        "--cps",
        type=float,
        default=2.0,
        help="Clics por segundo (solo con --click-hold-w). Por defecto 2.",
    )
    parser.add_argument(
        "--click-phase",
        type=float,
        default=5.0,
        help="Segundos de rafaga de clics antes de mantener la tecla (--click-hold-w).",
    )
    parser.add_argument(
        "--hold-duration",
        type=float,
        default=2.0,
        help="Segundos manteniendo la tecla abajo (--click-hold-w). Por defecto 2.",
    )
    parser.add_argument(
        "--hold-key",
        type=str,
        default="w",
        help="Tecla a mantener pulsada en --click-hold-w.",
    )
    parser.add_argument(
        "--space-interval",
        type=float,
        default=2.0,
        help=(
            "Con --click-hold-w: cada cuantos segundos pulsar espacio (rafaga). "
            "0 = no pulsar espacio."
        ),
    )
    parser.add_argument(
        "--space-burst",
        type=int,
        default=2,
        help="Pulsaciones de espacio por rafaga (--click-hold-w). Por defecto 2.",
    )
    return parser.parse_args()


def resolve_mode(args: argparse.Namespace) -> str:
    has_x = args.x is not None
    has_y = args.y is not None
    has_key = args.key is not None
    if has_x and has_y and has_key:
        return "auto"
    if not has_x and not has_y and not has_key:
        return "probe"
    sys.stderr.write(
        "Error: indica las tres opciones --x, --y y --key para automatizar, "
        "o ninguna para solo ver la posicion del mouse. "
        "Usa --click-hold-w para el modo clics + mantener tecla.\n"
    )
    raise SystemExit(2)


def apply_start_delay(args: argparse.Namespace) -> None:
    if args.start_delay > 0:
        print(
            f"Cuenta atras: {args.start_delay} s para abrir o enfocar la ventana que quieras "
            "(luego empezaran los clics)."
        )
        print(
            "Fail-safe: si mueves el cursor a una esquina de la pantalla se aborta."
        )
        time.sleep(args.start_delay)
        print("Listo: comenzando automatizacion.")
    else:
        print(
            "Inicio inmediato (sin espera). "
            "Fail-safe: mueve el cursor a una esquina para abortar."
        )


def run_click_hold_w(args: argparse.Namespace, exec_start: float) -> None:
    """Clics a --cps durante --click-phase s, luego --hold-key abajo --hold-duration s."""
    if args.cps <= 0:
        raise ValueError("--cps debe ser mayor que 0.")
    if args.click_phase <= 0 or args.hold_duration <= 0:
        raise ValueError("--click-phase y --hold-duration deben ser mayores que 0.")
    if args.space_interval < 0:
        raise ValueError("--space-interval no puede ser negativo.")
    if args.space_interval > 0 and args.space_burst < 1:
        raise ValueError("--space-burst debe ser >= 1 cuando --space-interval > 0.")

    interval = 1.0 / args.cps
    click_total = 0
    w_sessions = 0
    space_bursts_done = [0]
    stop_space = threading.Event()
    space_thread = None
    cycle = 0
    infinite = args.repeat == 0

    screen_w, screen_h = pyautogui.size()
    print(f"Pantalla: {screen_w}x{screen_h} px")
    print(
        f"Modo click-hold: ({args.x}, {args.y}) | {args.cps} clic/s | "
        f"fase clic {args.click_phase}s | "
        f"mantener '{args.hold_key}' {args.hold_duration}s"
    )
    if infinite:
        print("Bucle infinito: para detener, Ctrl+C.")
    else:
        print(f"Ciclos limitados: {args.repeat} (luego termina solo).")
    if args.space_interval > 0:
        print(
            f"Espacio: cada {args.space_interval}s se pulsa {args.space_burst} vez/veces "
            "(en paralelo al resto)."
        )
    apply_start_delay(args)

    def space_worker() -> None:
        while True:
            if stop_space.wait(timeout=args.space_interval):
                return
            for _ in range(args.space_burst):
                pyautogui.press("space")
            space_bursts_done[0] += 1

    if args.space_interval > 0:
        space_thread = threading.Thread(target=space_worker, daemon=True)
        space_thread.start()

    try:
        while infinite or cycle < args.repeat:
            cycle += 1
            prefix = f"[ciclo {cycle}] "

            te = format_elapsed(time.monotonic() - exec_start)
            print(
                f"{prefix}Rafaga de clics en ({args.x}, {args.y}) — {args.click_phase}s a {args.cps} clic/s "
                f"| ejecucion: {te}"
            )
            t0 = time.monotonic()
            while time.monotonic() - t0 < args.click_phase:
                pyautogui.moveTo(args.x, args.y, duration=args.duration)
                pyautogui.click(button=args.button)
                click_total += 1
                te = format_elapsed(time.monotonic() - exec_start)
                print(
                    f"{prefix}  -> clic #{click_total} en ({args.x}, {args.y}) | "
                    f"sesiones {args.hold_key}: {w_sessions} | "
                    f"rafagas espacio: {space_bursts_done[0]} | ejecucion: {te}",
                    flush=True,
                )
                elapsed = time.monotonic() - t0
                if elapsed >= args.click_phase:
                    break
                time.sleep(min(interval, args.click_phase - elapsed))

            w_sessions += 1
            te = format_elapsed(time.monotonic() - exec_start)
            print(
                f"\n{prefix}Manteniendo '{args.hold_key}' {args.hold_duration}s "
                f"(sesion {w_sessions}) | ejecucion: {te}..."
            )
            pyautogui.keyDown(args.hold_key)
            try:
                time.sleep(args.hold_duration)
            finally:
                pyautogui.keyUp(args.hold_key)

            te = format_elapsed(time.monotonic() - exec_start)
            print(
                f"{prefix}Clics: {click_total}  |  "
                f"Sesiones '{args.hold_key}': {w_sessions}  (tecla soltada) | "
                f"rafagas espacio: {space_bursts_done[0]} | ejecucion: {te}"
            )

    except KeyboardInterrupt:
        space_presses = space_bursts_done[0] * args.space_burst if args.space_interval > 0 else 0
        print(
            f"\n\nResumen — Clics totales: {click_total}. "
            f"Sesiones mantener '{args.hold_key}': {w_sessions}."
        )
        if args.space_interval > 0:
            print(
                f"Rafagas espacio: {space_bursts_done[0]} "
                f"({space_presses} pulsaciones de espacio en total)."
            )
        raise
    finally:
        stop_space.set()
        if space_thread is not None:
            space_thread.join(timeout=args.space_interval + 3.0)

    te = format_elapsed(time.monotonic() - exec_start)
    space_presses = space_bursts_done[0] * args.space_burst if args.space_interval > 0 else 0
    print(
        f"\nResumen final — Clics totales: {click_total}. "
        f"Sesiones mantener '{args.hold_key}': {w_sessions}."
    )
    if args.space_interval > 0:
        print(
            f"Rafagas espacio: {space_bursts_done[0]} "
            f"({space_presses} pulsaciones de espacio en total)."
        )
    print(f"Tiempo en ejecucion: {te}.")


def run_probe_mode(exec_start: float) -> None:
    w, h = pyautogui.size()
    print(f"Pantalla: {w}x{h} px")
    print("Modo posicion: solo muestra coordenadas del raton; Ctrl+C para salir.")
    print(
        "Para clics automaticos + tecla W: python autoclick.py --click-hold-w "
        "(por defecto espera 5 s antes del primer clic para que enfocques la ventana).\n"
    )
    try:
        while True:
            x, y = pyautogui.position()
            te = format_elapsed(time.monotonic() - exec_start)
            print(
                f"\rPosicion del mouse: ({x}, {y}) | ejecucion: {te}    ",
                end="",
                flush=True,
            )
            time.sleep(0.05)
    except KeyboardInterrupt:
        te = format_elapsed(time.monotonic() - exec_start)
        print(f"\nListo. Tiempo en ejecucion: {te}.")


def run_cycle(args: argparse.Namespace, exec_start: float) -> None:
    iteration = 0
    infinite = args.repeat == 0

    screen_w, screen_h = pyautogui.size()
    mx, my = pyautogui.position()
    print(f"Pantalla: {screen_w}x{screen_h} px")
    print(f"Clic programado en: ({args.x}, {args.y})")
    print(f"Posicion actual del mouse: ({mx}, {my})")
    apply_start_delay(args)

    while infinite or iteration < args.repeat:
        iteration += 1
        cycle_label = f"Ciclo {iteration}" if not infinite else f"Ciclo {iteration} (infinito)"
        te = format_elapsed(time.monotonic() - exec_start)

        print(f"{cycle_label} [ejecucion {te}]: clic en ({args.x}, {args.y})")
        pyautogui.moveTo(args.x, args.y, duration=args.duration)
        pyautogui.click(button=args.button)

        print(f"{cycle_label} [ejecucion {te}]: esperando {args.click_wait} segundos")
        time.sleep(args.click_wait)

        te = format_elapsed(time.monotonic() - exec_start)
        print(f"{cycle_label} [ejecucion {te}]: presionando tecla '{args.key}'")
        pyautogui.press(args.key)

        print(f"{cycle_label} [ejecucion {te}]: esperando {args.key_wait} segundos")
        time.sleep(args.key_wait)


def main() -> int:
    args = parse_args()
    exec_start = time.monotonic()
    if args.click_hold_w:
        if args.x is None:
            args.x = 1035
        if args.y is None:
            args.y = 515
        mode = "click_hold_w"
    else:
        mode = resolve_mode(args)
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0

    try:
        if mode == "probe":
            run_probe_mode(exec_start)
            return 0
        if mode == "click_hold_w":
            run_click_hold_w(args, exec_start)
            print("\nAutomatizacion finalizada.")
            return 0
        run_cycle(args, exec_start)
    except KeyboardInterrupt:
        te = format_elapsed(time.monotonic() - exec_start)
        print(f"\nEjecucion detenida por el usuario. Tiempo en ejecucion: {te}.")
        return 130
    except pyautogui.FailSafeException:
        print("\nFail-safe activado: moviste el cursor a una esquina de la pantalla.")
        return 1
    except Exception as exc:
        print(f"\nError inesperado: {exc}", file=sys.stderr)
        return 1

    print("\nAutomatizacion finalizada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
