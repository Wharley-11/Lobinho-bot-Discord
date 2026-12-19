from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import discord

if TYPE_CHECKING:
    from cogs.truco import TrucoLobby


LobbyAction = Callable[[discord.Interaction], Awaitable[None]]
CardAction = Callable[..., Awaitable[None]]  # (interaction, code, *, face_down=False)


def build_lobby_embed(lobby: TrucoLobby, timeout_sec: float) -> discord.Embed:
    count = len(lobby.players)
    mode = (
        "X1 (2 jogadores)"
        if count == 2
        else "Duplas (4 jogadores)"
        if count == 4
        else "Aguardando"
    )

    embed = discord.Embed(
        title="Mesa de Truco",
        description=f"Estado: {mode} | Janela: {int(timeout_sec)}s por entrada",
        color=discord.Color.dark_grey(),
    )

    if lobby.players:
        lines = [f"{i + 1}. {member.display_name}" for i, member in enumerate(lobby.players)]
        value = "\n".join(lines)
    else:
        value = "Nenhum jogador na fila."

    embed.add_field(name=f"Ordem ({count}/4)", value=value, inline=False)
    embed.set_footer(text="Apenas participantes na fila podem iniciar X1 ou cancelar.")
    return embed


class TrucoLobbyView(discord.ui.View):
    def __init__(
        self,
        channel_id: int,
        player_ids: list[int],
        *,
        on_join: LobbyAction,
        on_leave: LobbyAction,
        on_start_x1: LobbyAction,
        on_cancel: LobbyAction,
        timeout: float = 60.0,
    ):
        super().__init__(timeout=timeout)
        self.channel_id = channel_id
        self.player_ids = list(player_ids)
        self._on_join = on_join
        self._on_leave = on_leave
        self._on_start_x1 = on_start_x1
        self._on_cancel = on_cancel
        self.message: discord.Message | None = None
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        count = len(self.player_ids)
        self.join_button.disabled = count >= 4
        self.leave_button.disabled = count == 0
        self.start_x1_button.disabled = count != 2

    def refresh(self, player_ids: list[int]) -> None:
        self.player_ids = list(player_ids)
        self._sync_buttons()

    async def _guard_participant(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.player_ids:
            return True
        await interaction.response.send_message(
            "Apenas quem esta na fila pode executar esta acao.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(label="Entrar", style=discord.ButtonStyle.secondary, row=0)
    async def join_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_join(interaction)

    @discord.ui.button(label="Sair", style=discord.ButtonStyle.secondary, row=0)
    async def leave_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_participant(interaction):
            return
        await self._on_leave(interaction)

    @discord.ui.button(label="Iniciar X1", style=discord.ButtonStyle.primary, row=0)
    async def start_x1_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_participant(interaction):
            return
        await self._on_start_x1(interaction)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.danger, row=0)
    async def cancel_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_participant(interaction):
            return
        await self._on_cancel(interaction)

    async def on_timeout(self) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


def build_match_embed(
    players: list[discord.Member],
    *,
    scores: tuple[int, int] = (0, 0),
    hand_value: int = 1,
    turn_index: int = 0,
    vira_label: str = "-",
    table_lines: list[str] | None = None,
    pending_truco: bool = False,
) -> discord.Embed:
    is_x1 = len(players) == 2
    title = "Truco - X1" if is_x1 else "Truco - Duplas"
    current_player = players[turn_index % len(players)].display_name

    embed = discord.Embed(title=title, color=discord.Color.dark_teal())

    if is_x1:
        placar = (
            f"{players[0].display_name} {scores[0]} x {scores[1]} {players[1].display_name}"
        )
        times = f"1. {players[0].display_name}\n2. {players[1].display_name}"
    else:
        placar = f"Nos {scores[0]} x {scores[1]} Eles"
        times = (
            f"Nos (1 e 3): {players[0].display_name}, {players[2].display_name}\n"
            f"Eles (2 e 4): {players[1].display_name}, {players[3].display_name}"
        )

    embed.add_field(name="Placar", value=placar, inline=True)
    embed.add_field(name="Mao", value=f"{hand_value} ponto(s)", inline=True)
    embed.add_field(name="Vira", value=vira_label, inline=True)
    embed.add_field(name="Jogadores", value=times, inline=False)

    mesa = "\n".join(table_lines) if table_lines else "Nenhuma carta na mesa."
    embed.add_field(name="Mesa", value=mesa, inline=False)

    status = "Aguardando resposta de truco" if pending_truco else f"Vez de {current_player}"
    embed.set_footer(text=status)
    return embed


class _HandSelect(discord.ui.Select):
    def __init__(
        self,
        cards: list[tuple[str, str]],
        on_play: CardAction,
        *,
        face_down: bool = False,
    ):
        options = [
            discord.SelectOption(label=label, value=code) for code, label in cards[:3]
        ] or [discord.SelectOption(label="Sem cartas", value="none")]
        placeholder = (
            "Esconder carta no baralho" if face_down else "Jogar carta da mao"
        )
        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            options=options,
            disabled=not cards,
            row=2 if face_down else 1,
        )
        self._on_play = on_play
        self._face_down = face_down

    async def callback(self, interaction: discord.Interaction) -> None:
        code = self.values[0]
        if code == "none":
            await interaction.response.send_message(
                "Sem cartas disponiveis.", ephemeral=True
            )
            return
        await self._on_play(interaction, code, face_down=self._face_down)


class TrucoMatchView(discord.ui.View):
    def __init__(
        self,
        player_ids: list[int],
        *,
        on_view_hand: LobbyAction,
        on_call_truco: LobbyAction,
        on_accept: LobbyAction,
        on_fold: LobbyAction,
        on_end_match: LobbyAction,
        on_play_card: CardAction,
        hand_cards: list[tuple[str, str]] | None = None,
        pending_truco: bool = False,
        round_number: int = 1,
        next_truco_value: int | None = 3,
        timeout: float = 3600.0,
    ):
        super().__init__(timeout=timeout)
        self.player_ids = set(player_ids)
        self._on_view_hand = on_view_hand
        self._on_call_truco = on_call_truco
        self._on_accept = on_accept
        self._on_fold = on_fold
        self._on_end_match = on_end_match
        self._on_play_card = on_play_card
        self.message: discord.Message | None = None

        cards = hand_cards or []
        self.hand_select = _HandSelect(cards, self._on_play_card, face_down=False)
        self.hide_select = _HandSelect(cards, self._on_play_card, face_down=True)
        self.add_item(self.hand_select)
        self.add_item(self.hide_select)

        self._apply_truco_label(next_truco_value)
        self.set_state(pending_truco=pending_truco, round_number=round_number)

    def _apply_truco_label(self, next_val: int | None) -> None:
        labels = {3: "Truco", 6: "Seis", 9: "Nove", 12: "Doze"}
        self.truco_button.label = labels.get(next_val or 3, "Truco")

    def set_state(self, *, pending_truco: bool, round_number: int) -> None:
        self.truco_button.disabled = pending_truco or round_number < 2
        self.accept_button.disabled = not pending_truco
        self.fold_button.disabled = not pending_truco
        self.hand_select.disabled = pending_truco or not self.hand_select.options
        self.hide_select.disabled = (
            pending_truco or round_number < 2 or not self.hide_select.options
        )

    async def _guard_player(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id in self.player_ids:
            return True
        await interaction.response.send_message(
            "Voce nao faz parte desta partida.",
            ephemeral=True,
        )
        return False

    @discord.ui.button(label="Ver mao", style=discord.ButtonStyle.secondary, row=0)
    async def hand_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_player(interaction):
            return
        await self._on_view_hand(interaction)

    @discord.ui.button(label="Truco", style=discord.ButtonStyle.primary, row=0)
    async def truco_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_player(interaction):
            return
        await self._on_call_truco(interaction)

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.success, row=0)
    async def accept_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_player(interaction):
            return
        await self._on_accept(interaction)

    @discord.ui.button(label="Correr", style=discord.ButtonStyle.danger, row=0)
    async def fold_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_player(interaction):
            return
        await self._on_fold(interaction)

    @discord.ui.button(label="Encerrar", style=discord.ButtonStyle.secondary, row=0)
    async def end_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if not await self._guard_player(interaction):
            return
        await self._on_end_match(interaction)