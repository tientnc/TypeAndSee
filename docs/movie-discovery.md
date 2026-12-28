# Movie discovery

Type films you enjoyed to get recommendations for unseen films. The browser demo uses an attributed catalogue, real MiniLM sentence embeddings, an Orama vector index, and preference-aware reranking. It runs on GitHub Pages without a model API or paid backend.

## Your history

Add a film with the title picker to mark it liked. The history panel lets you change it to watched or disliked, or remove it. Every film marked liked, watched, or disliked is excluded from recommendation results. Favorites contribute to the taste profile; merely watched films do not imply a positive preference.

Import `watched.csv`, `ratings.csv`, or `watchlist.csv` from an unzipped Letterboxd export. CSV data is parsed locally. Title and year must identify a catalogue record unambiguously. Unmatched, ambiguous, and invalid rows are reported. Imported ratings from 3.5 to 5 are treated as likes, 0.5 to 2 as dislikes, and 2.5 to 3 as neutral watched films. Watchlist entries remain unwatched unless another imported record marks them watched.

History is saved in local browser storage. It is not sent to Letterboxd or a server, and it does not sync between browsers or devices. No Letterboxd API or scraping is used.

## Retrieval and ranking

The base catalogue contains 1,809 films, including 103 supplemental titles alongside the selections from the CMU Movie Summary Corpus. The refresh adds films from Wikipedia's yearly film categories beginning in 2024 and includes their linked article leads, genres, runtimes, and directors where available. The catalogue count and most recent refresh date appear on the map. Original source links and data licenses appear in the app and in `catalogue/README.md`.

Each normalized 384-dimensional vector encodes the title, grouped genres, detailed genre tags, and plot, premise, or article lead. Up to eight diverse favorite-film anchors retrieve vector neighbors. Shared directors add candidates. A ranker combines synopsis similarity, shared genres and directors, an optional request embedding, and penalties for similarity to disliked films. Hard filters exclude seen titles and enforce genre, year, watchlist, and known-runtime constraints. A final diversity pass reduces repetitive suggestions.

An optional description can express a mood. Its first use downloads a quantized text model. Simple requests such as `under 120 minutes`, `before 2000`, and `no horror` also produce explicit filters, shown in the trace. Other language contributes to semantic similarity; it is not guaranteed to become a hard constraint. Use the controls for explicit constraints.

The main view is a perspective 3D PCA projection on a white canvas with red, green, and blue axes. Auto rotation starts on unless the browser requests reduced motion. It pauses while dragging or hovering over a film. Use the map controls to stop rotation, zoom, or reset the view. Add a title to highlight its dot in amber, or open Suggestions to see recommendations in green. Projection changes distances. Recommendations use the original vectors.

## Explanations and tracing

Basic match reasons are computed from the actual favorite-film anchor, overlapping genres, and verified shared directors.

The trace records taste-anchor selection, vector retrieval, exclusion/filtering, reranking, and optional request-embedding timings. External model API cost per query is $0. Runtime and electricity are supplied by the visitor's device.

Generated RAG explanations and optional agent orchestration are planned for a later version. This release focuses on the working recommendation demo.

## Run and verify

```bash
python3 -m http.server 8000 --directory web
```

With Chrome installed, run the real-browser checks:

```bash
uv sync --extra test
uv run python scripts/movie_smoke.py
```

Use `--url https://tientnc.github.io/TypeAndSee/web/` to test the deployed site. The check exercises selection, exclusion, filters, CSV imports, watchlist semantics, persistence, the movie map, and encoder compatibility.

The evaluation suite in `catalogue/evaluation.json` has a small set of manually labeled semantic relationships. Its Recall@12 and NDCG@12 are compared with a box-office baseline. This is an incomplete content-relevance check, not a held-out user-preference benchmark or proof that a person will enjoy the recommendations.

The original image demo remains at `web/images/`, and the separate Python image API remains available. The deployed movie app does not require a cloud database, TMDB token, Letterboxd login, or paid billing account.

The recorded demo run in `catalogue/evaluation-results.json` measured mean Recall@12 of 0.493 and NDCG@12 of 0.483 across five labeled queries. The box-office baseline had Recall@12 of 0. Retrieval and reranking took roughly 5-10 ms per query on the test machine, excluding initial loading.

## Catalogue refresh

The included GitHub Actions workflow refreshes the catalogue on pushes to `main`, on manual runs, and daily at 09:23 UTC. Set **Settings → Pages → Build and deployment → Source** to **GitHub Actions** to publish the refreshed site. The workflow builds and uploads the site as a Pages artifact. A failed refresh leaves the previous deployment available.

New films appear after Wikipedia adds them to a supported year category and provides a usable article lead. Release dates and coverage depend on Wikipedia. The refresh keeps existing film IDs so saved history and Letterboxd matches continue to work. It embeds only added records and updates the 3D projection for the expanded catalogue.

Search, history, recommendations, and film details show licensed Wikimedia Commons artwork where available. Details link to each file and display its credit and license. Titles with missing or unavailable artwork have a typographic cover.

Each 384-dimensional float32 embedding uses 1,536 bytes. The browser downloads the static catalogue and vectors when the movie app opens. Covers load as they enter view.
