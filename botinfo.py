"""Bot username'i (referal va giveaway havolalari uchun). bot.main() ishga tushganda to'ldiriladi."""
username = ""


async def load(bot) -> str:
    global username
    me = await bot.get_me()
    username = me.username or ""
    return username
