import unittest
from pathlib import Path

from yt_dl_bot.artifact_discovery import (
    ArtifactDiscoveryError,
    DownloadedArtifacts,
    discover_download_artifacts,
)


class FakeYoutubeDL:
    def __init__(self, prepared_filename):
        self.prepared_filename = prepared_filename

    def prepare_filename(self, _info):
        return self.prepared_filename


class ArtifactDiscoveryTest(unittest.TestCase):
    def discover(
        self,
        info,
        existing,
        *,
        prepared="/tmp/output.mp4",
        require_metadata=True,
        require_thumbnail=True,
    ):
        return discover_download_artifacts(
            info=info,
            ydl=FakeYoutubeDL(prepared),
            output_stem=Path("/tmp/output"),
            path_exists=lambda path: path in {Path(item) for item in existing},
            require_metadata=require_metadata,
            require_thumbnail=require_thumbnail,
        )

    def test_discovers_extension_variants_from_returned_info(self):
        info = {
            "filepath": "/tmp/output.mkv",
            "infojson_filename": "/tmp/output.info.json",
            "thumbnails": [
                {"filepath": "/tmp/output.jpg", "ext": "jpg"},
            ],
        }

        result = self.discover(
            info,
            {
                "/tmp/output.mkv",
                "/tmp/output.info.json",
                "/tmp/output.jpg",
            },
            prepared="/tmp/intermediate.webm",
        )

        self.assertEqual(
            result,
            DownloadedArtifacts(
                video=Path("/tmp/output.mkv"),
                metadata=(Path("/tmp/output.info.json"),),
                thumbnails=(Path("/tmp/output.jpg"),),
            ),
        )

    def test_prefers_final_filepath_when_multiple_video_candidates_exist(self):
        info = {
            "filepath": "/tmp/final.mp4",
            "requested_downloads": [
                {"filepath": "/tmp/intermediate.webm"},
            ],
            "infojson_filename": "/tmp/final.info.json",
            "thumbnails": [{"filepath": "/tmp/final.webp"}],
        }

        result = self.discover(
            info,
            {
                "/tmp/final.mp4",
                "/tmp/intermediate.webm",
                "/tmp/final.info.json",
                "/tmp/final.webp",
            },
        )

        self.assertEqual(result.video, Path("/tmp/final.mp4"))

    def test_accepts_final_filepath_outside_the_extension_allowlist(self):
        final_path = "/tmp/output.ogv"
        for info in (
            {"filepath": final_path},
            {"requested_downloads": [{"filepath": final_path}]},
        ):
            with self.subTest(info=info):
                result = self.discover(
                    info | {"thumbnails": [{"filepath": "/tmp/output.jpg"}]},
                    {final_path, "/tmp/output.mp4", "/tmp/output.info.json", "/tmp/output.jpg"},
                )

                self.assertEqual(result.video, Path(final_path))
                self.assertEqual(result.metadata, (Path("/tmp/output.info.json"),))
                self.assertEqual(result.thumbnails, (Path("/tmp/output.jpg"),))

    def test_does_not_accept_sidecars_or_partial_files_as_final_video(self):
        for path in ("/tmp/output.webp", "/tmp/output.ogv.part", "/tmp/output.ogv.part-Frag1"):
            with self.subTest(path=path), self.assertRaises(ArtifactDiscoveryError) as raised:
                self.discover(
                    {"filepath": path},
                    {path},
                    require_metadata=False,
                    require_thumbnail=False,
                )
            self.assertEqual(raised.exception.missing, ("video",))

    def test_does_not_treat_an_unidentified_move_destination_as_video(self):
        with self.assertRaises(ArtifactDiscoveryError) as raised:
            self.discover(
                {"__files_to_move": {"/tmp/work/output.vtt": "/tmp/output.vtt"}},
                {"/tmp/output.vtt"},
                require_metadata=False,
                require_thumbnail=False,
            )

        self.assertEqual(raised.exception.missing, ("video",))

    def test_absolute_and_relative_aliases_are_discovered_only_once(self):
        output_stem = Path("downloads/cache/request/video")
        video = output_stem.with_suffix(".mp4")
        metadata = output_stem.with_suffix(".info.json")
        thumbnail = output_stem.with_suffix(".webp")
        second_thumbnail = output_stem.with_suffix(".jpg")
        existing = {
            video,
            video.resolve(),
            metadata,
            metadata.resolve(),
            thumbnail,
            thumbnail.resolve(),
            second_thumbnail,
        }

        result = discover_download_artifacts(
            info={
                "filepath": str(video.resolve()),
                "infojson_filename": str(metadata),
                "thumbnails": [
                    {"filepath": str(thumbnail.resolve()), "ext": "webp"},
                    {"filepath": str(second_thumbnail)},
                ],
            },
            ydl=FakeYoutubeDL(str(video)),
            output_stem=output_stem,
            path_exists=existing.__contains__,
            require_metadata=True,
            require_thumbnail=True,
        )

        self.assertEqual(result.video, video.resolve())
        self.assertEqual(result.metadata, (metadata,))
        self.assertEqual(result.thumbnails, (thumbnail.resolve(), second_thumbnail))

    def test_uses_prepare_filename_when_final_path_is_not_reported(self):
        result = self.discover(
            {
                "infojson_filename": "/tmp/output.info.json",
                "thumbnails": [{"filepath": "/tmp/output.png"}],
            },
            {
                "/tmp/prepared.webm",
                "/tmp/output.info.json",
                "/tmp/output.png",
            },
            prepared="/tmp/prepared.webm",
        )

        self.assertEqual(result.video, Path("/tmp/prepared.webm"))

    def test_reports_missing_sidecars_when_explicitly_required(self):
        with self.assertRaises(ArtifactDiscoveryError) as raised:
            self.discover(
                {"filepath": "/tmp/output.mp4"},
                {"/tmp/output.mp4"},
            )

        self.assertEqual(
            raised.exception.missing,
            ("metadata", "thumbnail"),
        )

    def test_generic_policy_allows_missing_optional_sidecars(self):
        result = self.discover(
            {"filepath": "/tmp/output.webm"},
            {"/tmp/output.webm"},
            prepared="/tmp/output.webm",
            require_metadata=False,
            require_thumbnail=False,
        )

        self.assertEqual(result.video, Path("/tmp/output.webm"))
        self.assertEqual(result.metadata, ())
        self.assertEqual(result.thumbnails, ())

    def test_video_is_always_required(self):
        with self.assertRaises(ArtifactDiscoveryError) as raised:
            self.discover(
                {
                    "infojson_filename": "/tmp/output.info.json",
                    "thumbnails": [{"filepath": "/tmp/output.webp"}],
                },
                {
                    "/tmp/output.info.json",
                    "/tmp/output.webp",
                },
                require_metadata=False,
                require_thumbnail=False,
            )

        self.assertEqual(raised.exception.missing, ("video",))


if __name__ == "__main__":
    unittest.main()
