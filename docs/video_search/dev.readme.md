# Video search development

[Back to Thea](../../README.md) | [Usage](README.md)

`src\video_search` answers catalogue queries from stored data only. The catalogue
(`video-index.sqlite3`) is opened read-only; derived vectors live in a separate,
rebuildable `video-vectors.sqlite3`.

## Modules

| Module | Responsibility |
|--------|----------------|
| `search.py` | `search_videos`: validates arguments, applies country/place/date filters, turns query places into filters, ranks with keywords and vectors, fuses rankings with reciprocal-rank fusion (k = 60) |
| `places.py` | Accent/case/space folding (`fold`, `words`, `place_key`), ISO country keys through pycountry, aliases from `config\search\place_aliases.json`, longest-phrase place detection |
| `keyword.py` | In-memory SQLite FTS5 index per search (`porter unicode61 remove_diacritics 2`), bm25 field weights, every term required, `nature`/`drone` concept expansion, at most eight terms; terms are quoted so operators are plain text |
| `encoder.py` | Pinned ONNX sentence-embedding models (`MODELS`), SHA-256-verified download into `DATA_DIR\models`, mean pooling and L2 normalization |
| `vectors.py` | `document_text` (description, tags, folder place, state, country) and `VectorIndex` over sqlite-vec |
| `filters.py` | `VideoSearch` structured catalogue filters for Python callers |

## Vector index

`video-vectors.sqlite3` contains:

| Table | Columns |
|-------|---------|
| `meta` | `model` = encoder model id; a different model drops and rebuilds the index |
| `documents` | `id`, `content_hash` (unique), `text_sha` of the embedded text |
| `vec_documents` | sqlite-vec `vec0(id, embedding float[N] distance_metric=cosine)` |

Each search calls `VectorIndex.sync`: vectors whose catalogue row is gone or
whose text hash changed are deleted, and missing ones are encoded in batches of
64. Videos without a description or tags get no vector. KNN runs inside
sqlite-vec with `id IN (...)` restricted to the filtered candidates, capped at
4096 neighbours. Similarity is `1 - cosine distance`.

Any failure to load the model, the extension or the index (`ImportError`,
`OSError`, `LookupError`, `AttributeError`, `sqlite3.Error`) degrades to keyword
ranking with `semantic.status = "unavailable"`.

## Adding a model

Add a `ModelSpec` to `encoder.MODELS` with the Hugging Face repository, a pinned
commit, each file's repository path and SHA-256, the output dimension and token
limit. Only BERT-style encoders with mean pooling are supported. Re-tune
`search_min_similarity` with the real-model test, because similarity ranges
differ between models.

## Tests

`src\video_search\tests` loads `resources\mock_travel_videos.csv`: 174 videos
from real itineraries for Japan, Vietnam, Thailand, Bali, South Korea and
Malaysia, with every catalogue column. Phone clips have GPS, a description and
tags; drone clips have tags only; action-camera clips have a description but no
GPS; camera clips have only a path. `mock_library.py` explains the layout and
writes the CSV into a temporary catalogue.

Units replace the model with `fake_encoder.FakeEncoder` (concept synonyms plus
hashed word buckets) and use real sqlite-vec. The real-model test is opt-in:

```powershell
$env:THEA_SEARCH_MODELS_DIR = "E:\Thea\models"
python -m pytest src\video_search\tests -k real_model -q
```

## Follow-up work

See [open work](../todo/README.md): calling-agent query assistance and visual
embeddings produced during metadata extraction.
