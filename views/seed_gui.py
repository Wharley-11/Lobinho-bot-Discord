from __future__ import annotations

from collections.abc import Awaitable, Callable

import discord

from services.seed_finder import PinRecord, SeedConfig, StructureHit

CreatePinCallback = Callable[
    [discord.Interaction, str, int, int, int, str, str, str], Awaitable[None]
]
EditPinCallback = Callable[
    [discord.Interaction, str, int, int, int, str, str, str], Awaitable[None]
]
DeletePinCallback = Callable[[discord.Interaction, str], Awaitable[None]]


def build_hits_embed(
    title: str,
    hits: list[StructureHit],
    page: int,
    per_page: int = 6,
    *,
    footer: str = "",
) -> discord.Embed:
    total_pages = max(1, (len(hits) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    chunk = hits[page * per_page : (page + 1) * per_page]

    embed = discord.Embed(title=title, color=discord.Color.dark_teal())
    if not chunk:
        embed.description = "Nenhuma estrutura encontrada para os parametros informados."
    else:
        lines = [
            f"{i + 1 + page * per_page}. {h.name} | ({h.x}, {h.y}, {h.z}) | "
            f"{h.distance:.0f}m {h.direction}"
            for i, h in enumerate(chunk)
        ]
        embed.description = "\n".join(lines)

    meta = f"Pagina {page + 1}/{total_pages} | Total: {len(hits)}"
    embed.set_footer(text=f"{meta} | {footer}" if footer else meta)
    return embed


class HitsPaginationView(discord.ui.View):
    def __init__(
        self,
        title: str,
        hits: list[StructureHit],
        *,
        per_page: int = 6,
        footer: str = "",
        on_expedition: Callable[[discord.Interaction], Awaitable[None]] | None = None,
        timeout: float = 180.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.title = title
        self.hits = hits
        self.per_page = per_page
        self.footer = footer
        self.page = 0
        self._on_expedition = on_expedition

        if on_expedition is None:
            self.remove_item(self.expedition_button)
        self._sync()

    def _total_pages(self) -> int:
        return max(1, (len(self.hits) + self.per_page - 1) // self.per_page)

    def _sync(self) -> None:
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self._total_pages() - 1

    @discord.ui.button(label="Anterior", style=discord.ButtonStyle.secondary, row=0)
    async def prev_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.page -= 1
        self._sync()
        await interaction.response.edit_message(
            embed=build_hits_embed(
                self.title, self.hits, self.page, self.per_page, footer=self.footer
            ),
            view=self,
        )

    @discord.ui.button(label="Proxima", style=discord.ButtonStyle.secondary, row=0)
    async def next_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.page += 1
        self._sync()
        await interaction.response.edit_message(
            embed=build_hits_embed(
                self.title, self.hits, self.page, self.per_page, footer=self.footer
            ),
            view=self,
        )

    @discord.ui.button(label="Criar expedicao", style=discord.ButtonStyle.primary, row=0)
    async def expedition_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if self._on_expedition is not None:
            await self._on_expedition(interaction)


class NetherLinkView(discord.ui.View):
    def __init__(
        self,
        origin_dim: str,
        x: int,
        y: int,
        z: int,
        dest_dim: str,
        dx: int,
        dy: int,
        dz: int,
        timeout: float = 180.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.origin = (origin_dim, x, y, z)
        self.dest = (dest_dim, dx, dy, dz)
        self.showing_dest = True

    def build_embed(self) -> discord.Embed:
        dim, cx, cy, cz = self.dest if self.showing_dest else self.origin
        embed = discord.Embed(
            title=f"Coordenadas - {dim.upper()}",
            description=f"X: {cx} | Y: {cy} | Z: {cz}",
            color=discord.Color.dark_purple() if dim == "nether" else discord.Color.dark_green(),
        )
        od, ox, oy, oz = self.origin
        dd, dx, dy, dz = self.dest
        embed.set_footer(text=f"{od}: ({ox}, {oy}, {oz}) <-> {dd}: ({dx}, {dy}, {dz})")
        return embed

    @discord.ui.button(label="Alternar dimensao", style=discord.ButtonStyle.secondary)
    async def toggle_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.showing_dest = not self.showing_dest
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


def build_seed_info_embed(config: SeedConfig, cache_entries: int) -> discord.Embed:
    embed = discord.Embed(title="Configuracao de Seed", color=discord.Color.dark_grey())
    embed.add_field(name="Seed", value=f"`{config.seed}`", inline=True)
    embed.add_field(name="Edicao", value=config.edition, inline=True)
    embed.add_field(name="Versao", value=config.version, inline=True)
    embed.add_field(name="Cache em memoria", value=f"{cache_entries} entrada(s)", inline=False)
    return embed


class CacheConfirmView(discord.ui.View):
    def __init__(
        self,
        on_confirm: Callable[[discord.Interaction], Awaitable[None]],
        timeout: float = 30.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self._on_confirm = on_confirm

    @discord.ui.button(label="Confirmar limpeza", style=discord.ButtonStyle.danger)
    async def confirm_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        await self._on_confirm(interaction)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        for item in self.children:
            if isinstance(item, discord.ui.Button):
                item.disabled = True
        await interaction.response.edit_message(
            content="Limpeza de cache cancelada.", view=self
        )


def build_pins_embed(pins: list[PinRecord], page: int, per_page: int = 8) -> discord.Embed:
    total_pages = max(1, (len(pins) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    chunk = pins[page * per_page : (page + 1) * per_page]

    embed = discord.Embed(title="Marcadores da Alcateia", color=discord.Color.dark_gold())
    if not chunk:
        embed.description = "Nenhum marcador salvo ainda. Clique em **Criar pin** ou use `/pin_coord`."
    else:
        lines = []
        for p in chunk:
            nota = f" — `{p.note}`" if p.note else ""
            img = " [img]" if p.image_url else ""
            icon = " [icone]" if p.icon_url else ""
            lines.append(f"**{p.name}**: ({p.x}, {p.y}, {p.z}){nota}{icon}{img}")
        embed.description = "\n".join(lines)

    embed.set_footer(text=f"Pagina {page + 1}/{total_pages} | Total: {len(pins)}")
    return embed


class _CreatePinModal(discord.ui.Modal, title="Criar novo pin"):
    nome = discord.ui.TextInput(
        label="Nome do pin",
        placeholder="Ex.: Base Principal",
        max_length=64,
    )
    coords = discord.ui.TextInput(
        label="Coordenadas (x y z)",
        placeholder="Ex.: 120 64 -300",
        max_length=40,
    )
    icone_pin_url = discord.ui.TextInput(
        label="URL do ícone PNG (16x16 ou 32x32)",
        placeholder="https://... (obrigatório para ícone do mapa)",
        max_length=300,
    )
    nota = discord.ui.TextInput(
        label="Descricao (opcional)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=300,
    )
    imagem_url = discord.ui.TextInput(
        label="Link da foto/print (opcional)",
        placeholder="https://... (ou use /pin_coord para anexar)",
        required=False,
        max_length=300,
    )

    def __init__(self, on_create: CreatePinCallback) -> None:
        super().__init__()
        self._on_create = on_create

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords.value.replace(",", " ").split()
            if len(parts) != 3:
                raise ValueError
            x, y, z = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            await interaction.response.send_message(
                "Use coordenadas validas no formato `x y z` (ex.: `120 64 -300`).",
                ephemeral=True,
            )
            return

        icon_url = self.icone_pin_url.value.strip()
        if not icon_url.startswith(("http://", "https://")):
            await interaction.response.send_message(
                "Informe uma URL válida (`http://` ou `https://`) para o ícone PNG do pin.",
                ephemeral=True,
            )
            return

        image_url = self.imagem_url.value.strip()
        if image_url and not image_url.startswith(("http://", "https://")):
            await interaction.response.send_message(
                "O link da imagem deve comecar com `http://` ou `https://`.",
                ephemeral=True,
            )
            return

        await self._on_create(
            interaction,
            self.nome.value.strip(),
            x,
            y,
            z,
            self.nota.value.strip(),
            image_url,
            icon_url,
        )


class _EditPinModal(discord.ui.Modal, title="Editar pin"):
    coords = discord.ui.TextInput(
        label="Coordenadas (x y z)",
        max_length=40,
    )
    icone_pin_url = discord.ui.TextInput(
        label="URL do ícone PNG (16x16 ou 32x32)",
        required=False,
        max_length=300,
    )
    nota = discord.ui.TextInput(
        label="Descricao (opcional)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=300,
    )
    imagem_url = discord.ui.TextInput(
        label="Link da foto/print (opcional)",
        required=False,
        max_length=300,
    )

    def __init__(self, pin: PinRecord, on_edit: EditPinCallback) -> None:
        super().__init__(title=f"Editar: {pin.name[:35]}")
        self._pin = pin
        self._on_edit = on_edit
        self.coords.default = f"{pin.x} {pin.y} {pin.z}"
        self.icone_pin_url.default = pin.icon_url
        self.nota.default = pin.note
        self.imagem_url.default = pin.image_url

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            parts = self.coords.value.replace(",", " ").split()
            if len(parts) != 3:
                raise ValueError
            x, y, z = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            await interaction.response.send_message(
                "Use coordenadas validas no formato `x y z`.",
                ephemeral=True,
            )
            return

        icon_url = self.icone_pin_url.value.strip() or self._pin.icon_url
        if icon_url and not icon_url.startswith(("http://", "https://")):
            await interaction.response.send_message(
                "A URL do ícone deve começar com `http://` ou `https://`.",
                ephemeral=True,
            )
            return

        image_url = self.imagem_url.value.strip()
        if image_url and not image_url.startswith(("http://", "https://")):
            await interaction.response.send_message(
                "O link da imagem deve comecar com `http://` ou `https://`.",
                ephemeral=True,
            )
            return

        await self._on_edit(
            interaction,
            self._pin.name,
            x,
            y,
            z,
            self.nota.value.strip(),
            image_url,
            icon_url,
        )


class _EditPinSelect(discord.ui.Select):
    def __init__(self, pins: list[PinRecord], on_edit: EditPinCallback) -> None:
        options = [
            discord.SelectOption(
                label=p.name[:100],
                description=f"({p.x}, {p.y}, {p.z})",
                value=p.name[:100],
            )
            for p in pins[:25]
        ] or [discord.SelectOption(label="Nenhum pin", value="none")]
        super().__init__(
            placeholder="Selecione um pin seu para editar",
            min_values=1,
            max_values=1,
            options=options,
            disabled=not pins,
            row=1,
        )
        self._pins_by_name = {p.name[:100]: p for p in pins[:25]}
        self._on_edit = on_edit

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.values[0] == "none":
            await interaction.response.send_message(
                "Nao ha pins para editar.", ephemeral=True
            )
            return
        pin = self._pins_by_name.get(self.values[0])
        if pin is None:
            await interaction.response.send_message(
                "Pin nao encontrado.", ephemeral=True
            )
            return
        is_admin = bool(interaction.guild and interaction.permissions.administrator)
        if pin.author_id != interaction.user.id and not is_admin:
            await interaction.response.send_message(
                "Apenas quem criou este pin ou um Administrador pode editá-lo.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_EditPinModal(pin, self._on_edit))

class _EditPinOwnerView(discord.ui.View):
    """Seletor efêmero para editar apenas pins do usuário (ou qualquer pin se for admin)."""

    def __init__(
        self,
        pins: list[PinRecord],
        user_id: int,
        is_admin: bool,
        on_edit: EditPinCallback,
        timeout: float = 90.0,
    ) -> None:
        super().__init__(timeout=timeout)
        allowed = pins if is_admin else [p for p in pins if p.author_id == user_id]
        options = [
            discord.SelectOption(
                label=p.name[:100],
                description=f"({p.x}, {p.y}, {p.z})",
                value=p.name[:100],
            )
            for p in allowed[:25]
        ] or [discord.SelectOption(label="Nenhum pin editável", value="none")]

        self._pins_by_name = {p.name[:100]: p for p in allowed[:25]}
        self._on_edit = on_edit

        select = discord.ui.Select(
            placeholder="Escolha um pin para editar",
            min_values=1,
            max_values=1,
            options=options,
            disabled=not allowed,
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.add_item(select)

    async def _on_select(self, interaction: discord.Interaction) -> None:
        values = interaction.data.get("values", []) if interaction.data else []
        chosen = values[0] if values else "none"
        pin = self._pins_by_name.get(chosen)
        if pin is None:
            await interaction.response.send_message(
                "Você não tem pins editáveis ou o pin não foi encontrado.",
                ephemeral=True,
            )
            return
        is_admin = bool(interaction.guild and interaction.permissions.administrator)
        if pin.author_id != interaction.user.id and not is_admin:
            await interaction.response.send_message(
                "Apenas quem criou este pin ou um Administrador pode editá-lo.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(_EditPinModal(pin, self._on_edit))

class _DeletePinSelect(discord.ui.Select):
    def __init__(self, pins: list[PinRecord], on_delete: DeletePinCallback) -> None:
        options = [
            discord.SelectOption(
                label=p.name[:100],
                description=f"({p.x}, {p.y}, {p.z})",
                value=p.name[:100],
            )
            for p in pins[:25]
        ] or [discord.SelectOption(label="Nenhum pin", value="none")]
        super().__init__(
            placeholder="Selecione um pin para deletar",
            min_values=1,
            max_values=1,
            options=options,
            disabled=not pins,
            row=2,
        )
        self._on_delete = on_delete

    async def callback(self, interaction: discord.Interaction) -> None:
        if self.values[0] == "none":
            await interaction.response.send_message(
                "Nao ha pins para deletar.", ephemeral=True
            )
            return
        await self._on_delete(interaction, self.values[0])


class PinsPaginationView(discord.ui.View):
    def __init__(
        self,
        pins: list[PinRecord],
        *,
        on_create_pin: CreatePinCallback | None = None,
        on_edit_pin: EditPinCallback | None = None,
        on_delete_pin: DeletePinCallback | None = None,
        per_page: int = 8,
        timeout: float = 180.0,
    ) -> None:
        super().__init__(timeout=timeout)
        self.pins = pins
        self.per_page = per_page
        self.page = 0
        self._on_create_pin = on_create_pin
        self._on_edit_pin = on_edit_pin
        self._on_delete_pin = on_delete_pin

        if on_create_pin is None:
            self.remove_item(self.create_button)
        if on_edit_pin is None:
            self.remove_item(self.edit_button)
        if on_delete_pin is not None:
            self.delete_select = _DeletePinSelect(pins, on_delete_pin)
            self.add_item(self.delete_select)

        self._sync()

    def _total_pages(self) -> int:
        return max(1, (len(self.pins) + self.per_page - 1) // self.per_page)

    def _sync(self) -> None:
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self._total_pages() - 1

    @discord.ui.button(label="Anterior", style=discord.ButtonStyle.secondary, row=0)
    async def prev_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.page -= 1
        self._sync()
        await interaction.response.edit_message(
            embed=build_pins_embed(self.pins, self.page, self.per_page), view=self
        )

    @discord.ui.button(label="Proxima", style=discord.ButtonStyle.secondary, row=0)
    async def next_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        self.page += 1
        self._sync()
        await interaction.response.edit_message(
            embed=build_pins_embed(self.pins, self.page, self.per_page), view=self
        )

    @discord.ui.button(label="Criar pin", style=discord.ButtonStyle.success, row=0)
    async def create_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if self._on_create_pin is not None:
            await interaction.response.send_modal(_CreatePinModal(self._on_create_pin))

    @discord.ui.button(label="Editar pin", style=discord.ButtonStyle.primary, row=0)
    async def edit_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        if self._on_edit_pin is None:
            await interaction.response.send_message(
                "Edição indisponível nesta view.", ephemeral=True
            )
            return
        is_admin = bool(interaction.guild and interaction.permissions.administrator)
        view = _EditPinOwnerView(
            self.pins,
            user_id=interaction.user.id,
            is_admin=is_admin,
            on_edit=self._on_edit_pin,
        )
        await interaction.response.send_message(
            "Selecione o pin que você deseja editar:",
            view=view,
            ephemeral=True,
        )