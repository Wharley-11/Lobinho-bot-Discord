# Guia de Referência: `discord.py` 2.x

Documentação prática dos principais recursos, comandos e componentes visuais do `discord.py` 2.x, estruturada para consulta rápida no desenvolvimento do bot.

---

## 1. Estrutura de Comandos

### 1.1 Comandos de Prefixo (`@commands.command`)
```python
from discord.ext import commands

class Geral(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="ping", aliases=["p"])
    async def ping(self, ctx: commands.Context):
        await ctx.reply(f"Pong! `{round(self.bot.latency * 1000)}ms`")
```

### 1.2 Comandos Híbridos (`!` e `/` no mesmo código)
```python
@commands.hybrid_command(name="pokemon", description="Envia uma curiosidade de Pokémon.")
async def pokemon(self, ctx: commands.Context):
    # Essencial para slash commands quando a resposta demora mais de 3s
    await ctx.defer()
    await ctx.reply("Resultado carregado!")
```
* Lembre-se de sincronizar a árvore de comandos com `await bot.tree.sync()`.

### 1.3 Argumentos
| Assinatura | Exemplo no chat | Valor recebido |
| :--- | :--- | :--- |
| `nome: str` | `!oi Lobinho` | `"Lobinho"` |
| `nome: str = "amigo"` | `!oi` | `"amigo"` |
| `*, texto: str` | `!falar bom dia galera` | `"bom dia galera"` |
| `membro: discord.Member` | `!perfil @Usuario` | Objeto `Member` |
| `canal: discord.TextChannel` | `!limpar #geral` | Objeto `TextChannel` |

### 1.4 Restrições (Checks) e Tratamento de Erros
```python
def apenas_canal(channel_id: int):
    async def predicate(ctx: commands.Context) -> bool:
        return ctx.channel.id == channel_id
    return commands.check(predicate)

@commands.hybrid_command(name="ia")
@apenas_canal(123456789012345678)
@commands.cooldown(1, 5.0, commands.BucketType.user)
async def ia_cmd(self, ctx: commands.Context, *, pergunta: str):
    await ctx.reply(f"Pergunta recebida: {pergunta}")
```
* **Erros por Cog:** implemente `async def cog_command_error(self, ctx, error)` dentro da classe do Cog para capturar `commands.CheckFailure`, `commands.CommandOnCooldown`, `commands.MissingRequiredArgument`, etc.
* **Permissões prontas:** `@commands.has_permissions(manage_messages=True)`, `@commands.is_owner()`, `@commands.guild_only()`.

---

## 2. Envio de Mensagens e Variações

### 2.1 Métodos básicos
```python
# Envia no canal atual
msg = await ctx.send("Olá!")

# Responde marcando a mensagem original (sem pingar o autor)
await ctx.reply("Resposta direta!", mention_author=False)

# Envia em outro canal específico
canal = bot.get_channel(CANAL_ID)
if canal:
    await canal.send("Aviso em outro canal.")

# Envia mensagem privada (DM)
await ctx.author.send("Oi! Isso chegou na sua DM.")

# Resposta efêmera (visível apenas para quem usou o comando /)
await ctx.send("Só você vê isso.", ephemeral=True)
```

### 2.2 Editar, Apagar, Reagir e Fixar
```python
msg = await ctx.send("Carregando...")
await msg.edit(content="Pronto!")
await msg.add_reaction("👍")
await msg.pin()
await msg.unpin()

# Apaga a mensagem após 10 segundos
await ctx.send("Mensagem temporária.", delete_after=10)

# Apaga imediatamente
await msg.delete()
```

### 2.3 Arquivos, Menções e Formatação
```python
# Envio de arquivo local
await ctx.send("Segue o áudio:", file=discord.File("saida.wav"))

# Bloquear pings acidentais (@everyone, @here, cargos)
await ctx.send(
    "Texto vindo de usuário ou IA",
    allowed_mentions=discord.AllowedMentions.none(),
)

# Indicador de "digitando..."
async with ctx.typing():
    # processamento demorado aqui
    await ctx.send("Terminei!")
```

---

## 3. Manipulação de Canais de Texto e Threads

### 3.1 Criar, Editar e Apagar Canais
```python
guild = ctx.guild

# Criar canal de texto
novo_canal = await guild.create_text_channel("lobinho-logs", reason="Logs do bot")

# Criar categoria e canal dentro dela
categoria = await guild.create_category("Jogos")
canal_jogo = await guild.create_text_channel("baralho", category=categoria)

# Editar nome, tópico e slowmode
await novo_canal.edit(
    name="logs-ia",
    topic="Canal de registros do Lobinho",
    slowmode_delay=5,
)

# Apagar canal
await novo_canal.delete(reason="Limpeza")
```

### 3.2 Permissões de Canal
```python
# Bloqueia envio de mensagens para @everyone
await ctx.channel.set_permissions(
    guild.default_role,
    send_messages=False,
)

# Libera envio para o bot ou um cargo específico
await ctx.channel.set_permissions(
    guild.me,
    send_messages=True,
    read_messages=True,
)
```

### 3.3 Limpeza de Mensagens (Purge) e Threads
```python
# Apaga as últimas 10 mensagens do canal
await ctx.channel.purge(limit=10)

# Criar uma thread a partir de uma mensagem
msg = await ctx.send("Discussão aberta:")
thread = await msg.create_thread(name="Detalhes da partida", auto_archive_duration=60)
await thread.send("Mandem as ideias aqui!")
```

---

## 4. Manipulação de Calls (Canais de Voz)

### 4.1 Conectar, Mover e Desconectar
```python
# Conectar ao canal de voz do autor
if ctx.author.voice and ctx.author.voice.channel:
    canal_voz = ctx.author.voice.channel
    vc = await canal_voz.connect()

# Mover o bot para outro canal
await vc.move_to(outro_canal_voz)

# Desconectar
await vc.disconnect()
```
*(No Lobinho com `discord-ext-voice-recv`, use `await canal_voz.connect(cls=voice_recv.VoiceRecvClient)`.)*

### 4.2 Reprodução de Áudio (FFmpeg)
```python
source = discord.FFmpegPCMAudio("audio.wav")
vc.play(source, after=lambda err: print(f"Erro no áudio: {err}") if err else None)

# Controle de reprodução
vc.pause()
vc.resume()
vc.stop()
vc.is_playing()
```

### 4.3 Gerenciar Membros e Canais de Voz
```python
# Mover um membro para outro canal de voz
await membro.move_to(outro_canal_voz)

# Desconectar um membro da call
await membro.move_to(None)

# Mutar / ensurdecer no servidor
await membro.edit(mute=True, deafen=False)

# Criar canal de voz com limite de usuários
await guild.create_voice_channel("Call da Atlética", user_limit=10)
```

---

## 5. Visuais Estilizados e Menus Interativos

### 5.1 Embeds (Cartões Estilizados)
```python
embed = discord.Embed(
    title="Lobinho — Status",
    description="Resumo do bot na call e nos canais de texto.",
    color=discord.Color.from_rgb(88, 101, 242),
)
embed.set_author(name="Atlética de Química")
embed.add_field(name="Voz", value="Conectado", inline=True)
embed.add_field(name="Latência", value=f"{round(self.bot.latency * 1000)}ms", inline=True)
embed.add_field(name="Comandos", value="`!ia`, `!pokemon`, `!invite_ia`", inline=False)
embed.set_thumbnail(url="https://exemplo.com/avatar.png")
embed.set_image(url="https://exemplo.com/banner.png")
embed.set_footer(text="Use /pokemon para curiosidades!")

await ctx.send(embed=embed)
```

### 5.2 Botões (`discord.ui.View` e `@discord.ui.button`)
```python
class MenuConfirmacao(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)  # tempo em segundos

    @discord.ui.button(label="Confirmar", style=discord.ButtonStyle.green, emoji="✅")
    async def confirmar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Confirmado!", ephemeral=True)
        self.stop()

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.red, emoji="❌")
    async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Cancelado.", ephemeral=True)
        self.stop()

# Para enviar:
await ctx.send("Deseja continuar?", view=MenuConfirmacao())
```
* Estilos disponíveis: `primary` (azul), `secondary` (cinza), `success` / `green` (verde), `danger` / `red` (vermelho), `link` (exige `url=...`).

### 5.3 Menu Suspenso (`Select Menu`)
```python
class MenuOpcoes(discord.ui.View):
    @discord.ui.select(
        placeholder="Escolha uma função do Lobinho...",
        min_values=1,
        max_values=1,
        options=[
            discord.SelectOption(label="Voz (IA)", value="voz", description="Ativa o assistente na call", emoji="🎙️"),
            discord.SelectOption(label="Curiosidade Pokémon", value="poke", description="Busca fato em PT-BR", emoji="⚡"),
            discord.SelectOption(label="Baralho", value="deck", description="Compra uma carta aleatória", emoji="🃏"),
        ],
    )
    async def select_callback(self, interaction: discord.Interaction, select: discord.ui.Select):
        escolha = select.values[0]
        await interaction.response.send_message(f"Você escolheu: **{escolha}**", ephemeral=True)

# Para enviar:
await ctx.send("Selecione uma opção:", view=MenuOpcoes())
```

### 5.4 Modal (Formulário Pop-up)
```python
class SugestaoModal(discord.ui.Modal, title="Enviar Sugestão"):
    titulo = discord.ui.TextInput(
        label="Assunto",
        placeholder="Ex.: Novo comando de música",
        max_length=80,
    )
    descricao = discord.ui.TextInput(
        label="Detalhes",
        style=discord.TextStyle.paragraph,
        placeholder="Explique sua ideia...",
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            f"Sugestão enviada: **{self.titulo.value}**",
            ephemeral=True,
        )

# Modals são abertos a partir de uma Interaction (ex.: botão ou slash command):
@app_commands.command(name="sugerir", description="Abre o formulário de sugestão.")
async def sugerir(interaction: discord.Interaction):
    await interaction.response.send_modal(SugestaoModal())
```

### 5.5 Dica para Botões e Menus Não Expirarem ou Travarem
* Sempre responda uma `discord.Interaction` com `interaction.response.send_message(...)`, `interaction.response.edit_message(...)` ou `interaction.response.defer()`.
* Para evitar que outras pessoas cliquem no menu de um usuário específico, sobrescreva `async def interaction_check(self, interaction: discord.Interaction) -> bool:` dentro da classe `View` e compare `interaction.user.id == self.autor_id`.