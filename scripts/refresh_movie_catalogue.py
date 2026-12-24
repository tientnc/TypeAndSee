"""Add films from Wikipedia's yearly categories to the existing search index."""

import argparse
import html
import json
import re
import time
from collections.abc import Iterator
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit

import mwparserfromhell
import numpy as np

from build_movie_catalogue import GENRES, REVISION, ROOT, encode, get, key


FIRST_YEAR = 2024
BATCH_SIZE = 20
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
SOURCE = "wikipedia-refresh"


def query(**parameters):
    url = WIKIPEDIA + "?" + urlencode({
        "action": "query", "format": "json", "formatversion": 2, "maxlag": 5, **parameters,
    })
    for attempt in range(4):
        try:
            result = json.loads(get(url))
            error = result.get("error")
            if not error:
                return result
            if error["code"] not in {"maxlag", "ratelimited"} or attempt == 3:
                raise RuntimeError(error)
        except (URLError, TimeoutError) as error:
            if attempt == 3 or (isinstance(error, HTTPError) and error.code not in {429, 500, 502, 503, 504}):
                raise
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("Wikipedia query retry limit reached")


def batches(items: list, size: int = BATCH_SIZE) -> Iterator[list]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def yearly_pages(year):
    continuation = {}
    while True:
        response = query(list="categorymembers", cmtitle=f"Category:{year} films",
                         cmtype="page", cmnamespace=0, cmlimit=500, **continuation)
        yield from response["query"]["categorymembers"]
        continuation = response.get("continue")
        if not continuation:
            break


def text(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value))).split())


def film_record(page, year, today):
    revision = (page.get("revisions") or [{}])[0]
    lead = revision.get("slots", {}).get("main", {}).get("content", "")
    synopsis = text(page.get("extract", "").split("\n", 1)[0])
    if len(synopsis) < 70:
        return None
    markup = mwparserfromhell.parse(lead)
    box = next((item for item in markup.filter_templates()
                if item.name.matches("Infobox film")), None)
    if box is None:
        return None

    def field(*names):
        return next((box.get(name).value for name in names if box.has(name, ignore_empty=True)),
                    mwparserfromhell.parse(""))

    release = field("released", "release_date")
    dates = []
    for template in release.filter_templates():
        if not template.name.matches(("Film date", "Release date", "Start date")):
            continue
        parts = [str(param.value).strip() for param in template.params
                 if str(param.name).strip().isdigit()]
        for index, part in enumerate(parts):
            if not re.fullmatch(r"20\d{2}", part):
                continue
            month, day = (parts[index + 1:index + 3] + ["1", "1"])[:2]
            try:
                dates.append(date(int(part), int(month) if month.isdecimal() else 1,
                                  int(day) if day.isdecimal() else 1))
            except ValueError:
                continue
    # Hold listings with known future dates, and current-year pages still described as upcoming.
    if (dates and min(dates) > today) or re.search(r"\bis an? upcoming\b", synopsis, re.I):
        return None
    if dates:
        year = min(dates).year
    title = re.sub(r"\s+\((?:\d{4}\s+)?(?:[^()]*(?:film|short))\)$", "", page["title"], flags=re.I)
    title = text(field("name").strip_code()) or title
    runtime = re.match(r"\s*(\d{2,3})\s*(?:minutes?|mins?\b)", field("runtime").strip_code(), re.I)
    director = field("director")
    directors = [text(link.text or link.title) for link in director.filter_wikilinks()]
    if not directors:
        directors = [text(director.strip_code())]
    directors = [name for name in dict.fromkeys(directors) if 2 < len(name) < 90]
    description = re.search(r"\bis\s+(?:an?\s+|the\s+)?([^.!?]{0,130}?)\b(?:film|movie)\b", synopsis, re.I)
    genre_text = description[1].lower() if description else ""
    genres = [name for name, pattern in GENRES.items() if re.search(rf"\b(?:{pattern})", genre_text)]
    return {
        "id": f"wiki-{page['pageid']}", "title": title, "year": year, "genres": genres,
        "runtime": int(runtime[1]) if runtime else None, "synopsis": synopsis[:1600],
        "directors": directors, "keywords": [], "revenue": 0, "source": SOURCE,
        "sourceUrl": f"https://en.wikipedia.org/?curid={page['pageid']}",
    }


def artwork(files):
    """Validate reusable artwork and retain the credit with each thumbnail."""
    covers = {}
    for batch in batches(sorted(set(files.values())), 10):
        response = query(titles="|".join(f"File:{name}" for name in batch), prop="imageinfo",
                         iiprop="url|extmetadata", iiurlwidth=250,
                         iiextmetadatafilter="LicenseShortName|Artist|Attribution|Credit")
        result = response["query"]
        by_title = {page["title"]: page for page in result.get("pages", [])}
        normalized = {item["from"]: item["to"] for item in result.get("normalized", [])}
        for name in batch:
            title = f"File:{name}"
            page = by_title.get(normalized.get(title, title), {})
            if page.get("imagerepository") != "shared":
                continue
            info = page["imageinfo"][0]
            metadata = info.get("extmetadata", {})
            license_name = metadata.get("LicenseShortName", {}).get("value", "")
            if not re.fullmatch(r"Public domain|CC0(?: 1\.0)?|CC BY(?:-SA)? [1-4]\.\d",
                                license_name, re.I):
                continue
            credit = next((text(metadata.get(field, {}).get("value", ""))
                           for field in ("Attribution", "Artist", "Credit")
                           if text(metadata.get(field, {}).get("value", ""))), "")
            if not credit and license_name.upper().startswith("CC BY"):
                continue
            url = info.get("thumburl", "").split("?", 1)[0]
            source_url = info["descriptionurl"]
            if urlsplit(url).hostname not in {"upload.wikimedia.org", "thumb.wikimedia.org"} or urlsplit(source_url).hostname != "commons.wikimedia.org":
                continue
            covers[name] = {"url": url, "sourceUrl": source_url,
                            "credit": credit[:250], "license": license_name}
    return {movie_id: covers[name] for movie_id, name in files.items() if name in covers}


def refresh(folder, model_dir, backfill_artwork):
    today = datetime.now(timezone.utc).date()
    catalog_path = folder / "catalogue.json"
    vectors_path = folder / "embeddings.f32"
    catalog = json.loads(catalog_path.read_text())
    movies = catalog["movies"]
    vectors = np.fromfile(vectors_path, dtype="<f4").reshape(-1, 384)
    if catalog["revision"] != REVISION or len(vectors) != len(movies):
        raise ValueError("The source catalogue and pinned model must match")
    ids = {movie["id"] for movie in movies}
    titles = {(key(movie["title"]), movie["year"]) for movie in movies}
    files = {}
    added = []
    for year in range(FIRST_YEAR, today.year + 1):
        pending = [str(page["pageid"]) for page in yearly_pages(year)
                   if f"wiki-{page['pageid']}" not in ids]
        before = len(added)
        for batch in batches(pending):
            response = query(pageids="|".join(batch), prop="extracts|revisions|pageimages",
                             exintro=1, explaintext=1, exlimit=BATCH_SIZE,
                             rvsection=0, rvprop="content", rvslots="main",
                             pilicense="free", piprop="name", pilimit=BATCH_SIZE)
            for page in response["query"]["pages"]:
                film = film_record(page, year, today)
                if not film:
                    continue
                title_year = key(film["title"]), film["year"]
                if film["id"] in ids or (title_year[0] and title_year in titles):
                    continue
                added.append(film)
                ids.add(film["id"])
                titles.add(title_year)
                if filename := page.get("pageimage"):
                    files[film["id"]] = filename
        print(f"{year}: {len(added) - before} new films", flush=True)

    if backfill_artwork:
        for batch in batches([movie["id"][5:] for movie in movies
                              if movie["id"].startswith("wiki-") and not movie.get("artwork")], 50):
            response = query(pageids="|".join(batch), prop="pageimages", pilimit=len(batch),
                             pilicense="free", piprop="name")
            for page in response["query"]["pages"]:
                if filename := page.get("pageimage"):
                    files[f"wiki-{page['pageid']}"] = filename

    covers = artwork(files)
    movies.extend(added)
    for movie in movies:
        if movie["id"] in covers:
            movie["artwork"] = covers[movie["id"]]
    if added:
        vectors = np.concatenate([vectors, encode(added, model_dir)])
        centered = vectors - vectors.mean(axis=0)
        _, axes = np.linalg.eigh(centered.T @ centered)
        points = centered @ axes[:, -3:]
        lower, upper = np.quantile(points, [.01, .99], axis=0)
        projected = 2 * np.clip((points - lower) / (upper - lower), 0, 1) - 1
        for movie, point in zip(movies, projected):
            movie["projection"] = [round(float(value), 5) for value in point]
        vectors.astype("<f4").tofile(vectors_path)
    catalog.update(count=len(movies), refreshedAt=today.isoformat(),
                   refreshCount=sum(movie["source"] == SOURCE for movie in movies))
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=True, separators=(",", ":")))
    print(f"{len(movies)} total films, {sum('artwork' in movie for movie in movies)} with artwork", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "web/movies/data")
    parser.add_argument("--model-dir", type=Path, default=Path("/tmp/typeandsee-movie-encoder"))
    parser.add_argument("--backfill-artwork", action="store_true")
    args = parser.parse_args()
    refresh(args.data_dir, args.model_dir, args.backfill_artwork)


if __name__ == "__main__":
    main()
