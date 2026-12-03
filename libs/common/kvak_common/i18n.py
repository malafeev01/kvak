"""Bot and digest language (stdlib only): Russian for a Telegram app language starting with "ru", English otherwise."""
from typing import Optional

LANGUAGES = ("ru", "en")


def lang_of(language_code: Optional[str]) -> str:
    """Telegram's `from.language_code` (an IETF tag such as "ru", "en-GB", "uk"; may be missing) -> "ru" | "en"."""
    return "ru" if (language_code or "").lower().startswith("ru") else "en"


def digest_header(lang: str, count: int, failed: int = 0, total: int = 0) -> str:
    if lang == "ru":
        header = f"Новые вакансии: {count}"
        if failed:
            header += f" (не удалось просканировать компаний: {failed} из {total})"
    else:
        header = f"New jobs: {count}"
        if failed:
            header += f" (could not scan {failed} of {total} companies)"
    return header
