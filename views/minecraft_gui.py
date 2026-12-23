from __future__ import annotations

from collections.abc import Awaitable, Callable

import discord

from services.seed_finder import SeedConfig

HubAction = Callable[[discord.Interaction], Awaitable[None]]
QuickFindCallback = Callable[[discord.Interaction, str, int, int, int], Awaitable[None]]
QuickScanCallback = Callable[[discord.Interaction, int, int, int], Awaitable[None]]
QuickMapCallback = Callable[[discord.Interaction, int, int, int], Awaitable[None]]
QuickNetherCallback = Callable[[discord.Interaction, int, int, int, str], Awaitable[None]]
QuickEditPinCallback = Callable[
    [discord.Interaction, str, int, int, int, str, str], Awaitable[None]
]


def build_minecraft_hub_embed(
    config: SeedConfig,
    *,
    cache_entries: int,
    pins_count: int,
) -> discord.Embed:
    embed = discord.Embed(
        title="Hub Minecraft — Lobinho",
        description=(
            "Escolha uma ferramenta de exploracao abaixo ou abra o **Server** "
            "para acessar o `painel.py`."
        ),
        color=discord.Color.dark_teal(),
    )
    embed.add_field(name="Seed padrao", value=f"`{config.seed}`", inline=True)
    embed.add_field(
        name="Edicao / Versao",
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
            "• **Buscar estrutura**: localiza a ocorrencia mais proxima\n"
            "• **Escanear area**: varre arredores e permite abrir thread de expedicao\n"
            "• **Nether Link**: converte Overworld <-> Nether (8:1)\n"
            "• **Marcadores**: lista pins salvos na minha memória :)\n"
            "• **Mapa**: gera imagem do Overworld com biomas, estruturas e pins\n"
            "• **Seed / Cache**: exibe configuracao ativa e estado do cache\n"
            "• **Server**: abre a GUI do servidor (`painel.py`)"
        ),
        inline=False,
    )
    embed.set_footer(
        text="Dica: comandos diretos como /find_structures e /pins continuam ativos."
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
                "Informe coordenadas validas no formato `x y z` (ex.: `120 64 -300`).",
                ephemeral=True,
            )
            return
        await self._on_submit_cb(interaction, self.estrutura.value.strip(), x, y, z)


class _QuickScanModal(discord.ui.Modal, title="Escanear area"):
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


class _QuickMapModal(discord.ui.Modal, title="Mapa do Overworld"):
    coords_radius = discord.ui.TextInput(
        label="Centro e raio (x z raio)",
        placeholder="Ex.: 0 0 512",
        default="0 0 512",
        max_length=40,
    )

    def __init__(self, on_submit_cb: QuickMapCallback) -> None:
        super().__init__()
        self._on_submit_cb = on_submit_cb

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords_radius.value.replace(",", " ").split()
            if len(parts) not in (2, 3):
                raise ValueError
            x, z = int(parts[0]), int(parts[1])
            radius = int(parts[2]) if len(parts) == 3 else 512
        except ValueError:
            await interaction.response.send_message(
                "Use o formato `x z` ou `x z raio` (ex.: `0 0 512`).",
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
        label="Dimensao atual (overworld ou nether)",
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


class EditPinModal(discord.ui.Modal, title="Editar marcador"):
    coords = discord.ui.TextInput(
        label="Novas coordenadas (x y z)",
        placeholder="Ex.: 120 64 -300",
        max_length=40,
    )
    note = discord.ui.TextInput(
        label="Nota",
        required=False,
        max_length=120,
    )
    image_url = discord.ui.TextInput(
        label="URL da foto/print (opcional)",
        required=False,
        max_length=300,
    )
    pin_icon_url = discord.ui.TextInput(
        label="URL do ícone PNG (16x16 ou 32x32)",
        required=False,
        max_length=300,
    )

    def __init__(
        self,
        pin_name: str,
        *,
        current_x: int,
        current_y: int,
        current_z: int,
        current_note: str = "",
        current_image_url: str = "",
        current_pin_icon_url: str = "",
        on_submit_cb: QuickEditPinCallback,
    ) -> None:
        super().__init__(title=f"Editar: {pin_name[:35]}")
        self._pin_name = pin_name
        self._on_submit_cb = on_submit_cb
        self.coords.default = f"{current_x} {current_y} {current_z}"
        self.note.default = current_note
        self.image_url.default = current_image_url
        self.pin_icon_url.default = current_pin_icon_url

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords.value.replace(",", " ").split()
            if len(parts) != 3:
                raise ValueError
            x, y, z = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            await interaction.response.send_message(
                "Informe coordenadas validas no formato `x y z`.",
                ephemeral=True,
            )
            return

        await self._on_submit_cb(
            interaction,
            self._pin_name,
            x,
            y,
            z,
            self.note.value.strip(),
            self.image_url.value.strip(),
            self.pin_icon_url.value.strip(),
        )


class MinecraftHubView(discord.ui.View):
    def __init__(
        self,
        *,
        on_quick_find: QuickFindCallback,
        on_quick_scan: QuickScanCallback,
        on_quick_map: QuickMapCallback,
        on_quick_nether: QuickNetherCallback,
        on_open_pins: HubAction,
        on_open_seed_info: HubAction,
        on_open_server_panel: HubAction,
        timeout: float = 300.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self._on_quick_find = on_quick_find
        self._on_quick_scan = on_quick_scan
        self._on_quick_map = on_quick_map
        self._on_quick_nether = on_quick_nether
        self._on_open_pins = on_open_pins
        self._on_open_seed_info = on_open_seed_info
        self._on_open_server_panel = on_open_server_panel

    @discord.ui.button(label="Buscar estrutura", style=discord.ButtonStyle.secondary, row=0)
    async def find_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickFindModal(self._on_quick_find))

    @discord.ui.button(label="Escanear area", style=discord.ButtonStyle.secondary, row=0)
    async def scan_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickScanModal(self._on_quick_scan))

    @discord.ui.button(label="Nether Link", style=discord.ButtonStyle.secondary, row=0)
    async def nether_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickNetherModal(self._on_quick_nether))

    @discord.ui.button(label="Mapa", style=discord.ButtonStyle.secondary, row=1)
    async def map_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await interaction.response.send_modal(_QuickMapModal(self._on_quick_map))

    @discord.ui.button(label="Marcadores", style=discord.ButtonStyle.secondary, row=1)
    async def pins_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_pins(interaction)

    @discord.ui.button(label="Seed / Cache", style=discord.ButtonStyle.secondary, row=1)
    async def seed_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_seed_info(interaction)

    # Opcao unica dedicada ao painel do servidor (views/painel.py)
    @discord.ui.button(label="Server", style=discord.ButtonStyle.success, row=2)
    async def server_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_open_server_panel(interaction)

    # Fechar a GUI
    @discord.ui.button(label="Fechar", style=discord.ButtonStyle.danger, row=2)
    async def close_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.stop()
        if interaction.message is not None:
            try:
                await interaction.message.delete()
                return
            except discord.HTTPException:
                pass
        await interaction.response.edit_message(
            content="Hub Minecraft fechado.",
            embed=None,
            view=None,
        )