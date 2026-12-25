# Video search

[Back to Thea](../../README.md) | [Development](dev.readme.md)

`thea search` (MCP tool `search`) finds indexed videos the way photo apps do:
by what the footage shows, where it was recorded and when. It reads only what
earlier steps stored in the catalogue: descriptions from captioning, tags,
country and state from indexing, folder names, and recording dates. It never
opens video files.

```powershell
thea search "kayaking in ningbinh"
thea search "paddling" --country Vietnam
thea search "street food at night" --date-from 2024-11-01 --date-to 2024-11-30
thea search "" --place Hakone
```

| Option | MCP parameter | Meaning |
|--------|---------------|---------|
| `QUERY` | `query` | Free text. Place names become filters; the other words are matched by meaning and keywords |
| `--limit N` | `limit` | Results to return, 1-100 (default: 20) |
| `--country NAME` | `country` | Only videos indexed in this country; names and ISO codes work ("VN", "Vietnam", "Viet Nam") |
| `--place NAME` | `place` | Only videos whose country, state, tags or folder names name this place |
| `--date-from`, `--date-to` | `date_from`, `date_to` | Recording date range, `YYYY-MM-DD`, inclusive |

## How a query is read

1. **Places become filters.** Query words that name an indexed country, state
   or folder filter the results. Matching ignores accents, case and spaces, so
   "ningbinh", "Ninh Binh" and "Ninh Bình" are the same place, and "Vietnam"
   matches the indexed "Viet Nam". Folder names count too, and a trip folder
   such as `Bali_2024_07` names "Bali". Extra spellings ("Saigon", "Korea")
   live in `config\search\place_aliases.json`.
2. **Other words are ranked by meaning.** A small local text model
   (all-MiniLM-L6-v2) compares the query with each video's stored description,
   tags and place, so "paddling" finds a video described as "Kayaking on the
   river". Matches below `search_min_similarity` are dropped.
3. **Keywords boost exact matches.** Videos whose text contains every query
   word (word forms included: "kayaks" matches "kayaking") rank above
   meaning-only matches.

A query of only places or filters lists the matching videos by recording time.

## Results

The CLI prints one JSON object; MCP returns the same object as the tool's
structured result:

```json
{
  "db": "E:\\Thea\\video-index.sqlite3",
  "query": "kayaking in ningbinh",
  "filters": {"country": null, "place": null, "date_from": null, "date_to": null,
              "places": ["ninhbinh"]},
  "semantic": {"status": "ok", "model": "sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4",
               "text": "kayaking", "min_similarity": 0.3, "newly_encoded": 0},
  "total": 3,
  "results": [
    {
      "content_hash": "p:3f9c...",
      "path": "E:\\Footage\\Vietnam_2025_03\\NinhBinh\\IMG_0043.MOV",
      "name": "IMG_0043.MOV",
      "creation_time": "2025-03-04T09:17:00+07:00",
      "country": "Viet Nam", "state": "Ninh Bình",
      "description": "Kayaking on the Ngo Dong river below karst cliffs.",
      "tags": ["kayaking", "river", "karst"],
      "score": 0.032787,
      "matches": {"keyword": 1.8797, "semantic": 0.5266},
      "exists": true
    }
  ]
}
```

| Field | Meaning |
|-------|---------|
| `filters` | The filters passed, plus `places`: place keys found in the query |
| `semantic.status` | `ok`; `unavailable` with a `reason` (usually the missing `search` extra); or `not requested` for place- or filter-only queries |
| `semantic.newly_encoded` | Videos whose vectors this search created or refreshed |
| `total` | All matching videos; `results` holds at most `limit` of them |

Each result holds every catalogue field (the example shows a subset) plus:

| Field | Meaning |
|-------|---------|
| `score` | Combined rank score; results are sorted highest first |
| `matches.keyword` | Keyword relevance, or `null` when not every query word appears |
| `matches.semantic` | Cosine similarity of the query and the video's text, or `null` below `search_min_similarity` |
| `exists` | Whether the file is currently at `path`; checked live, never stored |

Place- or filter-only queries list videos by recording time, oldest first, with
`score` 0. Results are returned only; nothing about them is saved.

## Stored data

Search uses three things in `DATA_DIR`:

| Location | Contents | Written by |
|----------|----------|------------|
| `video-index.sqlite3`, table `videos` | One row per video keyed by `content_hash`: path, name, folder, size, `creation_time`, device, GPS, country, state, `description`, `tags` (JSON array), resolution, fps, duration | Indexing and captioning; search only reads it |
| `video-vectors.sqlite3` | `meta` (model id; a new model rebuilds the index), `documents` (`content_hash`, `text_sha` of the encoded text), `vec_documents` (sqlite-vec table with one 384-number vector per video, cosine distance) | Search; derived and safe to delete |
| `models\all-MiniLM-L6-v2` | `model.onnx` (~90 MB) and `tokenizer.json`, checked by SHA-256 | First semantic search |

The text encoded per video is its description, tags, folder place, state and
country joined into one string. Videos with neither description nor tags get no
vector. Each search encodes new or changed videos and removes vectors of videos
no longer in the catalogue. Each vector takes about 1.5 KB.

## Setup

Semantic ranking needs the `search` extra:

```powershell
python -m pip install -e .[search]
```

The first search downloads the ~90 MB model into `DATA_DIR\models` (verified by
SHA-256) and builds `DATA_DIR\video-vectors.sqlite3`. Later searches encode only
videos whose stored text changed. Without the extra, search still works with
keywords, places and dates, and `semantic.reason` says what is missing.

Videos without a description or tags can be found only by place, folder and
date. Caption them (`thea caption`) to make them searchable by content.

Settings (`config\settings\settings.json`):

| Setting | Default | Meaning |
|---------|---------|---------|
| `search_model` | `all-MiniLM-L6-v2` | Text-embedding model name |
| `search_min_similarity` | `0.3` | Lowest cosine similarity kept as a meaning match |
