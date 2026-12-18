import discord
from discord.ext import commands
from core.config import WELCOME_CHANNEL_ID, REACT_EMOJIS_WELCOME

class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        @commands.Cog.listener()
        async def on_member_join(self, member: discord.Member):
            canal = member.guild.get_channel(WELCOME_CHANNEL_ID)
            if not isinstance(canal, discord.TextChannel):
                return

            msg = await canal.send(f"AaAuuU! A alcateia cresceu, **{member.guild.name}** {member.mention}!")

            emoji_for_name = {emoji.name: emoji for emoji in member.guild.emojis}

            for react in REACT_EMOJIS_WELCOME:
                alvo = emoji_for_name.get(react, react) 
                try:
                    await msg.add_reaction(alvo)
                except discord.HTTPException:
                    break

async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))