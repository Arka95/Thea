# Timeline development

[Back to Thea](../../README.md) | [Usage](README.md)

`src\timeline\timeline.py` turns a shot plan into an
[OpenTimelineIO](https://opentimelineio.readthedocs.io/) timeline and reads or
writes `.otio` files. It doesn't analyze, render or crop media.

## Plan objects

| Object | Becomes | Fields |
|--------|---------|--------|
| `TrackPlan` | `Track` (`video` or `audio`) | `name`, `kind`, ordered `items` |
| `ClipPlan` | `Clip` with an `ExternalReference` | Absolute `path`, `start_frame`, `duration_frames`, optional `name` (default: file stem), `rate`, `video_id`, `thea` metadata, `markers` |
| `GapPlan` | `Gap` | `duration_frames` |
| `MarkerPlan` | `Marker` on its clip | `name`, source `frame`, `duration_frames` (0 = point), `color`, `comment` |

Times are whole frames. `build_timeline` takes `target_fps`, the output frame
rate, defaulting to 30. Gaps use it, and it's stored as the rate of
`global_start_time`, which editors read as the timeline rate. A clip's `rate`
is its source's frame rate and defaults to `target_fps`. Items on a track play
in list order, so a clip's timeline position comes from the items before it.

```python
from pathlib import Path
from timeline import ClipPlan, TrackPlan, build_timeline, write_timeline

source = Path(r"E:\Trips\Vietnam\HoiAn\VID_0042.MP4")
shot = ClipPlan(source, 372, 120, video_id="3f9c2a",
                thea={"place": "Hoi An Ancient Town", "tags": ["lanterns"]})
camera_sound = ClipPlan(source, 372, 120)
timeline = build_timeline(
    "Hoi An Lantern Festival - Reel",
    [TrackPlan("V1", "video", [shot]),
     TrackPlan("A2", "audio", [camera_sound])],
    target_fps=30,
    thea={"aspect_ratio": "9:16", "event_id": "hoi-an-lantern-festival"},
)
write_timeline(timeline, r"E:\Edits\reel.otio")
```

## Contracts

- A timeline is self-contained: it holds everything needed to understand and
  render the edit, including each clip's place, tags and framing under
  `metadata.thea`. Nothing requires Thea's catalogue.
- A clip's optional `video_id` is its catalogue `content_hash`, stored in
  `metadata.thea` as a reference only.
- Timeline-level `metadata.thea` always contains `schema_version` (currently
  `1`), the version of Thea's metadata layout.
- `start_seconds` defaults to 0, so timelines start at `00:00:00:00`.
- Source paths are stored as `file:///` URLs and must be absolute.
- `write_timeline` requires an `.otio` path, creates parent folders and never
  overwrites an existing file.
- OpenTimelineIO is imported only when a timeline function runs. Install it
  with the `timeline` extra: `python -m pip install -e .[timeline]`.

The [usage README](README.md) is an owner-maintained template; don't edit it.

## Tests

```powershell
python -m pytest src\timeline\tests -q
```

The tests build timelines in memory and round-trip them through temporary
`.otio` files. They don't need media files.
