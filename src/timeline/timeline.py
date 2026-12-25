"""Build, write and read OpenTimelineIO (OTIO) timelines from Thea edit plans."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

THEA_METADATA_KEY = "thea"
THEA_SCHEMA_VERSION = 1
DEFAULT_START_SECONDS = 0.0
DEFAULT_TARGET_FPS = 30.0

TrackKind = Literal["video", "audio"]


@dataclass(frozen=True)
class MarkerPlan:
    """A note pinned to a clip, positioned in the clip's source frames."""

    name: str
    frame: int
    duration_frames: int = 0
    color: str = "RED"
    comment: str = ""


@dataclass(frozen=True)
class ClipPlan:
    """An excerpt of a source file: `duration_frames` starting at `start_frame`.

    `rate` is the source's frame rate and defaults to the timeline's target rate.
    `video_id` is the catalogue video's `content_hash`; the timeline doesn't depend on it.
    """

    path: str | Path
    start_frame: int
    duration_frames: int
    name: str = ""
    rate: float | None = None
    video_id: str | None = None
    thea: Mapping[str, Any] = field(default_factory=dict)
    markers: Sequence[MarkerPlan] = ()


@dataclass(frozen=True)
class GapPlan:
    """Empty space on a track."""

    duration_frames: int


@dataclass(frozen=True)
class TrackPlan:
    """A video or audio layer whose items play one after another."""

    name: str
    kind: TrackKind
    items: Sequence[ClipPlan | GapPlan]


def _otio():
    try:
        import opentimelineio
    except ImportError as exc:
        raise ImportError(
            "Timelines need OpenTimelineIO: python -m pip install -e .[timeline]"
        ) from exc
    return opentimelineio


def _check_rate(rate: float) -> None:
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError(f"Frame rate must be a positive finite number: {rate}")


def _check_frames(label: str, value: int, *, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}: {value!r}")


def _time_range(otio, start: int, duration: int, rate: float):
    return otio.opentime.TimeRange(
        otio.opentime.RationalTime(start, rate),
        otio.opentime.RationalTime(duration, rate),
    )


def _build_clip(otio, plan: ClipPlan, timeline_rate: float):
    rate = timeline_rate if plan.rate is None else plan.rate
    _check_rate(rate)
    _check_frames("Clip start_frame", plan.start_frame, minimum=0)
    _check_frames("Clip duration_frames", plan.duration_frames, minimum=1)
    source = Path(plan.path)
    if not source.is_absolute():
        raise ValueError(f"Clip path must be absolute: {source}")
    thea = dict(plan.thea)
    if plan.video_id is not None:
        if thea.get("video_id", plan.video_id) != plan.video_id:
            raise ValueError(f"Conflicting video_id for {source.name}")
        thea["video_id"] = plan.video_id

    clip = otio.schema.Clip(
        name=plan.name or source.stem,
        media_reference=otio.schema.ExternalReference(target_url=source.as_uri()),
        source_range=_time_range(otio, plan.start_frame, plan.duration_frames, rate),
        metadata={THEA_METADATA_KEY: thea} if thea else {},
    )
    for marker in plan.markers:
        _check_frames("Marker frame", marker.frame, minimum=0)
        _check_frames("Marker duration_frames", marker.duration_frames, minimum=0)
        clip.markers.append(
            otio.schema.Marker(
                name=marker.name,
                marked_range=_time_range(otio, marker.frame, marker.duration_frames, rate),
                color=marker.color,
                comment=marker.comment,
            )
        )
    return clip


def _build_track(otio, plan: TrackPlan, rate: float):
    kinds = {"video": otio.schema.TrackKind.Video, "audio": otio.schema.TrackKind.Audio}
    if plan.kind not in kinds:
        raise ValueError(f"Track kind must be 'video' or 'audio': {plan.kind!r}")
    track = otio.schema.Track(name=plan.name, kind=kinds[plan.kind])
    for item in plan.items:
        if isinstance(item, GapPlan):
            _check_frames("Gap duration_frames", item.duration_frames, minimum=1)
            track.append(otio.schema.Gap(source_range=_time_range(otio, 0, item.duration_frames, rate)))
        elif isinstance(item, ClipPlan):
            track.append(_build_clip(otio, item, rate))
        else:
            raise TypeError(f"Track items must be ClipPlan or GapPlan: {type(item).__name__}")
    return track


def build_timeline(
    name: str,
    tracks: Sequence[TrackPlan],
    target_fps: float = DEFAULT_TARGET_FPS,
    *,
    thea: Mapping[str, Any] | None = None,
    start_seconds: float = DEFAULT_START_SECONDS,
):
    """Return an OTIO timeline at `target_fps`; tracks keep plan order and `thea` gains a schema version."""
    otio = _otio()
    _check_rate(target_fps)
    if not math.isfinite(start_seconds) or start_seconds < 0:
        raise ValueError(f"start_seconds must be a nonnegative finite number: {start_seconds}")

    timeline = otio.schema.Timeline(
        name=name,
        global_start_time=otio.opentime.RationalTime(round(start_seconds * target_fps), target_fps),
        metadata={THEA_METADATA_KEY: {**(thea or {}), "schema_version": THEA_SCHEMA_VERSION}},
    )
    for track in tracks:
        timeline.tracks.append(_build_track(otio, track, target_fps))
    return timeline


def write_timeline(timeline, output_path: str | Path) -> str:
    """Write `.otio` JSON without overwriting an existing file; return the absolute path."""
    otio = _otio()
    path = Path(output_path)
    if path.suffix.lower() != ".otio":
        raise ValueError(f"Timeline output must use the .otio extension: {path}")
    text = otio.adapters.write_to_string(timeline, adapter_name="otio_json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)
    return str(path.resolve())


def read_timeline(path: str | Path):
    """Load an `.otio` file as an OTIO timeline."""
    return _otio().adapters.read_from_file(str(path), adapter_name="otio_json")
