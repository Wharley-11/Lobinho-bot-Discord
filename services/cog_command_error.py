from discord.ext import commands


async def cog_command_error(
    ctx: commands.Context,
    error: commands.CommandError,
    channel_id: int,
) -> bool:
    """Responde a falhas de comandos restritos a um canal."""
    if not isinstance(error, commands.CheckFailure):
        return False

    await ctx.reply(
        f"Ops, este comando só pode ser usado no canal <#{channel_id}>."
    )
    return True