"""aiogram o'rnatilmagan muhitda (sandbox) Telegram qatlamini sinash uchun yengil soxta modullar.
Haqiqiy aiogram bor bo'lsa ishlatilmaydi."""
import sys
import types
from unittest.mock import MagicMock


def _aiohttp_stub():
    try:
        import aiohttp  # noqa: F401
        return
    except ImportError:
        pass

    class _Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    m = types.ModuleType("aiohttp")
    m.ClientSession = lambda *a, **k: _Sess()
    m.ClientTimeout = lambda *a, **k: None
    m.ClientError = type("ClientError", (Exception,), {})
    m.web = types.SimpleNamespace(Request=object, Response=lambda *a, **k: k)
    sys.modules["aiohttp"] = m


def install():
    try:
        import aiogram  # noqa: F401
        return False
    except ImportError:
        pass
    _aiohttp_stub()

    class _Obj:
        def __init__(self, *a, **k):
            self.__dict__.update(k)
            self.args = a

    class _Reg:
        def filter(self, *a, **k):
            pass

        def __call__(self, *a, **k):
            return lambda fn: fn

        outer_middleware = middleware = filter

    class Router:
        def __init__(self, *a, **k):
            self.message = _Reg()
            self.callback_query = _Reg()
            self.my_chat_member = _Reg()
            self.channel_post = _Reg()
            self.chat_member = _Reg()
            self.inline_query = _Reg()

        def include_router(self, *a):
            pass

    class State:
        def __init__(self, *a):
            pass

    class StatesGroup:
        pass

    class Filter:
        pass

    class BadReq(Exception):
        pass

    class Skip(Exception):
        pass

    mods = {}

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        mods[name] = m
        sys.modules[name] = m
        return m

    types_ns = {n: _Obj for n in ("CallbackQuery", "InlineKeyboardMarkup", "InlineKeyboardButton", "KeyboardButton",
                                  "Message", "ReplyKeyboardMarkup", "ReplyKeyboardRemove", "CopyTextButton",
                                  "BufferedInputFile", "InputMediaPhoto", "InputMediaDocument", "BotCommand", "FSInputFile", "User", "Chat",
                                  "BotCommandScopeChat", "BotCommandScopeDefault", "BotCommandScopeAllChatAdministrators", "ChatMemberUpdated", "InlineQuery", "InlineQueryResultArticle", "InlineQueryResultCachedPhoto", "InlineQueryResultCachedVideo",
                                  "InputTextMessageContent", "ReplyKeyboardMarkup", "WebAppInfo", "Update", "LinkPreviewOptions", "MessageEntity")}
    mod("aiogram", BaseMiddleware=object, F=MagicMock(), Router=Router, Bot=_Obj, Dispatcher=_Obj)
    mod("aiogram.types", **types_ns)
    mod("aiogram.filters", StateFilter=lambda *a, **k: None, Filter=Filter, Command=lambda *a, **k: None,
        CommandStart=lambda *a, **k: None, CommandObject=_Obj, ChatMemberUpdatedFilter=lambda *a, **k: None)
    mod("aiogram.exceptions", TelegramBadRequest=BadReq, TelegramForbiddenError=BadReq, TelegramAPIError=BadReq,
        TelegramRetryAfter=BadReq, TelegramNetworkError=BadReq)
    mod("aiogram.fsm"); mod("aiogram.fsm.context", FSMContext=_Obj); mod("aiogram.fsm.state", State=State, StatesGroup=StatesGroup)
    mod("aiogram.fsm.storage"); mod("aiogram.fsm.storage.memory", MemoryStorage=_Obj)
    mod("aiogram.dispatcher"); mod("aiogram.dispatcher.event"); mod("aiogram.dispatcher.event.bases", SkipHandler=Skip)
    mod("aiogram.client"); mod("aiogram.client.session"); mod("aiogram.client.session.middlewares")
    mod("aiogram.client.session.middlewares.base", BaseRequestMiddleware=object)
    mod("aiogram.client.default", DefaultBotProperties=_Obj)
    mod("aiogram.enums", ParseMode=MagicMock(), ChatType=MagicMock(), ChatMemberStatus=MagicMock())
    mod("aiogram.utils"); mod("aiogram.utils.keyboard")
    mod("aiogram.methods", TelegramMethod=_Obj)
    return True
