"""Pure bot logic: command parsing and replies (stdlib only, unit-tested)."""

WELCOME = ("🐸 Ква! Вы подписаны на рассылку новых IT-вакансий.\n\n"
           "Присылаю вакансии на Кипре и удалённые, на которые можно выйти с Кипра. "
           "Рассылка приходит после каждого сканирования, если появилось что-то новое.\n\n"
           "/stop — отписаться")
ALREADY = "Вы уже подписаны. /stop — отписаться."
STOPPED = "Вы отписались от рассылки. /start — подписаться снова."
NOT_SUBSCRIBED = "Вы не подписаны. /start — подписаться."
HELP = ("🐸 Kvak присылает новые IT-вакансии компаний на Кипре: офис на Кипре или удалёнка.\n\n"
        "/start — подписаться\n/stop — отписаться\n/status — статус подписки")


def parse_command(text: str | None, bot_username: str | None) -> str | None:
    """'/start', '/Start@KvakBot payload' -> 'start'. None for plain text or a command addressed to another bot."""
    if not text or not text.startswith("/"):
        return None
    head = text.split(maxsplit=1)[0][1:]
    name, _, target = head.partition("@")
    if target and (not bot_username or target.lower() != bot_username.lower()):
        return None
    return name.lower() or None
