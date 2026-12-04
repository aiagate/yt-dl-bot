"""Shared yt-dlp download engine with explicit site policies."""

import datetime
import logging
import math
import shutil
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yt_dlp

from .artifact_discovery import DownloadedArtifacts, discover_download_artifacts
from .artifact_store import ArtifactStore
from .download_primitives import (
    DownloadDependencies,
    DownloadRetryLimitExceeded,
    PermanentDownloadError,
    RetryPolicy,
    RetryStatus,
    ScheduledVideoPending,
    YouTubeDL,
)
from .external_error_adapter import youtube_scheduled_notice

DownloadInfo = dict[str, object]
InfoLoader = Callable[[str], DownloadInfo]
SCHEDULED_POLL_SECONDS = 15


class Cancellation(Protocol):
    def raise_if_cancelled(self) -> None: ...

    def wait(self, timeout: float) -> None: ...


class DownloadSettings(Protocol):
    TMP_PATH: Path
    SAVE_PATH: Path


def _make_directory(
    path: Path,
    *,
    parents: bool = False,
    exist_ok: bool = False,
) -> None:
    path.mkdir(parents=parents, exist_ok=exist_ok)


@dataclass(frozen=True)
class DownloadPolicy:
    retry_policy: RetryPolicy | None
    scheduled_notice: bool
    require_metadata: bool
    require_thumbnail: bool
    live_from_start: bool
    use_cookie_file: bool
    cookie_path: Path = Path("cookie/cookies.txt")


@dataclass(frozen=True)
class DownloadOutcome:
    """Stable adapter output that does not expose yt-dlp metadata."""

    video_id: str
    title: str
    source_url: str
    artifacts: DownloadedArtifacts


def youtube_download_policy(retry_policy: RetryPolicy | None = None) -> DownloadPolicy:
    return DownloadPolicy(
        retry_policy=retry_policy or RetryPolicy(),
        scheduled_notice=True,
        require_metadata=False,
        require_thumbnail=False,
        live_from_start=True,
        use_cookie_file=False,
    )


def generic_download_policy() -> DownloadPolicy:
    return DownloadPolicy(
        retry_policy=None,
        scheduled_notice=False,
        require_metadata=False,
        require_thumbnail=False,
        live_from_start=False,
        use_cookie_file=True,
    )


def default_download_dependencies(settings: DownloadSettings) -> DownloadDependencies:
    return DownloadDependencies(
        ydl_factory=yt_dlp.YoutubeDL,
        now=datetime.datetime.now,
        sleep=time.sleep,
        path_exists=Path.exists,
        make_directory=_make_directory,
        move=shutil.move,
        tmp_path=Path(settings.TMP_PATH),
        save_path=Path(settings.SAVE_PATH),
    )


def build_output_name(info: Mapping[str, object], now: datetime.datetime) -> str:
    replacements: dict[str, str | int | None] = {
        "\\": "＼",
        "/": "／",
        '"': "”",
        "'": "’",
        ":": "：",
        "<": "＜",
        ">": "＞",
        "|": "｜",
        "?": "？",
    }
    return f"{now.strftime('%Y-%m-%d-%H%M')}_{info['id']}".translate(str.maketrans(replacements))


class DownloadEngine:
    def __init__(
        self,
        dependencies: DownloadDependencies,
        policy: DownloadPolicy,
        artifact_store: ArtifactStore | None = None,
    ) -> None:
        self.dependencies = dependencies
        self.policy = policy
        self.artifact_store = artifact_store or ArtifactStore.from_dependencies(dependencies)

    def get_info(self, url: str) -> DownloadInfo:
        try:
            with self._open_ydl(self._cookie_options() or None) as ydl:
                info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError:
            if self.policy.scheduled_notice:
                schedule_info = self._probe_youtube_schedule(url)
                if schedule_info is not None:
                    self._raise_if_upcoming(schedule_info, url)
            raise

        if self.policy.scheduled_notice:
            self._raise_if_upcoming(info, url)
        return info

    def _cookie_options(self) -> dict[str, object]:
        if self.policy.use_cookie_file and self.dependencies.path_exists(self.policy.cookie_path):
            return {"cookiefile": str(self.policy.cookie_path)}
        return {}

    @contextmanager
    def _open_ydl(self, options: dict[str, object] | None) -> Iterator[YouTubeDL]:
        with ExitStack() as stack:
            cookie_file = options.get("cookiefile") if options is not None else None
            if options is not None and isinstance(cookie_file, str):
                # yt-dlp writes cookies back to its cookie file on close.
                cookie_dir = stack.enter_context(tempfile.TemporaryDirectory())
                cookie_copy = Path(cookie_dir) / "cookies.txt"
                shutil.copyfile(cookie_file, cookie_copy)
                options = {**options, "cookiefile": str(cookie_copy)}
            ydl = stack.enter_context(self.dependencies.ydl_factory(options))
            yield ydl

    def _probe_youtube_schedule(self, url: str) -> DownloadInfo | None:
        # A future video can expose its schedule before there are any formats.
        # Keep the original extraction error if this metadata-only probe fails.
        try:
            with self.dependencies.ydl_factory({"ignore_no_formats_error": True}) as ydl:
                return ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError:
            return None

    def _raise_if_upcoming(self, info: DownloadInfo, url: str) -> None:
        if info.get("live_status") != "is_upcoming":
            return
        wait_seconds = float(SCHEDULED_POLL_SECONDS)
        release_timestamp = info.get("release_timestamp")
        if isinstance(release_timestamp, (int, float)) and math.isfinite(release_timestamp):
            wait_seconds = max(
                wait_seconds, release_timestamp - self.dependencies.now().timestamp()
            )
        raise ScheduledVideoPending(info.get("title") or url, wait_seconds)

    def check_availability(self, url: str, info_loader: InfoLoader | None = None) -> str:
        info_loader = info_loader or self.get_info
        try:
            info = info_loader(url)
        except ScheduledVideoPending as pending:
            return str(pending)
        except yt_dlp.utils.DownloadError as error:
            if self.policy.scheduled_notice:
                notice = youtube_scheduled_notice(error)
                if notice is not None:
                    return notice
            raise
        return f"Video title : {info['title']}\nDownload start..."

    def download_video(
        self,
        url: str,
        info_loader: InfoLoader | None = None,
        cancellation_token: Cancellation | None = None,
    ) -> DownloadOutcome:
        self._raise_if_cancelled(cancellation_token)
        info_loader = info_loader or self.get_info
        info = self._load_download_info(
            url,
            info_loader,
            cancellation_token,
        )
        self._raise_if_cancelled(cancellation_token)
        title = build_output_name(info, self.dependencies.now())
        tmp_path = self.dependencies.tmp_path / uuid.uuid4().hex
        self.dependencies.make_directory(tmp_path, parents=True, exist_ok=False)
        outpath = tmp_path / f"{title}.%(ext)s"

        options = self.build_options(str(outpath), cancellation_token=cancellation_token)
        with self._open_ydl(options) as ydl:
            self._raise_if_cancelled(cancellation_token)
            downloaded_info = ydl.extract_info(url, download=True)
            self._raise_if_cancelled(cancellation_token)
            artifacts = discover_download_artifacts(
                info=downloaded_info,
                ydl=ydl,
                output_stem=tmp_path / title,
                path_exists=self.dependencies.path_exists,
                require_metadata=self.policy.require_metadata,
                require_thumbnail=self.policy.require_thumbnail,
            )

        self._raise_if_cancelled(cancellation_token)
        stored_artifacts = self.artifact_store.store(
            artifacts,
            cancellation_check=(
                cancellation_token.raise_if_cancelled if cancellation_token is not None else None
            ),
        )
        # Keep failed requests intact for recovery, especially if rollback fails.
        try:
            shutil.rmtree(tmp_path)
        except OSError:
            logging.getLogger(__name__).warning(
                "Could not remove completed download directory %s", tmp_path, exc_info=True
            )
        return DownloadOutcome(
            video_id=str(downloaded_info.get("id") or ""),
            title=str(
                downloaded_info.get("fulltitle")
                or downloaded_info.get("title")
                or downloaded_info.get("id")
                or url
            ),
            source_url=str(
                downloaded_info.get("webpage_url") or downloaded_info.get("original_url") or url
            ),
            artifacts=stored_artifacts,
        )

    def _load_download_info(
        self,
        url: str,
        info_loader: InfoLoader,
        cancellation_token: Cancellation | None,
    ) -> DownloadInfo:
        retry_policy = self.policy.retry_policy
        if retry_policy is None:
            self._raise_if_cancelled(cancellation_token)
            return info_loader(url)

        max_attempts = retry_policy.max_attempts
        max_wait_seconds = retry_policy.max_wait_seconds
        attempts = 0
        waited_seconds = 0.0
        while True:
            self._raise_if_cancelled(cancellation_token)
            attempts += 1
            try:
                return info_loader(url)
            except (
                ScheduledVideoPending,
                yt_dlp.utils.DownloadError,
                yt_dlp.utils.ExtractorError,
                KeyError,
            ) as error:
                decision = retry_policy.decide(error)
                if decision.status is RetryStatus.PERMANENT_FAILURE:
                    raise PermanentDownloadError(
                        "Download failure is not retryable",
                        original_error=error,
                        attempts=attempts,
                        waited_seconds=waited_seconds,
                    ) from error

                wait_seconds = decision.wait_seconds
                if (max_attempts is not None and attempts >= max_attempts) or (
                    max_wait_seconds is not None
                    and waited_seconds + wait_seconds > max_wait_seconds
                ):
                    raise DownloadRetryLimitExceeded(
                        "Download retry limit exceeded",
                        original_error=error,
                        attempts=attempts,
                        waited_seconds=waited_seconds,
                    ) from error
                if cancellation_token is not None:
                    cancellation_token.wait(wait_seconds)
                else:
                    self.dependencies.sleep(wait_seconds)
                waited_seconds += wait_seconds

    @staticmethod
    def _raise_if_cancelled(cancellation_token: Cancellation | None) -> None:
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled()

    def build_options(
        self,
        outpath: str,
        cancellation_token: Cancellation | None = None,
    ) -> dict[str, object]:
        options: dict[str, object] = {
            "outtmpl": outpath,
            "format": "bestvideo+bestaudio/best",
            "merge_output_format": "mkv",
            "noplaylist": True,
            "nooverwrites": True,
            "keepvideo": False,
            "hls_use_mpegts": True,
            "writeinfojson": True,
            "embed_metadata": True,
            "writethumbnail": True,
            "embedthumbnail": True,
            "postprocessor_args": {
                "videoconvertor": ["-c:v", "copy"],
            },
            "postprocessors": [
                {
                    "key": "FFmpegVideoConvertor",
                    "preferedformat": "mp4",
                },
                {
                    "key": "FFmpegMetadata",
                    "add_metadata": True,
                },
                {
                    "key": "EmbedThumbnail",
                    "already_have_thumbnail": True,
                },
            ],
        }
        if self.policy.live_from_start:
            options["live_from_start"] = True
        options.update(self._cookie_options())
        if cancellation_token is not None:
            options["progress_hooks"] = [
                lambda _: cancellation_token.raise_if_cancelled(),
            ]
        return options
