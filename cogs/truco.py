from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import discord
from discord.ext import commands

from core.config import TRUCO_CHANNEL_ID
from services.truco import (
    TrucoActionError,
    TrucoCard,
    TrucoDeckService,
    TrucoEngine,
    TrucoPhase,
)
from views.truco_gui import (
    TrucoLobbyView,
    TrucoMatchView,
    build_lobby_embed,
    build_match_embed,
)


def _channel_command():
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.channel.id == TRUCO_CHANNEL_ID

    return commands.check(predicate)


@dataclass
class TrucoLobby:
    channel_id: int
    players: list[discord.Member] = field(default_factory=list)
    started: bool = False
    expire_task: asyncio.Task | None = None
    message: discord.Message | None = None
    view: TrucoLobbyView | None = None


@dataclass
class TrucoMatch:
    channel_id: int
    players: list[discord.Member]
    deck_id: str = ""
    engine: TrucoEngine | None = None
    threads: dict[int, discord.Thread] = field(default_factory=dict)
    table_thread: discord.Thread | None = None
    message: discord.Message | None = None
    view: TrucoMatchView | None = None


class TrucoCog(commands.Cog):
    def __init__(self, bot: commands.Bot, lobby_timeout_sec: float = 60.0):
        self.bot = bot
        self.lobby_timeout_sec = lobby_timeout_sec
        self._lobbies: dict[int, TrucoLobby] = {}
        self._matches: dict[int, TrucoMatch] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._deck_service = TrucoDeckService()

    def _get_lock(self, channel_id: int) -> asyncio.Lock:
        return self._locks.setdefault(channel_id, asyncio.Lock())

    def _cancel_timer(self, lobby: TrucoLobby) -> None:
        if lobby.expire_task and not lobby.expire_task.done():
            lobby.expire_task.cancel()
        lobby.expire_task = None

    def _consume_lobby_locked(self, channel_id: int) -> list[discord.Member]:
        lobby = self._lobbies.pop(channel_id)
        lobby.started = True
        self._cancel_timer(lobby)
        if lobby.view is not None:
            lobby.view.stop()
        return list(lobby.players)

    async def _expire_lobby(self, channel_id: int) -> None:
        try:
            await asyncio.sleep(self.lobby_timeout_sec)
        except asyncio.CancelledError:
            return

        async with self._get_lock(channel_id):
            lobby = self._lobbies.get(channel_id)
            if not lobby or lobby.started:
                return

            self._lobbies.pop(channel_id, None)
            if lobby.view is not None:
                lobby.view.stop()
                for item in lobby.view.children:
                    if isinstance(item, discord.ui.Button):
                        item.disabled = True

            if lobby.message is not None:
                try:
                    embed = build_lobby_embed(lobby, self.lobby_timeout_sec)
                    embed.set_footer(text="Lobby expirado por inatividade.")
                    await lobby.message.edit(embed=embed, view=lobby.view)
                except discord.HTTPException:
                    pass

            channel = self.bot.get_channel(channel_id)
            if isinstance(channel, discord.abc.Messageable):
                await channel.send("Lobby de truco expirado por inatividade.")

    def _build_lobby_view(
        self, channel_id: int, players: list[discord.Member]
    ) -> TrucoLobbyView:
        return TrucoLobbyView(
            channel_id=channel_id,
            player_ids=[m.id for m in players],
            on_join=self._on_lobby_join,
            on_leave=self._on_lobby_leave,
            on_start_x1=self._on_lobby_start_x1,
            on_cancel=self._on_lobby_cancel,
            timeout=self.lobby_timeout_sec,
        )

    async def _sync_lobby_message(
        self,
        channel: discord.abc.Messageable,
        lobby: TrucoLobby,
        *,
        ctx: commands.Context | None = None,
        interaction: discord.Interaction | None = None,
    ) -> None:
        embed = build_lobby_embed(lobby, self.lobby_timeout_sec)
        player_ids = [m.id for m in lobby.players]

        if lobby.view is None:
            lobby.view = self._build_lobby_view(lobby.channel_id, lobby.players)
        else:
            lobby.view.refresh(player_ids)

        try:
            if lobby.message is None:
                if interaction is not None and not interaction.response.is_done():
                    await interaction.response.send_message(
                        embed=embed, view=lobby.view
                    )
                    lobby.message = await interaction.original_response()
                elif ctx is not None:
                    lobby.message = await ctx.send(embed=embed, view=lobby.view)
                else:
                    lobby.message = await channel.send(embed=embed, view=lobby.view)
                lobby.view.message = lobby.message
                return

            await lobby.message.edit(embed=embed, view=lobby.view)
            lobby.view.message = lobby.message
        except discord.HTTPException:
            lobby.message = await channel.send(embed=embed, view=lobby.view)
            lobby.view.message = lobby.message

    async def _add_member_to_lobby(
        self,
        channel_id: int,
        member: discord.Member,
        channel: discord.abc.Messageable,
        *,
        ctx: commands.Context | None = None,
        interaction: discord.Interaction | None = None,
    ) -> tuple[str, list[discord.Member] | None]:
        async with self._get_lock(channel_id):
            if channel_id in self._matches:
                return "match_active", None

            lobby = self._lobbies.get(channel_id)
            if lobby is None or lobby.started:
                lobby = TrucoLobby(channel_id=channel_id)
                self._lobbies[channel_id] = lobby

            if any(p.id == member.id for p in lobby.players):
                return "already_in", None

            if len(lobby.players) >= 4:
                return "full", None

            lobby.players.append(member)
            self._cancel_timer(lobby)
            lobby.expire_task = self.bot.loop.create_task(
                self._expire_lobby(channel_id)
            )

            if len(lobby.players) < 4:
                await self._sync_lobby_message(
                    channel, lobby, ctx=ctx, interaction=interaction
                )
                return "queued", None

            players = self._consume_lobby_locked(channel_id)
            if lobby.message is not None:
                try:
                    await lobby.message.edit(view=None)
                except discord.HTTPException:
                    pass
            return "ready", players

    async def _on_lobby_join(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        channel = interaction.channel
        if not isinstance(channel, discord.abc.Messageable):
            return

        status, players = await self._add_member_to_lobby(
            channel.id, interaction.user, channel, interaction=interaction
        )

        if status == "match_active":
            await interaction.response.send_message(
                "Ja existe uma partida em andamento neste canal.", ephemeral=True
            )
        elif status == "already_in":
            await interaction.response.send_message(
                "Voce ja esta na fila.", ephemeral=True
            )
        elif status == "full":
            await interaction.response.send_message(
                "A fila ja esta completa.", ephemeral=True
            )
        elif status == "queued":
            if not interaction.response.is_done():
                await interaction.response.defer()
        elif status == "ready" and players is not None:
            if not interaction.response.is_done():
                await interaction.response.defer()
            await self._start_match(channel, players)

    async def _on_lobby_leave(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None or not isinstance(channel, discord.abc.Messageable):
            return

        async with self._get_lock(channel.id):
            lobby = self._lobbies.get(channel.id)
            if lobby is None or lobby.started:
                await interaction.response.send_message(
                    "Nao ha lobby ativo.", ephemeral=True
                )
                return

            before = len(lobby.players)
            lobby.players = [p for p in lobby.players if p.id != interaction.user.id]
            if len(lobby.players) == before:
                await interaction.response.send_message(
                    "Voce nao esta na fila.", ephemeral=True
                )
                return

            if not lobby.players:
                self._lobbies.pop(channel.id, None)
                self._cancel_timer(lobby)
                if lobby.view is not None:
                    lobby.view.stop()
                if lobby.message is not None:
                    try:
                        await lobby.message.edit(
                            content="Lobby cancelado (sem jogadores).",
                            embed=None,
                            view=None,
                        )
                    except discord.HTTPException:
                        pass
                await interaction.response.send_message(
                    "Voce saiu e o lobby foi encerrado.", ephemeral=True
                )
                return

            self._cancel_timer(lobby)
            lobby.expire_task = self.bot.loop.create_task(
                self._expire_lobby(channel.id)
            )
            await self._sync_lobby_message(channel, lobby, interaction=interaction)

    async def _on_lobby_start_x1(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None or not isinstance(channel, discord.abc.Messageable):
            return

        async with self._get_lock(channel.id):
            lobby = self._lobbies.get(channel.id)
            if lobby is None or lobby.started:
                await interaction.response.send_message(
                    "Nao ha lobby ativo.", ephemeral=True
                )
                return
            if len(lobby.players) != 2:
                await interaction.response.send_message(
                    "O X1 exige exatamente 2 jogadores na fila.", ephemeral=True
                )
                return

            players = self._consume_lobby_locked(channel.id)
            if lobby.message is not None:
                try:
                    await lobby.message.edit(view=None)
                except discord.HTTPException:
                    pass

        await interaction.response.defer()
        await self._start_match(channel, players)

    async def _on_lobby_cancel(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None or not isinstance(channel, discord.abc.Messageable):
            return

        async with self._get_lock(channel.id):
            lobby = self._lobbies.pop(channel.id, None)
            if lobby is None or lobby.started:
                await interaction.response.send_message(
                    "Nao ha lobby ativo.", ephemeral=True
                )
                return

            lobby.started = True
            self._cancel_timer(lobby)
            if lobby.view is not None:
                lobby.view.stop()

            if lobby.message is not None:
                try:
                    await lobby.message.edit(
                        content="Lobby cancelado.", embed=None, view=None
                    )
                except discord.HTTPException:
                    pass

        await interaction.response.send_message("Lobby cancelado.", ephemeral=True)

    @commands.hybrid_command(
        name="truco", description="Quer jogar um truco? Chama a galera!"
    )
    @_channel_command()
    async def truco_cmd(self, ctx: commands.Context):
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await ctx.reply("Use `!truco` dentro de um servidor.", mention_author=False)
            return

        channel = ctx.channel
        if not isinstance(channel, discord.abc.Messageable):
            return

        status, players = await self._add_member_to_lobby(
            channel.id, ctx.author, channel, ctx=ctx
        )

        if status == "match_active":
            await ctx.reply(
                "Ja existe uma partida em andamento neste canal.", mention_author=False
            )
        elif status == "already_in":
            await ctx.reply(
                f"{ctx.author.mention}, voce ja esta na fila.", mention_author=False
            )
        elif status == "full":
            await ctx.reply("A fila ja esta completa.", mention_author=False)
        elif status == "ready" and players is not None:
            await self._start_match(channel, players)

    @commands.hybrid_command(name="truco_start", description="Iniciar o truco agora.")
    @_channel_command()
    async def truco_start_cmd(self, ctx: commands.Context):
        if ctx.guild is None or not isinstance(ctx.author, discord.Member):
            await ctx.reply(
                "Use `!truco_start` dentro de um servidor.", mention_author=False
            )
            return

        channel = ctx.channel
        if not isinstance(channel, discord.abc.Messageable):
            return

        async with self._get_lock(channel.id):
            lobby = self._lobbies.get(channel.id)
            if lobby is None or lobby.started:
                await ctx.reply(
                    "Nao ha lobby aberto neste canal. Use `!truco` para comecar.",
                    mention_author=False,
                )
                return

            if not any(p.id == ctx.author.id for p in lobby.players):
                await ctx.reply(
                    "Apenas quem esta na fila pode iniciar a mesa com `!truco_start`.",
                    mention_author=False,
                )
                return

            count = len(lobby.players)
            if count < 2:
                await ctx.reply(
                    f"Jogadores insuficientes ({count}/4). Precisa de pelo menos 2 para X1.",
                    mention_author=False,
                )
                return

            if count == 3:
                await ctx.reply(
                    "Ha 3 jogadores na fila. Truco suporta 2 (X1) ou 4 (duplas) — "
                    "aguarde o 4o `!truco` ou cancele o lobby.",
                    mention_author=False,
                )
                return

            players = self._consume_lobby_locked(channel.id)
            if lobby.message is not None:
                try:
                    await lobby.message.edit(view=None)
                except discord.HTTPException:
                    pass

        await self._start_match(channel, players)

    def _table_lines_from_engine(self, engine: TrucoEngine) -> list[str]:
        lines: list[str] = []
        for play in engine.table:
            if play.face_down:
                lines.append(f"{play.player_name}: carta escondida")
            elif play.card is not None:
                lines.append(f"{play.player_name}: {play.card.label}")
        return lines

    def _build_match_view(self, match: TrucoMatch) -> TrucoMatchView:
        engine = match.engine
        sample_hand: list[tuple[str, str]] = []
        pending_truco = False
        if engine is not None:
            current_hand = engine.hands.get(engine.current_player_id, [])
            sample_hand = [(c.code, c.label) for c in current_hand]
            pending_truco = engine.phase == TrucoPhase.PENDING_TRUCO

        return TrucoMatchView(
            player_ids=[m.id for m in match.players],
            on_view_hand=self._on_match_view_hand,
            on_call_truco=self._on_match_call_truco,
            on_accept=self._on_match_accept,
            on_fold=self._on_match_fold,
            on_end_match=self._on_match_end,
            on_play_card=self._on_match_play_card,
            hand_cards=sample_hand,
            pending_truco=pending_truco,
        )

    async def _send_player_hand_to_thread(
        self, thread: discord.Thread, vira: TrucoCard, cards: list[TrucoCard]
    ) -> None:
        vira_embed = discord.Embed(
            title="Manilha da mesa",
            description=vira.label,
            color=discord.Color.dark_gold(),
        )
        vira_embed.set_image(url=vira.image_png)
        await thread.send(embed=vira_embed)

        for idx, card in enumerate(cards, start=1):
            card_embed = discord.Embed(
                title=f"Carta {idx}",
                description=card.label,
                color=discord.Color.dark_grey(),
            )
            card_embed.set_image(url=card.image_png)
            await thread.send(embed=card_embed)

    async def _notify_turns_in_threads(self, match: TrucoMatch) -> None:
        engine = match.engine
        if engine is None:
            return
        current_id = engine.current_player_id
        current_member = next(
            (m for m in match.players if m.id == current_id), None
        )
        current_name = current_member.display_name if current_member else "Jogador"

        for member in match.players:
            thread = match.threads.get(member.id)
            if thread is None:
                continue
            try:
                if member.id == current_id:
                    can_hide = engine.round_number >= 2
                    can_truco = engine.can_call_truco(member.id)
                    next_val = engine.next_truco_value()
                    extras: list[str] = []
                    if can_hide:
                        extras.append("pode jogar ou esconder carta")
                    else:
                        extras.append("1a rodada: obrigatorio jogar carta")
                    if can_truco and next_val is not None:
                        extras.append(f"pode pedir {next_val}")
                    await thread.send(
                        f"Seu turno! ({'; '.join(extras)})"
                    )
                else:
                    await thread.send(f"Turno de {current_name}, aguardando acao.")
            except discord.HTTPException:
                pass

    async def _sync_match_message(self, match: TrucoMatch) -> None:
        engine = match.engine
        if engine is None:
            return
        embed = build_match_embed(
            match.players,
            scores=(engine.scores[0], engine.scores[1]),
            hand_value=engine.hand_value,
            turn_index=engine.turn_index,
            vira_label=engine.vira.label,
            table_lines=self._table_lines_from_engine(engine),
            pending_truco=engine.phase == TrucoPhase.PENDING_TRUCO,
        )
        view = self._build_match_view(match)
        if match.view is not None:
            match.view.stop()
        match.view = view

        if match.message is not None:
            await match.message.edit(embed=embed, view=view)
            view.message = match.message

    async def _start_match(
        self, channel: discord.abc.Messageable, players: list[discord.Member]
    ) -> None:
        status_msg = await channel.send("Organizando as cartas...")

        try:
            deck_id, _ = await self._deck_service.create_partial_deck()

            await status_msg.edit(content="Embaralhando as cartas...")
            await self._deck_service.shuffle_deck(deck_id)

            await status_msg.edit(content="Distribuindo as maos...")
            player_ids = [m.id for m in players]
            hands, vira, first_idx, _ = await self._deck_service.deal_sequential(
                deck_id, player_ids
            )
        except Exception:
            await status_msg.edit(
                content="Nao foi possivel preparar o baralho agora. Tente novamente."
            )
            return

        engine = TrucoEngine(
            player_ids=player_ids,
            player_names={m.id: m.display_name for m in players},
            vira=vira,
            hands=hands,
            first_player_index=first_idx,
        )

        match = TrucoMatch(
            channel_id=channel.id,
            players=list(players),
            deck_id=deck_id,
            engine=engine,
        )

        if isinstance(channel, discord.TextChannel):
            # Thread publica/compartilhada da mesa para historico de jogadas
            try:
                table_thread = await channel.create_thread(
                    name="mesa-truco",
                    type=discord.ChannelType.public_thread,
                    auto_archive_duration=60,
                )
                match.table_thread = table_thread
                for member in players:
                    try:
                        await table_thread.add_user(member)
                    except discord.HTTPException:
                        pass
            except discord.Forbidden:
                await channel.send(
                    "Sem permissao para criar a thread da mesa (Create Public Threads)."
                )

            # Threads privadas temporarias por jogador
            for member in players:
                try:
                    thread = await channel.create_thread(
                        name=f"truco-{member.display_name}"[:95],
                        type=discord.ChannelType.private_thread,
                        invitable=False,
                        auto_archive_duration=60,
                    )
                    await thread.add_user(member)
                    match.threads[member.id] = thread
                    await self._send_player_hand_to_thread(
                        thread, vira, hands[member.id]
                    )
                except discord.Forbidden:
                    await channel.send(
                        f"Sem permissao para criar thread privada para {member.mention} "
                        "(verifique Create Private Threads)."
                    )

        vira_public_embed = discord.Embed(
            title="Manilha da mesa",
            description=vira.label,
            color=discord.Color.dark_gold(),
        )
        vira_public_embed.set_image(url=vira.image_png)

        embed = build_match_embed(
            match.players,
            scores=(engine.scores[0], engine.scores[1]),
            hand_value=engine.hand_value,
            turn_index=engine.turn_index,
            vira_label=vira.label,
            table_lines=[],
            pending_truco=False,
        )
        view = self._build_match_view(match)

        async with self._get_lock(channel.id):
            self._matches[channel.id] = match
            await status_msg.edit(content=None, embed=vira_public_embed)
            message = await channel.send(embed=embed, view=view)
            match.message = message
            view.message = message

        await self._notify_turns_in_threads(match)

    async def _on_match_view_hand(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None:
            return
        match = self._matches.get(channel.id)
        if match is None or match.engine is None:
            await interaction.response.send_message("Partida encerrada.", ephemeral=True)
            return

        cards = match.engine.hands.get(interaction.user.id, [])
        text = ", ".join(c.label for c in cards) if cards else "Sem cartas."
        await interaction.response.send_message(f"Sua mao: {text}", ephemeral=True)

    async def _on_match_call_truco(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None:
            return
        async with self._get_lock(channel.id):
            match = self._matches.get(channel.id)
            if match is None or match.engine is None:
                await interaction.response.send_message(
                    "Partida encerrada.", ephemeral=True
                )
                return
            try:
                next_val = match.engine.call_truco(interaction.user.id)
            except TrucoActionError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return

            if match.table_thread is not None:
                await match.table_thread.send(
                    f"{interaction.user.display_name} pediu {next_val}!"
                )
            await interaction.response.defer()
            await self._sync_match_message(match)

    async def _on_match_accept(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None:
            return
        async with self._get_lock(channel.id):
            match = self._matches.get(channel.id)
            if match is None or match.engine is None:
                await interaction.response.send_message(
                    "Partida encerrada.", ephemeral=True
                )
                return
            try:
                match.engine.respond_truco(interaction.user.id, accept=True)
            except TrucoActionError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return

            if match.table_thread is not None:
                await match.table_thread.send(
                    f"{interaction.user.display_name} aceitou! Mao vale {match.engine.hand_value}."
                )
            await interaction.response.defer()
            await self._sync_match_message(match)

    async def _on_match_fold(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None:
            return
        async with self._get_lock(channel.id):
            match = self._matches.get(channel.id)
            if match is None or match.engine is None:
                await interaction.response.send_message(
                    "Partida encerrada.", ephemeral=True
                )
                return
            try:
                result = match.engine.respond_truco(interaction.user.id, accept=False)
            except TrucoActionError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return

            if result is not None:
                await self._handle_round_resolution(channel.id, match, result)
            await interaction.response.defer()
            await self._sync_match_message(match)

    async def _handle_round_resolution(
        self, channel_id: int, match: TrucoMatch, result
    ) -> None:
        engine = match.engine
        assert engine is not None

        if match.table_thread is not None:
            try:
                await match.table_thread.purge(limit=30)
            except discord.HTTPException:
                pass
            await match.table_thread.send(
                f"{result.winner_name} ganhou a rodada {result.round_number}º! "
                f"Placar: {result.scores[0]}/{result.scores[1]}"
            )

        main_channel = self.bot.get_channel(channel_id)
        if isinstance(main_channel, discord.abc.Messageable):
            await main_channel.send(
                f"{result.winner_name} ganhou a rodada {result.round_number}º! "
                f"Placar: {result.scores[0]}/{result.scores[1]}"
            )

        if result.match_finished:
            if isinstance(main_channel, discord.abc.Messageable):
                await main_channel.send(
                    f"Fim de jogo! Vencedor: {result.winner_name} "
                    f"({result.scores[0]}/{result.scores[1]})."
                )
            await self._cleanup_match_threads(match)
            self._matches.pop(channel_id, None)
            return

        if result.hand_finished:
            await self._deck_service.shuffle_deck(match.deck_id)
            player_ids = [m.id for m in match.players]
            hands, vira, first_idx, _ = await self._deck_service.deal_sequential(
                match.deck_id, player_ids
            )
            engine.start_next_hand(vira, hands, first_idx)
            for member in match.players:
                thread = match.threads.get(member.id)
                if thread is not None:
                    await self._send_player_hand_to_thread(
                        thread, vira, hands[member.id]
                    )

        await self._notify_turns_in_threads(match)

    async def _on_match_play_card(
        self, interaction: discord.Interaction, code: str, *, face_down: bool = False
    ) -> None:
        channel = interaction.channel
        if channel is None:
            return
        async with self._get_lock(channel.id):
            match = self._matches.get(channel.id)
            if match is None or match.engine is None:
                await interaction.response.send_message(
                    "Partida encerrada.", ephemeral=True
                )
                return

            try:
                played, result = match.engine.play_card(
                    interaction.user.id, code, face_down=face_down
                )
            except TrucoActionError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return

            if match.table_thread is not None:
                if played.face_down or played.card is None:
                    await match.table_thread.send(
                        f"{played.player_name} escondeu uma carta no baralho."
                    )
                else:
                    card_embed = discord.Embed(
                        title=f"{played.player_name} jogou {played.card.label}!",
                        color=discord.Color.dark_grey(),
                    )
                    card_embed.set_image(url=played.card.image_png)
                    await match.table_thread.send(embed=card_embed)

            await interaction.response.defer()

            if result is not None:
                await self._handle_round_resolution(channel.id, match, result)
            else:
                await self._notify_turns_in_threads(match)

            if channel.id in self._matches:
                await self._sync_match_message(match)

    async def _cleanup_match_threads(self, match: TrucoMatch) -> None:
        if match.table_thread is not None:
            try:
                await match.table_thread.delete()
            except discord.HTTPException:
                pass
            match.table_thread = None

        for thread in match.threads.values():
            try:
                await thread.delete()
            except discord.HTTPException:
                pass
        match.threads.clear()

    async def _on_match_end(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if channel is None:
            return
        async with self._get_lock(channel.id):
            match = self._matches.pop(channel.id, None)
            if match is None:
                await interaction.response.send_message(
                    "Partida encerrada.", ephemeral=True
                )
                return
            if match.view is not None:
                match.view.stop()
            if match.message is not None:
                try:
                    await match.message.edit(
                        content="Partida encerrada.", embed=None, view=None
                    )
                except discord.HTTPException:
                    pass
            await self._cleanup_match_threads(match)
        await interaction.response.send_message("Partida encerrada.", ephemeral=True)

    async def cog_command_error(
        self, ctx: commands.Context, error: commands.CommandError
    ) -> None:
        err = getattr(error, "original", error)
        if isinstance(err, commands.CheckFailure):
            await ctx.reply(
                f"Use este comando apenas em <#{TRUCO_CHANNEL_ID}>.",
                mention_author=False,
            )
            return
        raise error


async def setup(bot: commands.Bot):
    await bot.add_cog(TrucoCog(bot))