"""Ações do bot relacionadas ao servidor Minecraft."""

import asyncio
import ctypes
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Awaitable, Callable, Optional

import cv2
import mss
import numpy as np
import pydirectinput
import pygetwindow as gw
from rapidocr_onnxruntime import RapidOCR

pydirectinput.PAUSE = 0.04
_ocr: Optional[RapidOCR] = None
MINECRAFT_ALREADY_RUNNING_MESSAGE = (
    "Server do Minecraft já está em execução! Faça um pedido de convite "
    "invés de iniciar o server."
)


class MinecraftAutomationError(RuntimeError):
    """Erro base das etapas de automacao do Minecraft."""


class MinecraftLaunchError(MinecraftAutomationError):
    """O Minecraft nao iniciou ou a janela nao foi encontrada."""


class MinecraftScreenTimeout(MinecraftAutomationError):
    """Uma tela esperada nao apareceu dentro do tempo limite."""


class MinecraftInviteError(MinecraftAutomationError):
    """A selecao ou o envio do convite falhou."""


@dataclass
class InviteConfig:
    world_name: str = "ATCRAFT"
    target_nick: str = ""
    checkbox_offset_x: int = 95
    launch_timeout: float = 60.0
    world_load_timeout: float = 120.0
    modal_timeout: float = 20.0
    max_scroll_attempts: int = 8
    ocr_scale: float = 1.5
    min_nick_similarity: float = 0.72


def _get_ocr() -> RapidOCR:
    global _ocr
    if _ocr is None:
        _ocr = RapidOCR()
    return _ocr


def _normalize_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return " ".join(normalized.lower().strip().split())


def _validate_platform() -> None:
    if os.name != "nt":
        raise MinecraftAutomationError(
            "Esta automacao exige Windows para capturar a tela e controlar o Minecraft."
        )


def _validate_nick(nick: str) -> str:
    normalized = nick.strip()
    if not normalized:
        raise MinecraftInviteError("Informe o nome do usuario a ser convidado.")
    if len(normalized) > 16:
        raise MinecraftInviteError("O nome do usuario informado parece ser invalido.")
    if any(char.isspace() for char in normalized):
        raise MinecraftInviteError("O nome do usuario nao pode conter espacos.")
    return normalized


async def start_server(nome: str) -> str:
    """Abre o mundo configurado e envia um convite para o usuario informado."""
    nick = _validate_nick(nome)
    cfg = InviteConfig(target_nick=nick)
    return await asyncio.to_thread(open_world_and_invite_sync, cfg)


async def invite_server(
    nome: str,
    on_waiting: Optional[Callable[[], Awaitable[None]]] = None,
    on_confirmed: Optional[Callable[[], Awaitable[None]]] = None,
) -> str:
    """Solicita confirmacao local e envia o convite pelo painel Social."""
    nick = _validate_nick(nome)
    cfg = InviteConfig(target_nick=nick)
    if on_waiting is not None:
        await on_waiting()
    confirmed = await asyncio.to_thread(_confirm_invite_request_sync, 5.0)
    if not confirmed:
        return "Pedido negado pelo dono(a) do servidor."
    if on_confirmed is not None:
        await on_confirmed()
    return await asyncio.to_thread(invite_from_social_panel_sync, cfg)


async def minecraft_is_running() -> bool:
    """Verifica se existe uma janela do Minecraft, mesmo minimizada."""
    return await asyncio.to_thread(_minecraft_is_running_sync)


async def delete_server() -> str:
    """Fecha a janela ativa do Minecraft por enquanto."""
    return await asyncio.to_thread(close_minecraft_world_sync)


async def status_server() -> str:
    """Consulta se uma janela ativa do Minecraft foi encontrada."""
    return await asyncio.to_thread(status_minecraft_sync)


def status_minecraft_sync() -> str:
    _validate_platform()
    win = _find_minecraft_window()
    if win is None:
        return "Status do servidor: Minecraft nao esta aberto."
    return "Status do servidor: Minecraft aberto e pronto para jogar."


def _minecraft_is_running_sync() -> bool:
    _validate_platform()
    return _find_minecraft_window() is not None


def _confirm_invite_request_sync(timeout_seconds: float = 5.0) -> bool:
    _validate_platform()
    import winsound

    message_box_yes_no = 0x00000004
    message_box_question = 0x00000020
    message_box_foreground = 0x00010000
    message_box_topmost = 0x00040000
    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    result = ctypes.windll.user32.MessageBoxTimeoutW(
        None,
        ctypes.c_wchar_p("Auu! Recebi um convite do Mine, vamos lá?"),
        ctypes.c_wchar_p("Convite do Minecraft"),
        message_box_yes_no
        | message_box_question
        | message_box_foreground
        | message_box_topmost,
        0,
        int(timeout_seconds * 1000),
    )
    if result == 0:
        raise ctypes.WinError()
    if result == 32000:
        return True
    if result in (6, 7):
        return result == 6
    raise MinecraftAutomationError(
        f"A confirmacao do Windows retornou um resultado inesperado: {result}."
    )


def close_minecraft_world_sync() -> str:
    _validate_platform()
    win = _find_active_minecraft_window()
    if win is None:
        return "Servidor desligado. Nenhuma janela do Minecraft estava aberta."

    try:
        pydirectinput.press("esc")
        time.sleep(0.8)
        items, win = _wait_for_text(
            win,
            ["jogo pausado", "continuar jogo", "salvar e sair"],
            timeout=8,
            debug_tag="pausa_encerramento",
        )
        save_pos = _find_text_center(
            win,
            items,
            ["salvar e sair", "guardar e salir", "salvar"],
        )
        if save_pos is not None:
            _click_screen_pos(*save_pos)
            return "Servidor desligado. O mundo foi salvo e fechado."
        win.close()
        return "Servidor desligado."
    except (gw.PyGetWindowException, MinecraftScreenTimeout):
        return "Servidor desligado. A janela do Minecraft foi fechada."


def _scroll_wheel(delta: int) -> None:
    if os.name != "nt":
        raise MinecraftAutomationError("A automacao do mouse exige Windows.")
    mouseeventf_wheel = 0x0800
    ctypes.windll.user32.mouse_event(mouseeventf_wheel, 0, 0, int(delta), 0)


def _press_arrow_scroll(direction: str = "down", presses: int = 4) -> None:
    key = "down" if direction == "down" else "up"
    for _ in range(presses):
        pydirectinput.press(key)
        time.sleep(0.06)


def _find_minecraft_window():
    wins = []
    for window in gw.getAllWindows():
        try:
            if (
                "minecraft" in window.title.lower()
                and window.width > 200
                and window.height > 200
            ):
                wins.append(window)
        except gw.PyGetWindowException:
            continue
    if not wins:
        return None

    wins.sort(key=lambda window: window.width * window.height, reverse=True)
    return wins[0]


def _find_active_minecraft_window():
    win = _find_minecraft_window()
    if win is None:
        return None

    try:
        _ = win.left, win.top, win.width, win.height
        if win.isMinimized:
            win.restore()
        win.activate()
        return win
    except gw.PyGetWindowException:
        return None


def _get_minecraft_window(timeout: float = 45.0):
    deadline = time.perf_counter() + timeout
    last_error = ""
    while time.perf_counter() < deadline:
        win = _find_active_minecraft_window()
        if win is not None:
            return win
        last_error = "nenhuma janela ativa encontrada"
        time.sleep(0.25)
    raise MinecraftLaunchError(
        f"Janela do Minecraft nao encontrada em {timeout:.0f}s ({last_error})."
    )


def _capture_window_bgr(win) -> tuple[np.ndarray, object]:
    atual = _find_active_minecraft_window() or win
    try:
        left = max(0, int(atual.left))
        top = max(0, int(atual.top))
        width = max(1, int(atual.width))
        height = max(1, int(atual.height))
    except gw.PyGetWindowException:
        atual = _get_minecraft_window(timeout=10.0)
        left = max(0, int(atual.left))
        top = max(0, int(atual.top))
        width = max(1, int(atual.width))
        height = max(1, int(atual.height))

    with mss.mss() as sct:
        frame = np.array(sct.grab({"left": left, "top": top, "width": width, "height": height}))
    return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR), atual


def _click_screen_pos(x: int, y: int, retries: int = 1) -> None:
    for _ in range(retries):
        pydirectinput.moveTo(x, y)
        time.sleep(0.08)
        pydirectinput.mouseDown(x=x, y=y, button="left")
        time.sleep(0.08)
        pydirectinput.mouseUp(x=x, y=y, button="left")
        time.sleep(0.12)


def _rel_click(win, rx: float, ry: float, retries: int = 1) -> object:
    atual = _find_active_minecraft_window() or win
    x = int(atual.left + atual.width * rx)
    y = int(atual.top + atual.height * ry)
    _click_screen_pos(x, y, retries=retries)
    return atual


def _ocr_items(img: np.ndarray, scale: float = 1.5):
    resized = cv2.resize(
        img,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_CUBIC,
    )
    raw, _ = _get_ocr()(resized)
    if not raw:
        return []

    items = []
    for box, text, score in raw:
        points = [(point[0] / scale, point[1] / scale) for point in box]
        cleaned = text.strip()
        if cleaned:
            items.append((points, cleaned, float(score)))
    return items


def _save_debug_image(tag: str, img: np.ndarray) -> Optional[Path]:
    try:
        folder = Path("debug") / "minecraft"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{tag}_{int(time.time())}.png"
        cv2.imwrite(str(path), img)
        return path
    except OSError:
        return None


def _wait_for_text(
    win,
    expected_substrings: list[str],
    timeout: float,
    debug_tag: str = "",
) -> tuple[list, object]:
    deadline = time.perf_counter() + timeout
    atual = win
    last_joined = ""
    last_img = None
    expected = [_normalize_text(text) for text in expected_substrings]

    while time.perf_counter() < deadline:
        try:
            img, atual = _capture_window_bgr(atual)
            last_img = img
            items = _ocr_items(img)
            joined = " ".join(
                _normalize_text(text)
                for _, text, score in items
                if score >= 0.35
            )
            last_joined = joined
            if any(text in joined for text in expected):
                return items, atual
        except gw.PyGetWindowException:
            remaining = max(1.0, deadline - time.perf_counter())
            atual = _get_minecraft_window(timeout=remaining)
        time.sleep(0.45)

    debug_path = None
    if last_img is not None and debug_tag:
        debug_path = _save_debug_image(debug_tag, last_img)
    detail = f" Ultima captura: {debug_path}" if debug_path else ""
    raise MinecraftScreenTimeout(
        f"Timeout aguardando {expected_substrings}. Ultimo OCR ({debug_tag}): "
        f"{last_joined!r}.{detail}"
    )


def _find_text_center(
    win,
    items: list,
    substrings: list[str],
) -> Optional[tuple[int, int]]:
    targets = [_normalize_text(text) for text in substrings]
    for target in targets:
        for points, text, score in items:
            normalized = _normalize_text(text)
            if score >= 0.35 and target in normalized:
                xs = [point[0] for point in points]
                ys = [point[1] for point in points]
                cx = int(win.left + (min(xs) + max(xs)) / 2)
                cy = int(win.top + (min(ys) + max(ys)) / 2)
                return cx, cy
    return None


def _click_jogar_until_menu_changes(
    win,
    items: list,
    timeout: float = 15.0,
) -> object:
    atual = _find_active_minecraft_window() or win
    center = _find_text_center(atual, items, ["jogar", "jogue"])
    deadline = time.perf_counter() + timeout
    img = None
    joined = ""

    while time.perf_counter() < deadline:
        if center is not None:
            _click_screen_pos(*center)
        else:
            atual = _rel_click(atual, 0.50, 0.50)

        time.sleep(1.0)
        img, atual = _capture_window_bgr(atual)
        current_items = _ocr_items(img)
        joined = " ".join(_normalize_text(text) for _, text, _ in current_items)

        menu_markers = ("mundos", "criar novo mundo", "importar mundo", "servidor", "realms")
        main_menu_markers = ("opcoes", "vestuario", "perfil", "realms")
        has_menu = any(marker in joined for marker in menu_markers)
        has_main_menu = any(marker in joined for marker in main_menu_markers)
        if has_menu and ("criar novo mundo" in joined or "mundos" in joined or "servidor" in joined):
            return atual
        if not has_main_menu:
            center = _find_text_center(atual, current_items, ["jogar", "jogue"])

        cx = int(atual.left + atual.width * 0.50)
        cy = int(atual.top + atual.height * 0.50)
        pydirectinput.click(cx, cy)
        time.sleep(0.35)
        pydirectinput.press("enter")
        time.sleep(0.6)
        center = _find_text_center(atual, current_items, ["jogar", "jogue"])

    if img is not None:
        _save_debug_image("falha_jogar", img)
    raise MinecraftScreenTimeout(
        f"Nao saiu do menu principal apos clicar em Jogar. OCR: {joined!r}"
    )


def _is_in_world_hud(img: np.ndarray) -> bool:
    h, w, _ = img.shape
    center_crop = img[int(h * 0.42):int(h * 0.58), int(w * 0.35):int(w * 0.65)]
    center_items = _ocr_items(center_crop)
    center_text = " ".join(
        _normalize_text(text)
        for _, text, score in center_items
        if score >= 0.35
    )
    if "carregando" in center_text or "modificado" in center_text:
        return False

    full_items = _ocr_items(img)
    full_text = " ".join(
        _normalize_text(text)
        for _, text, score in full_items
        if score >= 0.35
    )
    if any(marker in full_text for marker in (
        "carregando",
        "mundo modificado",
        "criar novo mundo",
        "continuar jogo",
    )):
        return False

    for _, text, score in full_items:
        if score < 0.35:
            continue
        normalized = _normalize_text(text)
        if "posicao" in normalized or "posição" in normalized:
            return True

        # No modo F3, a coordenada pode ser separada em varias linhas pelo OCR.
        if re.search(r"[-+]?\d+\s*[,.]?\s*[-+]?\d+\s*[,.]?\s*[-+]?\d+", normalized):
            return True

    return False


def _wait_until_in_world(win, timeout: float) -> object:
    deadline = time.perf_counter() + timeout
    atual = win
    stable_detections = 0
    last_img = None
    time.sleep(1.5)

    while time.perf_counter() < deadline:
        try:
            img, atual = _capture_window_bgr(atual)
            last_img = img
            if _is_in_world_hud(img):
                stable_detections += 1
                if stable_detections >= 2:
                    return atual
            else:
                stable_detections = 0
        except gw.PyGetWindowException:
            remaining = max(1.0, deadline - time.perf_counter())
            atual = _get_minecraft_window(timeout=remaining)
        time.sleep(0.8)

    if last_img is not None:
        _save_debug_image("timeout_mundo", last_img)
    raise MinecraftScreenTimeout("Timeout aguardando o mundo carregar.")


def _open_invite_modal(win, timeout: float = 15.0) -> object:
    items, atual = _wait_for_text(
        win,
        ["jogo pausado", "continuar jogo", "social"],
        timeout=timeout,
        debug_tag="pausa",
    )
    social_pos = _find_text_center(atual, items, ["social"])
    if social_pos is not None:
        _click_screen_pos(*social_pos)
    else:
        atual = _rel_click(atual, 0.93, 0.07)

    panel_items, atual = _wait_for_text(
        atual,
        ["convidar para jogar", "convidar", "buscar por pessoas"],
        timeout=timeout,
        debug_tag="painel_social",
    )
    invite_pos = _find_text_center(
        atual,
        panel_items,
        ["convidar para jogar", "convidar"],
    )
    if invite_pos is not None:
        _click_screen_pos(*invite_pos)
    else:
        atual = _rel_click(atual, 0.83, 0.28)

    _, atual = _wait_for_text(
        atual,
        ["convidar amigos", "amigos online", "amigos offline", "enviar"],
        timeout=timeout,
        debug_tag="modal_convite",
    )
    return atual


def _open_invite_from_social_panel(win, timeout: float = 15.0) -> object:
    items, atual = _wait_for_text(
        win,
        [
            "continuar jogo",
            "jogo pausado",
            "social",
            "convidar para jogar",
            "convidar amigos",
            "amigos online",
            "amigos offline",
        ],
        timeout=timeout,
        debug_tag="painel_social_convite",
    )
    normalized_text = " ".join(
        _normalize_text(text)
        for _, text, score in items
        if score >= 0.35
    )

    modal_markers = ("convidar amigos", "amigos online", "amigos offline")
    if any(marker in normalized_text for marker in modal_markers):
        return atual

    pause_markers = ("continuar jogo", "jogo pausado")
    if any(marker in normalized_text for marker in pause_markers):
        social_pos = _find_text_center(atual, items, ["social"])
        if social_pos is not None:
            _click_screen_pos(*social_pos)
        else:
            atual = _rel_click(atual, 0.93, 0.07)
        items, atual = _wait_for_text(
            atual,
            ["convidar para jogar", *modal_markers],
            timeout=timeout,
            debug_tag="painel_social_aberto",
        )
        normalized_text = " ".join(
            _normalize_text(text)
            for _, text, score in items
            if score >= 0.35
        )
        if any(marker in normalized_text for marker in modal_markers):
            return atual

    invite_pos = _find_text_center(atual, items, ["convidar para jogar"])
    if invite_pos is not None:
        _click_screen_pos(*invite_pos)
    else:
        atual = _rel_click(atual, 0.83, 0.28)

    _, atual = _wait_for_text(
        atual,
        ["convidar amigos", "amigos online", "amigos offline"],
        timeout=timeout,
        debug_tag="modal_convite_direto",
    )
    return atual


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(
        None,
        _normalize_text(a),
        _normalize_text(b),
    ).ratio()


def _find_nick_checkbox(
    win,
    nick: str,
    offset_x: int,
    min_similarity: float = 0.72,
) -> Optional[tuple[int, int, np.ndarray, object]]:
    img, atual = _capture_window_bgr(win)
    items = _ocr_items(img)

    best_points = None
    best_score = 0.0
    best_text_score = 0.0
    normalized_nick = _normalize_text(nick)

    for points, text, score in items:
        normalized_text = _normalize_text(text)
        if score < 0.35:
            continue
        similarity = _similarity(normalized_text, normalized_nick)
        if normalized_nick in normalized_text:
            similarity = max(similarity, 0.96)
        if similarity > best_score:
            best_score = similarity
            best_text_score = score
            best_points = points

    if not best_points or best_score < min_similarity or best_text_score < 0.35:
        return None

    xs = [point[0] for point in best_points]
    ys = [point[1] for point in best_points]
    x_min = min(xs)
    y_center = int((min(ys) + max(ys)) / 2)

    local_x = max(10, int(x_min - offset_x))
    local_y = y_center
    screen_x = int(atual.left + local_x)
    screen_y = int(atual.top + local_y)
    return screen_x, screen_y, img, atual


def _square_patch(
    img: np.ndarray,
    win,
    screen_x: int,
    screen_y: int,
    radius: int = 11,
) -> np.ndarray:
    lx = screen_x - int(win.left)
    ly = screen_y - int(win.top)
    h, w, _ = img.shape
    return img[
        max(0, ly - radius):min(h, ly + radius),
        max(0, lx - radius):min(w, lx + radius),
    ]


def _wait_for_send_button(win, timeout: float) -> tuple[Optional[tuple[int, int]], object]:
    try:
        _, atual = _wait_for_text(
            win,
            ["1", "convite", "conite", "conuite", "envia", "enwiar", "enviar"],
            timeout=timeout,
            debug_tag="botao_envio",
        )
    except MinecraftScreenTimeout:
        atual = win

    img, atual = _capture_window_bgr(atual)
    items = _ocr_items(img)
    send_pos = _find_send_button_center(atual, items, img)
    return send_pos, atual


def _find_send_button_center(
    win,
    items: list,
    img: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int]]:
    for points, text, score in items:
        if score < 0.35:
            continue
        normalized = _normalize_text(text)

        has_one = "1" in normalized
        has_send = any(marker in normalized for marker in (
            "enviar",
            "envia",
            "enwiar",
            "enviar",
            "envian",
        ))
        has_invite = any(marker in normalized for marker in (
            "convite",
            "conite",
            "convites",
            "conuite",
            "convite",
        ))

        if has_one and (has_send or has_invite):
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            return (
                int(win.left + (min(xs) + max(xs)) / 2),
                int(win.top + (min(ys) + max(ys)) / 2),
            )

    for points, text, score in items:
        normalized = _normalize_text(text)
        if (
            score >= 0.35
            and "1" in normalized
            and any(marker in normalized for marker in (
                "con",
                "conv",
                "env",
            ))
        ):
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            return (
                int(win.left + (min(xs) + max(xs)) / 2),
                int(win.top + (min(ys) + max(ys)) / 2),
            )

    if img is None:
        return None

    height, width = img.shape[:2]
    crop_left = int(width * 0.48)
    crop_top = int(height * 0.86)
    button_crop = img[
        crop_top:int(height * 0.99),
        crop_left:int(width * 0.76),
    ]
    if button_crop.size == 0:
        return None

    button_items = _ocr_items(button_crop, scale=2.0)
    send_items = []
    invite_items = []
    invite_markers = ("convite", "conite", "conuite")

    for points, text, score in button_items:
        if score < 0.35:
            continue
        normalized = _normalize_text(text)
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        bounds = (
            min(xs) + crop_left,
            min(ys) + crop_top,
            max(xs) + crop_left,
            max(ys) + crop_top,
        )

        if any(marker in normalized for marker in ("enviar", "envia", "enwiar", "envian")):
            send_items.append(bounds)

        has_invite = any(marker in normalized for marker in invite_markers)
        has_one = "1" in normalized or any(
            normalized.startswith(prefix + marker)
            for prefix in ("l", "i")
            for marker in invite_markers
        )
        if has_invite and has_one:
            invite_items.append(bounds)

    for send_bounds in send_items:
        send_center_y = (send_bounds[1] + send_bounds[3]) / 2
        for invite_bounds in invite_items:
            invite_center_y = (invite_bounds[1] + invite_bounds[3]) / 2
            if abs(send_center_y - invite_center_y) > 40:
                continue
            x = int((min(send_bounds[0], invite_bounds[0]) + max(send_bounds[2], invite_bounds[2])) / 2)
            y = int((min(send_bounds[1], invite_bounds[1]) + max(send_bounds[3], invite_bounds[3])) / 2)
            return int(win.left + x), int(win.top + y)

    return None


def _scroll_invite_list(atual) -> object:
    pydirectinput.moveTo(
        int(atual.left + atual.width * 0.50),
        int(atual.top + atual.height * 0.55),
    )
    time.sleep(0.10)
    _scroll_wheel(-480)
    time.sleep(0.35)
    return _capture_window_bgr(atual)[1]


def _select_only_target_user(win, cfg: InviteConfig) -> None:
    atual = _open_invite_modal(win, timeout=cfg.modal_timeout)
    _select_target_user_in_modal(atual, cfg)


def _select_target_user_in_modal(win, cfg: InviteConfig) -> None:
    atual = win
    found = _find_nick_checkbox(
        atual,
        cfg.target_nick,
        cfg.checkbox_offset_x,
        cfg.min_nick_similarity,
    )

    for attempt in range(cfg.max_scroll_attempts):
        if found is not None:
            break
        if attempt >= cfg.max_scroll_attempts // 2:
            _press_arrow_scroll("down", presses=4)
        else:
            atual = _scroll_invite_list(atual)
        time.sleep(0.30)
        found = _find_nick_checkbox(
            atual,
            cfg.target_nick,
            cfg.checkbox_offset_x,
            cfg.min_nick_similarity,
        )

    if found is None:
        raise MinecraftInviteError(
            f"Usuario '{cfg.target_nick}' nao encontrado na lista de convite."
        )

    sx, sy, img_before, atual = found

    send_pos, atual = _wait_for_send_button(atual, timeout=2.5)
    if send_pos is None:
        _click_screen_pos(sx, sy)
        time.sleep(0.35)

        send_pos, atual = _wait_for_send_button(atual, timeout=3.5)
        if send_pos is None:
            img_after, atual = _capture_window_bgr(atual)
            patch_before = _square_patch(img_before, atual, sx, sy)
            patch_after = _square_patch(img_after, atual, sx, sy)
            if patch_before.size and patch_after.size:
                diff = float(
                    np.mean(
                        np.abs(
                            patch_after.astype(np.float32)
                            - patch_before.astype(np.float32)
                        )
                    )
                )
                if diff < 3.0:
                    raise MinecraftInviteError(
                        f"Falha ao confirmar a selecao de '{cfg.target_nick}'."
                    )

    if send_pos is None:
        raise MinecraftInviteError(
            f"A selecao de '{cfg.target_nick}' nao exibiu o botao de envio."
        )
    _click_screen_pos(*send_pos)
    time.sleep(0.8)


def invite_from_social_panel_sync(cfg: InviteConfig) -> str:
    _validate_platform()
    cfg.target_nick = _validate_nick(cfg.target_nick)
    win = _get_minecraft_window(timeout=cfg.launch_timeout)
    win = _open_invite_from_social_panel(win, timeout=cfg.modal_timeout)
    _select_target_user_in_modal(win, cfg)
    return f"Convite enviado para {cfg.target_nick}."


def _find_world_row(win, world_name: str) -> Optional[tuple[int, int]]:
    img, atual = _capture_window_bgr(win)
    items = _ocr_items(img)
    normalized_world = _normalize_text(world_name)

    best_pos = None
    best_score = 0.0
    for points, text, score in items:
        normalized_text = _normalize_text(text)
        if score < 0.35:
            continue
        similarity = _similarity(normalized_text, normalized_world)
        if normalized_world in normalized_text:
            similarity = max(similarity, 0.96)
        if similarity > best_score:
            best_score = similarity
            xs = [point[0] for point in points]
            ys = [point[1] for point in points]
            best_pos = (
                int(atual.left + (min(xs) + max(xs)) / 2),
                int(atual.top + (min(ys) + max(ys)) / 2),
            )

    if best_pos is not None and best_score >= 0.72:
        return best_pos
    return None


def open_world_and_invite_sync(cfg: InviteConfig) -> str:
    _validate_platform()
    cfg.target_nick = _validate_nick(cfg.target_nick)
    if _find_minecraft_window() is not None:
        return MINECRAFT_ALREADY_RUNNING_MESSAGE

    os.startfile("minecraft://")
    win = _get_minecraft_window(timeout=cfg.launch_timeout)

    items, win = _wait_for_text(
        win,
        ["jogar", "jogue"],
        timeout=cfg.launch_timeout,
        debug_tag="menu_principal",
    )
    win = _click_jogar_until_menu_changes(win, items, timeout=15.0)

    _, win = _wait_for_text(
        win,
        ["mundos", cfg.world_name.lower(), "criar novo mundo"],
        timeout=35.0,
        debug_tag="lista_mundos",
    )

    world_pos = _find_world_row(win, cfg.world_name)
    if world_pos is not None:
        _click_screen_pos(*world_pos)
    else:
        win = _rel_click(win, 0.35, 0.32)
    time.sleep(0.8)

    win = _wait_until_in_world(win, timeout=cfg.world_load_timeout)

    pydirectinput.press("esc")
    time.sleep(0.8)
    _select_only_target_user(win, cfg)
    return (
        f"Convite enviado para {cfg.target_nick} "
        f"no mundo {cfg.world_name}."
    )