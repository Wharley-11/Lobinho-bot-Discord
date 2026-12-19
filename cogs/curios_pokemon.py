import requests
import asyncio
import deepl
from discord.ext import commands

from core.config import URL_API_POKEMON, DEEPL_API_KEY

client = deepl.DeepLClient(DEEPL_API_KEY)

def _fetch_and_translate(payload: dict[str, str]) -> str:
    response = requests.get(URL_API_POKEMON, timeout=10)
    response.raise_for_status()

    payload = response.json()
    facts = payload.get("data") or []

    if not facts:
        return ""

    fact_en = facts[0].strip()
    translated = client.translate_text(fact_en, target_lang='PT-BR')
    return translated.text

class Pokemon(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.hybrid_command(name="pokemon", aliases=["poke", "curios"], description='"Conte-me uma curiosidade sobre Pokémon!"')
    async def pokemon(self, ctx: commands.Context):
        payload = {'key1': 'value1'}
        try:
            curios_ptbr = await asyncio.to_thread(_fetch_and_translate, payload)
        except Exception as e:
            await ctx.reply(f"Não consegui buscar a curiosidade de Pokémon agora. {e}")
            return

        if not curios_ptbr:
            await ctx.reply("Desculpe, estou com dor de cabeça agora, tente novamente mais tarde.")
            return

        await ctx.reply(f"Você {ctx.author.mention} sabia que: '{curios_ptbr}'."[:2000])

async def setup(bot: commands.Bot):
    await bot.add_cog(Pokemon(bot))