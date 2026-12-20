from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from core.config import (
    MC_DEFAULT_EDITION,
    MC_DEFAULT_SEED,
    MC_DEFAULT_VERSION,
    PINS_CHANNEL_ID,
    SEED_FINDER_API_URL,
)
from services.seed_finder import (
    PinRecord,
    SeedConfig,
    SeedFinderService,
    StructureHit,
    convert_dimension,
)
from views.seed_gui import (
    CacheConfirmView,
    HitsPaginationView,
    NetherLinkView,
    PinsPaginationView,
    build_hits_embed,
    build_pins_embed,
    build_seed_info_embed,
)

COMMON_STRUCTURES = [
    "village",
    "pillager_outpost",
    "ruined_portal",
    "ancient_city",
    "trial_chambers",
    "stronghold",
    "monument",
    "mansion",
    "desert_pyramid",
    "jungle_pyramid",
    "shipwreck",
    "bastion_remnant",
    "fortress",
    "end_city",
]


class SeedFinderCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        config = SeedConfig(
            seed=str(MC_DEFAULT_SEED),
            edition=str(MC_DEFAULT_EDITION),
            version=str(MC_DEFAULT_VERSION),
            api_url=str(SEED_FINDER_API_URL),
        )
        self.service = SeedFinderService(config=config)

    async def cog_unload(self) -> None:
        await self.service.close()

    async def _structure_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        q = current.strip().lower()
        matches = [s for s in COMMON_STRUCTURES if q in s][:25]
        return [app_commands.Choice(name=s, value=s) for s in matches]

    @commands.hybrid_command(
        name="find_structures",
        description="Busca a estrutura mais proxima com base na seed padrao.",
    )
    @app_commands.autocomplete(estrutura=_structure_autocomplete)
    async def find_structures(
        self,
        ctx: commands.Context,
        estrutura: str,
        x: int,
        y: int,
        z: int,
        raio: int | None = None,
    ) -> None:
        await ctx.defer()
        try:
            hits = await self.service.find_structures(estrutura, x, y, z, raio)
        except Exception as exc:
            await ctx.reply(f"Falha ao consultar estrutura: {exc}", mention_author=False)
            return

        view = HitsPaginationView(
            title=f"Estrutura: {estrutura}",
            hits=hits,
            footer=f"Origem ({x}, {y}, {z})",
        )
        await ctx.reply(
            embed=build_hits_embed(
                view.title, hits, 0, view.per_page, footer=view.footer
            ),
            view=view,
            mention_author=False,
        )

    @commands.hybrid_command(
        name="scan_area",
        description="Escaneia estruturas ao redor de uma coordenada e permite abrir expedicao.",
    )
    async def scan_area(
        self,
        ctx: commands.Context,
        x: int,
        z: int,
        raio: int = 1024,
        tipos: str | None = None,
    ) -> None:
        await ctx.defer()
        try:
            hits = await self.service.scan_area(x, z, radius=raio, types=tipos)
        except Exception as exc:
            await ctx.reply(f"Falha ao escanear area: {exc}", mention_author=False)
            return

        async def _open_expedition(interaction: discord.Interaction) -> None:
            if not isinstance(interaction.channel, discord.TextChannel):
                await interaction.response.send_message(
                    "Expedicoes em thread exigem um canal de texto.",
                    ephemeral=True,
                )
                return

            thread = await interaction.channel.create_thread(
                name=f"expedicao-{x}-{z}"[:95],
                type=discord.ChannelType.public_thread,
                auto_archive_duration=1440,
            )
            checklist = "\n".join(
                f"- [ ] {h.name} ({h.x}, {h.y}, {h.z}) — {h.distance:.0f}m {h.direction}"
                for h in hits[:15]
            ) or "Nenhuma estrutura listada."
            await thread.send(
                f"Expedicao iniciada por {interaction.user.mention} em ({x}, {z}), "
                f"raio {raio}m.\n{checklist}"
            )
            await interaction.response.send_message(
                f"Thread criada: {thread.mention}", ephemeral=True
            )

        view = HitsPaginationView(
            title=f"Scan ({x}, {z}) - Raio {raio}m",
            hits=hits,
            footer=f"Seed {self.service.config.seed}",
            on_expedition=_open_expedition,
        )
        await ctx.reply(
            embed=build_hits_embed(
                view.title, hits, 0, view.per_page, footer=view.footer
            ),
            view=view,
            mention_author=False,
        )

    @commands.hybrid_command(
        name="route_structures",
        description="Ordena uma lista de estruturas por menor deslocamento acumulado.",
    )
    async def route_structures(
        self,
        ctx: commands.Context,
        x: int,
        z: int,
        estruturas: str,
    ) -> None:
        targets = [part.strip() for part in estruturas.split(",") if part.strip()]
        if not targets:
            await ctx.reply(
                "Informe ao menos uma estrutura separada por virgula.",
                mention_author=False,
            )
            return

        await ctx.defer()
        try:
            hits: list[StructureHit] = await self.service.route_structures(
                x, z, targets
            )
        except Exception as exc:
            await ctx.reply(f"Falha ao calcular rota: {exc}", mention_author=False)
            return

        view = HitsPaginationView(
            title="Rota de Estruturas",
            hits=hits,
            footer=f"Inicio ({x}, {z})",
        )
        await ctx.reply(
            embed=build_hits_embed(
                view.title, hits, 0, view.per_page, footer=view.footer
            ),
            view=view,
            mention_author=False,
        )

    @commands.hybrid_command(
        name="nether_link",
        description="Converte coordenadas entre Overworld e Nether.",
    )
    @app_commands.choices(
        dimensao=[
            app_commands.Choice(name="overworld", value="overworld"),
            app_commands.Choice(name="nether", value="nether"),
        ]
    )
    async def nether_link(
        self,
        ctx: commands.Context,
        x: int,
        y: int,
        z: int,
        dimensao: str,
    ) -> None:
        try:
            dest_dim, dx, dy, dz = convert_dimension(x, y, z, dimensao)
        except ValueError as exc:
            await ctx.reply(str(exc), mention_author=False)
            return

        view = NetherLinkView(dimensao, x, y, z, dest_dim, dx, dy, dz)
        await ctx.reply(embed=view.build_embed(), view=view, mention_author=False)

    @commands.hybrid_command(
        name="seed_info",
        description="Mostra a seed padrao ativa e o estado do cache.",
    )
    async def seed_info(self, ctx: commands.Context) -> None:
        embed = build_seed_info_embed(
            self.service.config, self.service.cache_entries
        )
        await ctx.reply(embed=embed, mention_author=False)

    @commands.hybrid_command(
        name="cache_clean",
        description="Limpa o cache em memoria das consultas recentes (requer confirmacao).",
    )
    @commands.has_permissions(manage_guild=True)
    async def cache_clean(self, ctx: commands.Context) -> None:
        total = self.service.cache_entries

        async def _confirm(interaction: discord.Interaction) -> None:
            removed = self.service.clear_cache()
            await interaction.response.edit_message(
                content=(
                    f"Aviso: {removed} entrada(s) de cache em memoria foram removidas. "
                    "As proximas consultas voltarao a bater na API."
                ),
                view=None,
            )

        view = CacheConfirmView(on_confirm=_confirm)
        await ctx.reply(
            f"Aviso: isso apagará {total} consulta(s) em cache na memoria. Confirma?",
            view=view,
            mention_author=False,
        )

    async def _publish_pin_message(
        self,
        guild: discord.Guild,
        author: discord.abc.User,
        name: str,
        x: int,
        y: int,
        z: int,
        note: str,
        image_url: str
    ) -> tuple[int | None, int | None]:
        channel = guild.get_channel(PINS_CHANNEL_ID)
        if not isinstance(channel, discord.TextChannel):
            return None, None

        lines = [f"## AaAuuUu! Uma nova waypoint, {author.mention} criou **{name}**! @everyone"]
        if image_url:
            lines.append(f"Coordenadas: [{x}, {y}, {z}]({image_url})")
        if note:
            lines.append(f"`{note}`")

        msg = await channel.send("\n".join(lines))
        return channel.id, msg.id

    async def _remove_pin_message(
        self, guild: discord.Guild, channel_id: int | None, message_id: int | None
    ) -> None:
        if channel_id is None or message_id is None:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        try:
            msg = await channel.fetch_message(message_id)
            await msg.delete()
        except discord.HTTPException:
            pass

    def build_pins_view(self, guild_id: int) -> tuple[list[PinRecord], PinsPaginationView]:
        records = self.service.pins.list_pins(guild_id)

        async def _on_create(
            interaction: discord.Interaction,
            nome: str,
            x: int,
            y: int,
            z: int,
            nota: str,
            imagem_url: str,
        ) -> None:
            if interaction.guild is None:
                return

            old = self.service.pins.get_pin(interaction.guild.id, nome)
            if old is not None:
                await self._remove_pin_message(
                    interaction.guild, old.channel_id, old.message_id
                )

            channel_id, message_id = await self._publish_pin_message(
                interaction.guild, interaction.user, nome, x, y, z, nota, imagem_url
            )
            self.service.pins.upsert_pin(
                guild_id=interaction.guild.id,
                name=nome,
                x=x,
                y=y,
                z=z,
                note=nota,
                image_url=imagem_url,
                channel_id=channel_id,
                message_id=message_id,
                author_id=interaction.user.id,
            )

            updated_records, updated_view = self.build_pins_view(interaction.guild.id)
            await interaction.response.edit_message(
                embed=build_pins_embed(updated_records, 0, updated_view.per_page),
                view=updated_view,
            )

        async def _on_delete(interaction: discord.Interaction, nome: str) -> None:
            if interaction.guild is None:
                return

            pin = self.service.pins.get_pin(interaction.guild.id, nome)
            if pin is None:
                await interaction.response.send_message(
                    "Pin não encontrado.", ephemeral=True
                )
                return

            is_admin = interaction.permissions.administrator
            if pin.author_id != interaction.user.id and not is_admin:
                await interaction.response.send_message(
                    "Apenas quem criou este pin ou um Administrador pode deletá-lo.",
                    ephemeral=True,
                )
                return

            deleted = self.service.pins.delete_pin(interaction.guild.id, nome)
            if deleted is not None:
                await self._remove_pin_message(
                    interaction.guild, deleted.channel_id, deleted.message_id
                )

            updated_records, updated_view = self.build_pins_view(interaction.guild.id)
            await interaction.response.edit_message(
                embed=build_pins_embed(updated_records, 0, updated_view.per_page),
                view=updated_view,
            )

        view = PinsPaginationView(
            records,
            on_create_pin=_on_create,
            on_delete_pin=_on_delete,
        )
        return records, view

    @commands.hybrid_command(
        name="pin_coord",
        description="Salva um marcador de coordenada compartilhado no servidor.",
    )
    @commands.guild_only()
    async def pin_coord(
        self,
        ctx: commands.Context,
        nome: str,
        x: int,
        y: int,
        z: int,
        nota: str = "",
        imagem: discord.Attachment | None = None,
        imagem_url: str = "",
    ) -> None:
        assert ctx.guild is not None
        final_image_url = imagem.url if imagem is not None else imagem_url.strip()

        old = self.service.pins.get_pin(ctx.guild.id, nome)
        if old is not None:
            await self._remove_pin_message(ctx.guild, old.channel_id, old.message_id)

        channel_id, message_id = await self._publish_pin_message(
            ctx.guild, ctx.author, nome, x, y, z, nota, final_image_url
        )
        self.service.pins.upsert_pin(
            guild_id=ctx.guild.id,
            name=nome,
            x=x,
            y=y,
            z=z,
            note=nota,
            image_url=final_image_url,
            channel_id=channel_id,
            message_id=message_id,
            author_id=ctx.author.id,
        )
        await ctx.reply(
            f"Marcador **{nome}** salvo em ({x}, {y}, {z}).",
            mention_author=False,
        )

    @commands.hybrid_command(
        name="pins",
        description="Abre a GUI de marcadores salvos do servidor.",
    )
    @commands.guild_only()
    async def pins(self, ctx: commands.Context) -> None:
        assert ctx.guild is not None
        records, view = self.build_pins_view(ctx.guild.id)
        await ctx.reply(
            embed=build_pins_embed(records, 0, view.per_page),
            view=view,
            mention_author=False,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SeedFinderCog(bot))
