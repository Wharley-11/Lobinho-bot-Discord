from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

from services.seed_finder import SeedConfig, SeedFinderService, convert_dimension
from views.painel import PainelHubView, criar_embed_painel
from views.seed_gui import (
    HitsPaginationView,
    NetherLinkView,
    PinsPaginationView,
    build_hits_embed,
    build_pins_embed,
    build_seed_info_embed,
)

if TYPE_CHECKING:
    from cogs.seed_finder import SeedFinderCog
    from cogs.servidor import Servidor

HubAction = Callable[[discord.Interaction], Awaitable[None]]
QuickFindCallback = Callable[[discord.Interaction, str, int, int, int], Awaitable[None]]
QuickScanCallback = Callable[[discord.Interaction, int, int, int], Awaitable[None]]
QuickNetherCallback = Callable[[discord.Interaction, int, int, int, str], Awaitable[None]]


def _build_hub_embed(
    config: SeedConfig,
    *,
    cache_entries: int,
    pins_count: int,
) -> discord.Embed:
    embed = discord.Embed(
        title="Hub Minecraft — Lobinho",
        description=(
            "Escolha uma ferramenta de exploração abaixo ou abra **Server** "
            "para acessar o painel do servidor."
        ),
        color=discord.Color.dark_teal(),
    )
    embed.add_field(name="Seed padrão", value=f"`{config.seed}`", inline=True)
    embed.add_field(
        name="Edição / Versão",
        value=f"{config.edition} ({config.version})",
        inline=True,
    )
    embed.add_field(
        name="Estado local",
        value=f"Cache: {cache_entries} | Pins: {pins_count}",
        inline=True,
    )
    embed.add_field(
        name="Ferramentas integradas",
        value=(
            "• **Buscar estrutura**: localiza a ocorrência mais próxima\n"
            "• **Escanear área**: varre arredores e pagina resultados\n"
            "• **Nether Link**: converte Overworld ↔ Nether (8:1)\n"
            "• **Marcadores**: lista pins salvos no SQLite\n"
            "• **Seed / Cache**: exibe configuração ativa\n"
            "• **Server**: abre o painel de controle do servidor"
        ),
        inline=False,
    )
    embed.set_footer(
        text="Comandos diretos como /find_structures e /pins continuam ativos."
    )
    return embed


class _QuickFindModal(discord.ui.Modal, title="Buscar estrutura"):
    estrutura = discord.ui.TextInput(
        label="Estrutura",
        placeholder="Ex.: village, ancient_city, trial_chambers",
        max_length=64,
    )
    coords = discord.ui.TextInput(
        label="Coordenadas (x y z)",
        placeholder="Ex.: 0 64 0",
        max_length=40,
    )

    def __init__(self, on_submit_cb: QuickFindCallback) -> None:
        super().__init__()
        self._on_submit_cb = on_submit_cb

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords.value.replace(",", " ").split()
            if len(parts) != 3:
                raise ValueError
            x, y, z = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            await interaction.response.send_message(
                "Informe coordenadas válidas no formato `x y z` (ex.: `120 64 -300`).",
                ephemeral=True,
            )
            return
        await self._on_submit_cb(interaction, self.estrutura.value.strip(), x, y, z)


class _QuickScanModal(discord.ui.Modal, title="Escanear área"):
    coords_radius = discord.ui.TextInput(
        label="Origem e raio (x z raio)",
        placeholder="Ex.: 0 0 1024",
        max_length=40,
    )

    def __init__(self, on_submit_cb: QuickScanCallback) -> None:
        super().__init__()
        self._on_submit_cb = on_submit_cb

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords_radius.value.replace(",", " ").split()
            if len(parts) not in (2, 3):
                raise ValueError
            x, z = int(parts[0]), int(parts[1])
            radius = int(parts[2]) if len(parts) == 3 else 1024
        except ValueError:
            await interaction.response.send_message(
                "Use o formato `x z` ou `x z raio` (ex.: `0 0 1024`).",
                ephemeral=True,
            )
            return
        await self._on_submit_cb(interaction, x, z, radius)


class _QuickNetherModal(discord.ui.Modal, title="Nether Link"):
    coords = discord.ui.TextInput(
        label="Coordenadas (x y z)",
        placeholder="Ex.: 800 64 -400",
        max_length=40,
    )
    dimension = discord.ui.TextInput(
        label="Dimensão atual (overworld ou nether)",
        default="overworld",
        max_length=16,
    )

    def __init__(self, on_submit_cb: QuickNetherCallback) -> None:
        super().__init__()
        self._on_submit_cb = on_submit_cb

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords.value.replace(",", " ").split()
            if len(parts) != 3:
                raise ValueError
            x, y, z = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            await interaction.response.send_message(
                "Use o formato `x y z` (ex.: `800 64 -400`).",
                ephemeral=True,
            )
            return
        await self._on_submit_cb(
            interaction, x, y, z, self.dimension.value.strip().lower()
        )


class _MinecraftHubView(discord.ui.View):
    def __init__(
        self,
        *,
        on_quick_find: QuickFindCallback,
        on_quick_scan: QuickScanCallback,
        on_quick_nether: QuickNetherCallback,
        on_open_pins: HubAction,
        on_open_seed_info: HubAction,
        on_open_server_panel: HubAction,
        timeout: float = 300.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self._on_quick_find = on_quick_find
        self._on_quick_scan = on_quick_scan
        self._on_quick_nether = on_quick_nether
        self._on_open_pins = on_open_pins
        self._on_open_seed_info = on_open_seed_info
        self._on_open_server_panel = on_open_server_panel

    @discord.ui.button(
        label="Buscar estrutura", style=discord.ButtonStyle.secondary, row=0
    )
    async def find_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickFindModal(self._on_quick_find))

    @discord.ui.button(
        label="Escanear área", style=discord.ButtonStyle.secondary, row=0
    )
    async def scan_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickScanModal(self._on_quick_scan))

    @discord.ui.button(
        label="Nether Link", style=discord.ButtonStyle.secondary, row=0
    )
    async def nether_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickNetherModal(self._on_quick_nether))

    @discord.ui.button(
        label="Marcadores", style=discord.ButtonStyle.secondary, row=1
    )
    async def pins_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_pins(interaction)

    @discord.ui.button(
        label="Seed / Cache", style=discord.ButtonStyle.secondary, row=1
    )
    async def seed_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_seed_info(interaction)

    @discord.ui.button(label="Server", style=discord.ButtonStyle.success, row=2)
    async def server_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_server_panel(interaction)


class MinecraftCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _get_seed_service(self) -> SeedFinderService | None:
        cog: Any = self.bot.get_cog("SeedFinderCog")
        if cog is not None and hasattr(cog, "service"):
            return cog.service  # type: ignore[no-any-return]
        return None

    def _get_servidor_cog(self) -> Servidor | None:
        cog = self.bot.get_cog("Servidor")
        return cog if cog is not None else None  # type: ignore[return-value]

    def _build_hub_payload(
        self, guild_id: int | None
    ) -> tuple[discord.Embed, _MinecraftHubView]:
        service = self._get_seed_service()
        if service is None:
            raise RuntimeError("SeedFinderCog não está carregado.")

        pins_count = len(service.pins.list_pins(guild_id)) if guild_id is not None else 0
        embed = _build_hub_embed(
            service.config,
            cache_entries=service.cache_entries,
            pins_count=pins_count,
        )

        async def _quick_find(
            interaction: discord.Interaction, estrutura: str, x: int, y: int, z: int
        ) -> None:
            await interaction.response.defer()
            hits = await service.find_structures(estrutura, x, y, z)
            view = HitsPaginationView(
                title=f"Estrutura: {estrutura}",
                hits=hits,
                footer=f"Origem ({x}, {y}, {z})",
            )
            await interaction.followup.send(
                embed=build_hits_embed(
                    view.title, hits, 0, view.per_page, footer=view.footer
                ),
                view=view,
            )

        async def _quick_scan(
            interaction: discord.Interaction, x: int, z: int, radius: int
        ) -> None:
            await interaction.response.defer()
            hits = await service.scan_area(x, z, radius=radius)
            view = HitsPaginationView(
                title=f"Scan ({x}, {z}) - Raio {radius}m",
                hits=hits,
                footer=f"Seed {service.config.seed}",
            )
            await interaction.followup.send(
                embed=build_hits_embed(
                    view.title, hits, 0, view.per_page, footer=view.footer
                ),
                view=view,
            )

        async def _quick_nether(
            interaction: discord.Interaction, x: int, y: int, z: int, dim: str
        ) -> None:
            dest_dim, dx, dy, dz = convert_dimension(x, y, z, dim)
            view = NetherLinkView(dim, x, y, z, dest_dim, dx, dy, dz)
            await interaction.response.send_message(
                embed=view.build_embed(), view=view, ephemeral=True
            )

        async def _open_pins(interaction: discord.Interaction) -> None:
            if interaction.guild is None:
                await interaction.response.send_message(
                    "Marcadores só funcionam em servidores.", ephemeral=True
                )
                return
            seed_cog: Any = self.bot.get_cog("SeedFinderCog")
            if seed_cog is None:
                await interaction.response.send_message(
                    "SeedFinderCog não está carregado.", ephemeral=True
                )
                return
            records, view = seed_cog.build_pins_view(interaction.guild.id)
            await interaction.response.send_message(
                embed=build_pins_embed(records, 0, view.per_page),
                view=view,
                ephemeral=True,
            )

        async def _open_seed_info(interaction: discord.Interaction) -> None:
            embed_info = build_seed_info_embed(service.config, service.cache_entries)
            await interaction.response.send_message(embed=embed_info, ephemeral=True)

        async def _open_server_panel(interaction: discord.Interaction) -> None:
            servidor_cog = self._get_servidor_cog()
            if servidor_cog is None:
                await interaction.response.send_message(
                    "O cog de servidor (`cogs.servidor`) não está carregado.",
                    ephemeral=True,
                )
                return

            async def _voltar_hub(back_inter: discord.Interaction) -> None:
                hub_embed, hub_view = self._build_hub_payload(
                    back_inter.guild.id if back_inter.guild else None
                )
                await back_inter.response.edit_message(embed=hub_embed, view=hub_view)

            panel_view = PainelHubView(servidor_cog, _voltar_hub)
            await interaction.response.edit_message(
                embed=criar_embed_painel(),
                view=panel_view,
            )

        view = _MinecraftHubView(
            on_quick_find=_quick_find,
            on_quick_scan=_quick_scan,
            on_quick_nether=_quick_nether,
            on_open_pins=_open_pins,
            on_open_seed_info=_open_seed_info,
            on_open_server_panel=_open_server_panel,
        )
        return embed, view

    @commands.hybrid_command(
        name="minecraft",
        description="Abre o hub interativo de ferramentas e o painel do servidor.",
    )
    async def minecraft(self, ctx: commands.Context) -> None:
        try:
            embed, view = self._build_hub_payload(ctx.guild.id if ctx.guild else None)
        except RuntimeError as exc:
            await ctx.reply(str(exc), mention_author=False)
            return

        await ctx.reply(embed=embed, view=view, mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MinecraftCog(bot))