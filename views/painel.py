"""Painel interativo do servidor: embed, botões e janelas de texto."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Awaitable, Callable, Optional

import discord

if TYPE_CHECKING:
    from cogs.servidor import Servidor

COR_PAINEL = discord.Color.from_rgb(48, 7, 105)
MSG_SEM_PERMISSAO = "Você não tem permissão para usar este botão."
MSG_FILA_PAINEL = (
    "Outra pessoa já acionou o server, aguarde um pouquinho. "
    "Que tal ruivar enquanto esperamos? AaAuuUu! ({posicao}/{total})"
)


def criar_embed_painel() -> discord.Embed:
    embed = discord.Embed(
        title="Painel do Servidor",
        description="Use os botões abaixo para controlar o servidor.",
        color=COR_PAINEL,
    )
    embed.add_field(name="Iniciar", value="Abre o servidor e convida um jogador.", inline=False)
    embed.add_field(name="Convidar", value="Envia um convite com o servidor já aberto.", inline=False)
    embed.add_field(name="Status", value="Mostra se o servidor está ativo.", inline=False)
    embed.add_field(name="Desligar", value="Fecha o servidor, com confirmação.", inline=False)
    embed.set_footer(text="Desligar exige permissão de administrador.")
    return embed


class NomeModal(discord.ui.Modal):
    """Janela que pede o nome de usuário e chama a ação com ele."""

    nome = discord.ui.TextInput(
        label="Nome de usuário",
        placeholder="Exemplo: TaubeG",
        min_length=1,
        max_length=32,
    )

    def __init__(
        self,
        titulo: str,
        acao: Callable[[str, discord.Interaction], Awaitable[Optional[str]]],
    ) -> None:
        super().__init__(title=titulo)
        self._acao = acao

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Responde logo para não estourar o limite de 3 segundos do Discord
        await interaction.response.defer(thinking=True, ephemeral=True)
        resultado = await self._acao(self.nome.value.strip(), interaction)
        if resultado is not None:
            await interaction.followup.send(resultado, ephemeral=True)


class ConfirmarDesligar(discord.ui.View):
    """Confirmação exibida só para quem clicou em Desligar."""

    def __init__(self, servidor: Servidor, autor_id: int) -> None:
        super().__init__(timeout=30)
        self.servidor = servidor
        self.autor_id = autor_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.autor_id:
            await interaction.response.send_message(
                "Apenas quem abriu esta confirmação pode usá-la.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.danger)
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Desligando o servidor...", view=None)
        resultado = await self.servidor.desligar()
        await interaction.edit_original_response(content=resultado)

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Operação cancelada.", view=None)


class PainelView(discord.ui.View):
    """Botões do painel. timeout=None + custom_id mantém o painel ativo após reiniciar."""

    def __init__(self, servidor: Servidor) -> None:
        super().__init__(timeout=None)
        self.servidor = servidor

    async def _exigir_admin(self, interaction: discord.Interaction) -> bool:
        if interaction.permissions.administrator:
            return True
        await interaction.response.send_message(MSG_SEM_PERMISSAO, ephemeral=True)
        return False

    @discord.ui.button(label="Iniciar", style=discord.ButtonStyle.success, custom_id="painel:iniciar")
    async def iniciar(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async def _acao_iniciar(nome: str, inter: discord.Interaction) -> Optional[str]:
            progress_msg: Optional[discord.Message] = None
            lock = asyncio.Lock()

            async def on_progress(msg: str) -> None:
                nonlocal progress_msg
                async with lock:
                    if progress_msg is None:
                        progress_msg = await inter.followup.send(msg, ephemeral=True)
                    else:
                        await progress_msg.edit(content=msg)

            async def on_queued(posicao: int, total: int) -> None:
                await on_progress(MSG_FILA_PAINEL.format(posicao=posicao, total=total))

            return await self.servidor.iniciar(
                nome,
                on_progress=on_progress,
                on_queued=on_queued,
            )

        await interaction.response.send_modal(NomeModal("Iniciar servidor", _acao_iniciar))

    @discord.ui.button(label="Convidar", style=discord.ButtonStyle.primary, custom_id="painel:convidar")
    async def convidar(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            NomeModal("Convidar jogador", self.servidor.convidar)
        )

    @discord.ui.button(label="Status", style=discord.ButtonStyle.secondary, custom_id="painel:status")
    async def status(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer(thinking=True, ephemeral=True)
        resultado = await self.servidor.status()
        await interaction.followup.send(resultado, ephemeral=True)

    @discord.ui.button(label="Desligar", style=discord.ButtonStyle.danger, custom_id="painel:desligar")
    async def desligar(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if await self._exigir_admin(interaction):
            await interaction.response.send_message(
                "Tem certeza que deseja desligar o servidor?",
                view=ConfirmarDesligar(self.servidor, interaction.user.id),
                ephemeral=True,
            )


class PainelHubView(PainelView):
    """Extensão do painel para navegação a partir do hub /minecraft."""

    def __init__(
        self,
        servidor: Servidor,
        on_voltar_hub: Callable[[discord.Interaction], Awaitable[None]],
    ) -> None:
        super().__init__(servidor)
        self._on_voltar_hub = on_voltar_hub

    @discord.ui.button(
        label="Voltar ao Hub",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def voltar_hub(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await self._on_voltar_hub(interaction)