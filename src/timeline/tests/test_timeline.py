from pathlib import Path

import pytest

from timeline import (
    ClipPlan,
    GapPlan,
    MarkerPlan,
    TrackPlan,
    build_timeline,
    read_timeline,
    write_timeline,
)

SOURCE_DIR = Path(r"E:\Trips\Vietnam\HoiAn")


def _plan():
    framing = {"mode": "fixed_crop", "x": 1317, "y": 8, "width": 1206, "height": 2144}
    video = TrackPlan(
        "V1",
        "video",
        [
            ClipPlan(
                SOURCE_DIR / "VID_0042.MP4",
                372,
                120,
                name="VID_0042 riverfront lanterns",
                video_id="3f9c2a",
                thea={"framing": framing},
                markers=[MarkerPlan("establishing", 372)],
            ),
            ClipPlan(SOURCE_DIR / "VID_0051.MP4", 600, 120),
        ],
    )
    music = TrackPlan("A1", "audio", [ClipPlan(SOURCE_DIR / "lantern_theme.wav", 300, 240)])
    camera = TrackPlan("A2", "audio", [GapPlan(120), ClipPlan(SOURCE_DIR / "VID_0051.MP4", 600, 120)])
    return [video, music, camera]


def test_build_places_clips_and_gaps_in_track_order():
    timeline = build_timeline("Reel", _plan(), 30, thea={"aspect_ratio": "9:16"})

    v1, _music, a2 = timeline.tracks
    assert [t.kind for t in timeline.tracks] == ["Video", "Audio", "Audio"]
    assert timeline.duration().value == 240
    assert v1.range_of_child_at_index(1).start_time.value == 120
    assert a2.range_of_child_at_index(1).start_time.value == 120
    assert timeline.global_start_time.to_timecode() == "00:00:00:00"
    assert dict(timeline.metadata["thea"]) == {"aspect_ratio": "9:16", "schema_version": 1}
    assert build_timeline("Reel", []).global_start_time.rate == 30

    first = v1[0]
    assert first.media_reference.target_url == (SOURCE_DIR / "VID_0042.MP4").as_uri()
    assert first.source_range.start_time.value == 372
    assert first.metadata["thea"]["framing"]["mode"] == "fixed_crop"
    assert first.markers[0].name == "establishing"
    assert v1[1].name == "VID_0051"


def test_write_round_trips_and_refuses_to_overwrite(tmp_path):
    timeline = build_timeline("Reel", _plan(), 30)
    output = tmp_path / "edit" / "reel.otio"

    assert write_timeline(timeline, output) == str(output.resolve())
    loaded = read_timeline(output)
    assert loaded.duration().value == 240
    assert loaded.tracks[0][0].metadata["thea"]["video_id"] == "3f9c2a"

    original = output.read_bytes()
    with pytest.raises(FileExistsError):
        write_timeline(timeline, output)
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    "tracks",
    [
        [TrackPlan("V1", "video", [ClipPlan(Path("relative.mp4"), 0, 30)])],
        [TrackPlan("V1", "video", [ClipPlan(SOURCE_DIR / "a.mp4", -1, 30)])],
        [TrackPlan("V1", "video", [ClipPlan(SOURCE_DIR / "a.mp4", 0, 0)])],
        [TrackPlan("V1", "video", [GapPlan(0)])],
        [TrackPlan("S1", "subtitle", [])],
        [TrackPlan("V1", "video", [ClipPlan(SOURCE_DIR / "a.mp4", 0, 30, video_id="a", thea={"video_id": "b"})])],
    ],
)
def test_build_rejects_invalid_plans(tracks):
    with pytest.raises(ValueError):
        build_timeline("Reel", tracks, 30)


def test_write_requires_otio_extension(tmp_path):
    with pytest.raises(ValueError):
        write_timeline(build_timeline("Reel", [], 30), tmp_path / "reel.json")
    assert not (tmp_path / "reel.json").exists()
