# Timeline

[Back to Thea](../../README.md)

> **Template document. Agents must never change this file**, including while
> revising or refactoring documentation. Only the owner edits it.

Thea's timelines are [OpenTimelineIO](https://opentimelineio.readthedocs.io/)
(OTIO) files. An OTIO file describes an edit: which source files are used,
which part of each, and in what order. DaVinci Resolve imports and exports it.
Thea-specific data lives under each object's `metadata.thea` key.

## Example edit

A 14-second, 9:16 reel at 30 fps: four video clips on V1, background music on
A1, and the third shot's camera sound on A2.

| Timeline | V1 (video) | A1 (music) | A2 (camera sound) |
|---|---|---|---|
| 0–4 s | `VID_0042` 12.4–16.4 s, fixed crop | `lantern_theme` 10–24 s | Gap |
| 4–7 s | `VID_0047` 7–10 s, pan | ↓ | Gap |
| 7–11 s | `VID_0051` 20–24 s, fixed crop | ↓ | `VID_0051` 20–24 s |
| 11–14 s | `VID_0063` 5–8 s, fixed crop | ↓ | — |

## Annotated OTIO file

Fields appear in the order OTIO 0.18 writes them. The line after each field
describes it. Remove the `//` lines to get a valid `.otio` file.

```jsonc
{
    "OTIO_SCHEMA": "Timeline.1",
    // Object type and version. Every OTIO object has one. This is the whole edit.
    "metadata": {
    // Free-form data for applications. OTIO stores it without interpreting it.
        "thea": {
        // Thea's own fields. Other applications ignore them.
            "aspect_ratio": "9:16",
            // Output shape: 9:16 for a reel, 16:9 for widescreen.
            "event_id": "hoi-an-lantern-festival",
            // Trip event this edit was made for.
            "schema_version": 1
            // Version of Thea's metadata layout. Unrelated to OTIO's versions.
        }
    },
    "name": "Hoi An Lantern Festival - Reel",
    // Timeline name shown in the editor.
    "global_start_time": {
    // Timecode of the first frame.
        "OTIO_SCHEMA": "RationalTime.1",
        // A point in time, stored as a frame count at a frame rate.
        "rate": 30.0,
        // Frames per second.
        "value": 108000.0
        // Frame count: 108000 / 30 = 3600 s, so the timeline starts at 01:00:00:00.
    },
    "tracks": {
    // All tracks of the edit.
        "OTIO_SCHEMA": "Stack.1",
        // A stack plays its children at the same time, layered like V1, A1 and A2.
        "metadata": {},
        // Free-form application data; empty here.
        "name": "tracks",
        // Default name for the timeline's top-level stack.
        "source_range": null,
        // Portion of the stack to use; null uses all of it.
        "effects": [],
        // Effects applied to the whole stack; none here.
        "markers": [],
        // Notes pinned to the whole edit; none here.
        "enabled": true,
        // false would hide or mute the whole stack.
        "color": null,
        // Optional display color in the editor.
        "children": [
        // The tracks, from V1 to A2.
            {
                "OTIO_SCHEMA": "Track.1",
                // A track plays its children one after another.
                "metadata": {},
                // Free-form application data; empty here.
                "name": "V1",
                // Track name shown in the editor.
                "source_range": null,
                // null uses the whole track.
                "effects": [],
                // Effects applied to the whole track; none here.
                "markers": [],
                // Notes pinned to the track; none here.
                "enabled": true,
                // false would hide the track.
                "color": null,
                // Optional display color.
                "children": [
                // Shots in playback order. The first starts at the beginning of the track.
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Shot 1: one excerpt of a source file.
                        "metadata": {
                        // Free-form application data for this shot.
                            "thea": {
                            // Thea's data for this shot.
                                "framing": {
                                // Crop Thea suggests for the target aspect ratio.
                                    "height": 2144,
                                    // Crop height in source pixels.
                                    "mode": "fixed_crop",
                                    // The crop stays in one place for the whole shot.
                                    "width": 1206,
                                    // Crop width: the largest even-pixel 9:16 crop of a 3840 x 2160 frame.
                                    "x": 1317,
                                    // Crop's left edge, in pixels from the frame's left edge. 1317 centers it.
                                    "y": 8
                                    // Crop's top edge, in pixels from the frame's top edge.
                                },
                                "place": "Hoi An Ancient Town",
                                // Where the shot was filmed.
                                "segment_id": "seg_8f21",
                                // Matching segment in Thea's catalogue, with its full analysis.
                                "tags": [
                                // What appears in the shot.
                                    "lanterns",
                                    "riverfront",
                                    "night"
                                ]
                            }
                        },
                        "name": "VID_0042 riverfront lanterns",
                        // Clip label shown in the editor.
                        "source_range": {
                        // Part of the source file this shot uses.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A span of time: a start and a duration.
                            "duration": {
                            // Length of the shot.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 120.0
                                // 120 frames = 4 s.
                            },
                            "start_time": {
                            // In point in the source file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 372.0
                                // Frame 372 = 12.4 s into the source.
                            }
                        },
                        "effects": [],
                        // Effects on this shot; none here.
                        "markers": [
                        // Notes pinned to moments in this shot.
                            {
                                "OTIO_SCHEMA": "Marker.2",
                                // A note at a point or span of time.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "establishing",
                                // Story role: this shot opens the scene.
                                "color": "RED",
                                // Marker color in the editor.
                                "marked_range": {
                                // Where the marker sits, in the clip's source time.
                                    "OTIO_SCHEMA": "TimeRange.1",
                                    // A start and a duration.
                                    "duration": {
                                    // Marker length.
                                        "OTIO_SCHEMA": "RationalTime.1",
                                        // Frame count at a frame rate.
                                        "rate": 30.0,
                                        // Source frame rate.
                                        "value": 0.0
                                        // 0 frames: a single point.
                                    },
                                    "start_time": {
                                    // Marker position.
                                        "OTIO_SCHEMA": "RationalTime.1",
                                        // Frame count at a frame rate.
                                        "rate": 30.0,
                                        // Source frame rate.
                                        "value": 372.0
                                        // Source frame 372: the shot's first frame.
                                    }
                                },
                                "comment": ""
                                // Optional marker text.
                            }
                        ],
                        "enabled": true,
                        // false would hide this shot.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full length of the source file; null means not recorded.
                                "available_image_bounds": null,
                                // Source image area; null means not recorded.
                                "target_url": "file:///E:/Trips/Vietnam/HoiAn/VID_0042.MP4"
                                // Path to the original 4K file, as a file URL.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    },
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Shot 2. Same fields as shot 1.
                        "metadata": {
                        // Free-form application data for this shot.
                            "thea": {
                            // Thea's data for this shot.
                                "framing": {
                                // A crop that moves across the frame during the shot.
                                    "end_x": 2634,
                                    // Final left edge: the crop reaches the frame's right edge.
                                    "end_y": 8,
                                    // Final top edge.
                                    "height": 2144,
                                    // Crop height in source pixels.
                                    "mode": "pan",
                                    // Crop moves from the start position to the end position.
                                    "start_x": 0,
                                    // Starting left edge: the frame's left edge.
                                    "start_y": 8,
                                    // Starting top edge.
                                    "width": 1206
                                    // Crop width in source pixels.
                                },
                                "place": "Thu Bon River",
                                // Where the shot was filmed.
                                "segment_id": "seg_8f37",
                                // Matching catalogue segment.
                                "tags": [
                                // What appears in the shot.
                                    "boats",
                                    "lanterns",
                                    "river"
                                ]
                            }
                        },
                        "name": "VID_0047 lantern boats",
                        // Clip label.
                        "source_range": {
                        // Part of the source file this shot uses.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Length of the shot.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 90.0
                                // 90 frames = 3 s.
                            },
                            "start_time": {
                            // In point in the source file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 210.0
                                // Frame 210 = 7 s into the source.
                            }
                        },
                        "effects": [],
                        // Effects on this shot; none here.
                        "markers": [],
                        // Notes on this shot; none here.
                        "enabled": true,
                        // false would hide this shot.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full source length; not recorded.
                                "available_image_bounds": null,
                                // Source image area; not recorded.
                                "target_url": "file:///E:/Trips/Vietnam/HoiAn/VID_0047.MP4"
                                // Path to the original file.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    },
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Shot 3. Its camera sound is on track A2.
                        "metadata": {
                        // Free-form application data for this shot.
                            "thea": {
                            // Thea's data for this shot.
                                "framing": {
                                // Crop Thea suggests for the target aspect ratio.
                                    "height": 2144,
                                    // Crop height in source pixels.
                                    "mode": "fixed_crop",
                                    // The crop stays in one place.
                                    "width": 1206,
                                    // Crop width in source pixels.
                                    "x": 1317,
                                    // Crop's left edge; centered.
                                    "y": 8
                                    // Crop's top edge.
                                },
                                "place": "Hoi An Night Market",
                                // Where the shot was filmed.
                                "segment_id": "seg_9a02",
                                // Matching catalogue segment; A2's sound clip uses the same ID.
                                "tags": [
                                // What appears in the shot.
                                    "vendor",
                                    "lanterns",
                                    "people"
                                ]
                            }
                        },
                        "name": "VID_0051 lantern vendor",
                        // Clip label.
                        "source_range": {
                        // Part of the source file this shot uses.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Length of the shot.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 120.0
                                // 120 frames = 4 s.
                            },
                            "start_time": {
                            // In point in the source file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 600.0
                                // Frame 600 = 20 s into the source.
                            }
                        },
                        "effects": [],
                        // Effects on this shot; none here.
                        "markers": [],
                        // Notes on this shot; none here.
                        "enabled": true,
                        // false would hide this shot.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full source length; not recorded.
                                "available_image_bounds": null,
                                // Source image area; not recorded.
                                "target_url": "file:///E:/Trips/Vietnam/HoiAn/VID_0051.MP4"
                                // Path to the original file.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    },
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Shot 4, the last shot.
                        "metadata": {
                        // Free-form application data for this shot.
                            "thea": {
                            // Thea's data for this shot.
                                "framing": {
                                // Crop Thea suggests for the target aspect ratio.
                                    "height": 2144,
                                    // Crop height in source pixels.
                                    "mode": "fixed_crop",
                                    // The crop stays in one place.
                                    "width": 1206,
                                    // Crop width in source pixels.
                                    "x": 1317,
                                    // Crop's left edge; centered.
                                    "y": 8
                                    // Crop's top edge.
                                },
                                "place": "Thu Bon River",
                                // Where the shot was filmed.
                                "segment_id": "seg_9b44",
                                // Matching catalogue segment.
                                "tags": [
                                // What appears in the shot.
                                    "lantern release",
                                    "river",
                                    "night"
                                ]
                            }
                        },
                        "name": "VID_0063 lantern release",
                        // Clip label.
                        "source_range": {
                        // Part of the source file this shot uses.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Length of the shot.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 90.0
                                // 90 frames = 3 s.
                            },
                            "start_time": {
                            // In point in the source file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 150.0
                                // Frame 150 = 5 s into the source.
                            }
                        },
                        "effects": [],
                        // Effects on this shot; none here.
                        "markers": [
                        // Notes pinned to moments in this shot.
                            {
                                "OTIO_SCHEMA": "Marker.2",
                                // A note at a point or span of time.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "closing",
                                // Story role: this shot ends the edit.
                                "color": "RED",
                                // Marker color in the editor.
                                "marked_range": {
                                // Where the marker sits, in the clip's source time.
                                    "OTIO_SCHEMA": "TimeRange.1",
                                    // A start and a duration.
                                    "duration": {
                                    // Marker length.
                                        "OTIO_SCHEMA": "RationalTime.1",
                                        // Frame count at a frame rate.
                                        "rate": 30.0,
                                        // Source frame rate.
                                        "value": 0.0
                                        // 0 frames: a single point.
                                    },
                                    "start_time": {
                                    // Marker position.
                                        "OTIO_SCHEMA": "RationalTime.1",
                                        // Frame count at a frame rate.
                                        "rate": 30.0,
                                        // Source frame rate.
                                        "value": 150.0
                                        // Source frame 150: the shot's first frame.
                                    }
                                },
                                "comment": ""
                                // Optional marker text.
                            }
                        ],
                        "enabled": true,
                        // false would hide this shot.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full source length; not recorded.
                                "available_image_bounds": null,
                                // Source image area; not recorded.
                                "target_url": "file:///E:/Trips/Vietnam/HoiAn/VID_0063.MP4"
                                // Path to the original file.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    }
                ],
                "kind": "Video"
                // Track type: Video or Audio.
            },
            {
                "OTIO_SCHEMA": "Track.1",
                // Second track: background music.
                "metadata": {},
                // Free-form application data; empty here.
                "name": "A1 Music",
                // Track name shown in the editor.
                "source_range": null,
                // null uses the whole track.
                "effects": [],
                // Effects on the whole track; none here.
                "markers": [],
                // Notes on the track; none here.
                "enabled": true,
                // false would mute the track.
                "color": null,
                // Optional display color.
                "children": [
                // Audio clips in playback order.
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Audio clip 1: music under the whole edit.
                        "metadata": {
                        // Free-form application data for this clip.
                            "thea": {
                            // Thea's data for this clip.
                                "role": "music"
                                // Purpose of this audio: background music.
                            }
                        },
                        "name": "lantern_theme music",
                        // Clip label.
                        "source_range": {
                        // Part of the music file to use.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Length of the music excerpt.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Timeline frame rate; audio is also measured in timeline frames.
                                "value": 420.0
                                // 420 frames = 14 s, the full edit.
                            },
                            "start_time": {
                            // In point in the music file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Timeline frame rate.
                                "value": 300.0
                                // Frame 300 = 10 s into the song, skipping its intro.
                            }
                        },
                        "effects": [],
                        // Effects on this clip; none here.
                        "markers": [],
                        // Notes on this clip, such as music beats; none here.
                        "enabled": true,
                        // false would mute this clip.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full source length; not recorded.
                                "available_image_bounds": null,
                                // Image area; not applicable to audio.
                                "target_url": "file:///E:/Music/lantern_theme.wav"
                                // Path to the music file.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    }
                ],
                "kind": "Audio"
                // Track type: Audio.
            },
            {
                "OTIO_SCHEMA": "Track.1",
                // Third track: camera sound synced to shot 3.
                "metadata": {},
                // Free-form application data; empty here.
                "name": "A2 Camera sound",
                // Track name shown in the editor.
                "source_range": null,
                // null uses the whole track.
                "effects": [],
                // Effects on the whole track; none here.
                "markers": [],
                // Notes on the track; none here.
                "enabled": true,
                // false would mute the track.
                "color": null,
                // Optional display color.
                "children": [
                // A gap, then the camera-sound clip.
                    {
                        "OTIO_SCHEMA": "Gap.1",
                        // Empty time on the track. Pushes the next clip later.
                        "metadata": {},
                        // Free-form application data; empty here.
                        "name": "",
                        // Optional gap name.
                        "source_range": {
                        // Length of the empty time.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Gap length.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Timeline frame rate.
                                "value": 210.0
                                // 210 frames = 7 s: the length of shots 1 and 2.
                            },
                            "start_time": {
                            // Always 0 for a gap.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Timeline frame rate.
                                "value": 0.0
                                // Zero.
                            }
                        },
                        "effects": [],
                        // Effects; none here.
                        "markers": [],
                        // Notes; none here.
                        "enabled": true,
                        // Whether the gap is active.
                        "color": null
                        // Optional display color.
                    },
                    {
                        "OTIO_SCHEMA": "Clip.2",
                        // Audio clip 2: shot 3's camera sound. Starts at 7 s, the same time as shot 3.
                        "metadata": {
                        // Free-form application data for this clip.
                            "thea": {
                            // Thea's data for this clip.
                                "role": "camera_sound",
                                // Purpose of this audio: sound recorded with the video.
                                "segment_id": "seg_9a02"
                                // Same segment as shot 3, linking picture and sound.
                            }
                        },
                        "name": "VID_0051 vendor camera sound",
                        // Clip label.
                        "source_range": {
                        // Same range as shot 3, so sound and picture stay in sync.
                            "OTIO_SCHEMA": "TimeRange.1",
                            // A start and a duration.
                            "duration": {
                            // Length of the sound.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 120.0
                                // 120 frames = 4 s, matching shot 3.
                            },
                            "start_time": {
                            // In point in the source file.
                                "OTIO_SCHEMA": "RationalTime.1",
                                // Frame count at a frame rate.
                                "rate": 30.0,
                                // Source frame rate.
                                "value": 600.0
                                // Frame 600 = 20 s into the source, matching shot 3.
                            }
                        },
                        "effects": [],
                        // Effects on this clip; none here.
                        "markers": [],
                        // Notes on this clip; none here.
                        "enabled": true,
                        // false would mute this clip.
                        "color": null,
                        // Optional display color.
                        "media_references": {
                        // Source files this clip can use, by key.
                            "DEFAULT_MEDIA": {
                            // Key for the one source this clip uses.
                                "OTIO_SCHEMA": "ExternalReference.1",
                                // A file outside the OTIO file.
                                "metadata": {},
                                // Free-form application data; empty here.
                                "name": "",
                                // Optional reference name.
                                "available_range": null,
                                // Full source length; not recorded.
                                "available_image_bounds": null,
                                // Image area; not used for audio.
                                "target_url": "file:///E:/Trips/Vietnam/HoiAn/VID_0051.MP4"
                                // Same video file as shot 3; the editor uses its audio stream.
                            }
                        },
                        "active_media_reference_key": "DEFAULT_MEDIA"
                        // Key of the source the clip currently uses.
                    }
                ],
                "kind": "Audio"
                // Track type: Audio.
            }
        ]
    }
}
```

## Opening the OTIO file in a video editor

An OTIO file references the original media; it doesn't contain it. Keep the
source files at the paths in `target_url`, or relink them after import.
Editors ignore `metadata.thea`, so Thea's crop and pan don't appear as framing.

| Editor | How to open |
|--------|-------------|
| DaVinci Resolve | **File > Import > Timeline**, select the `.otio` file. Set the project's timeline frame rate to the timeline's target rate (30 fps by default) **before** importing: Resolve can't change it after the project has timelines. |
| Adobe Premiere Pro | Recent versions import OTIO through **File > Import**. Older versions need a Final Cut Pro XML conversion (below). |
| Kdenlive | **File > Import > OpenTimelineIO**, where available. |
| Final Cut Pro | No native OTIO import. Convert to FCPXML, then **File > Import > XML**. |
| Avid Media Composer | No native OTIO import. Convert to AAF, then import the AAF. |

Conversions use OpenTimelineIO's adapter plugins and its `otioconvert` command:

```powershell
python -m pip install otio-fcpx-xml-adapter otio-fcp-adapter otio-aaf-adapter
otioconvert -i reel.otio -o reel.fcpxml   # Final Cut Pro
otioconvert -i reel.otio -o reel.xml      # Premiere Pro (Final Cut Pro 7 XML)
otioconvert -i reel.otio -o reel.aaf      # Avid Media Composer
```

The first command installs the FCPXML, Final Cut Pro 7 XML and AAF adapters;
each `otioconvert` command writes the timeline in the format named by the
output extension. If clips appear offline after import, relink them to the
source folder in the editor's media pool or project panel.
