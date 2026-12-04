"""Pure routing decisions for Discord messages."""

from dataclasses import dataclass
from enum import Enum

from .url_validation import identify_service, parse_short_link


class MessageAction(Enum):
    IGNORE = "ignore"
    COMMAND = "command"
    YOUTUBE_DOWNLOAD = "youtube download"
    TWITCH_DOWNLOAD = "twitch download"
    SHORT_LINK = "short link"


@dataclass(frozen=True)
class MessageRoute:
    action: MessageAction
    url: str | None = None


@dataclass(frozen=True)
class MessageRouter:
    command_prefix: str | tuple[str, ...]
    download_channel: int
    short_link_hosts: tuple[str, ...] = ()

    def route(
        self,
        *,
        author_is_bot: bool,
        content: object,
        channel_id: int,
    ) -> MessageRoute:
        if author_is_bot or not isinstance(content, str):
            return MessageRoute(MessageAction.IGNORE)

        prefixes = (
            (self.command_prefix,)
            if isinstance(self.command_prefix, str)
            else tuple(self.command_prefix)
        )
        if any(prefix and content.startswith(prefix) for prefix in prefixes):
            return MessageRoute(MessageAction.COMMAND)

        if channel_id != self.download_channel:
            return MessageRoute(MessageAction.IGNORE)

        url = content.strip()
        service = identify_service(url)
        if service == "youtube":
            return MessageRoute(MessageAction.YOUTUBE_DOWNLOAD, url)
        if service == "twitch":
            return MessageRoute(MessageAction.TWITCH_DOWNLOAD, url)
        if parse_short_link(url, self.short_link_hosts) is not None:
            return MessageRoute(MessageAction.SHORT_LINK, url)
        return MessageRoute(MessageAction.IGNORE)
