import requests
import geocoder
import json
import re
from pathlib import Path
from time import sleep
from acdh_id_reconciler import (
    geonames_to_gnd,
    geonames_to_wikidata,
    gnd_to_wikidata_custom,
)
from acdh_id_reconciler.utils import normalize_wikidata_id
from AcdhArcheAssets.uri_norm_rules import get_normalized_uri, get_norm_id
from acdh_obj2xml_pyutils import ObjectToXml

from config import BASEROW_URL, BASEROW_TOKEN, br_client

LOBID_GND_URL = "https://lobid.org/gnd/{}.json"
WIKIDATA_API_URL = "https://www.wikidata.org/w/api.php"
TITLES_USER_AGENT = "hsl-entities (https://github.com/Hanslick-Online/hsl-entities)"
PMB_API_URL = "https://pmb.acdh.oeaw.ac.at/apis/api/entities/{}/{}/"
PERSON_DATES_CACHE = Path("json_dumps/person_dates_cache.json")


def _load_table_rows(br_table_id, attempts=3):
    for attempt in range(attempts):
        try:
            return list(br_client.yield_rows(br_table_id=br_table_id))
        except requests.exceptions.RequestException:
            if attempt == attempts - 1:
                raise
            delay = 2**attempt
            print(f"Failed to load Baserow table {br_table_id}. Retrying in {delay}s.")
            sleep(delay)


def enrich_data(br_table_id, uri, field_name_input, field_name_update):
    table = _load_table_rows(br_table_id)
    br_rows_url = f"{BASEROW_URL}database/rows/table/{br_table_id}/"
    v_wd = 0
    v_geo = 0
    v_pmb = 0
    v_oebl = 0
    v_oeml = 0
    for x in table:
        update = {}
        if uri == "gnd":
            if len(x[field_name_input["gnd"]]) > 0:
                norm_id = get_normalized_uri(x[field_name_input["gnd"]])
                print(norm_id)
                try:
                    # custom = oeml
                    wd = gnd_to_wikidata_custom(norm_id, "P8432")
                    wd_id = wd["wikidata"]
                    update[field_name_update["wikidata"]] = wd_id
                    v_wd += 1
                    print(f"gnd id matched with wikidata: {wd_id}")
                    if len(wd["custom"]) > 0:
                        oeml = f'https://www.musiklexikon.ac.at/ml/musik_{wd["custom"]}.xml'
                        update[field_name_update["oeml"]] = oeml
                        v_oeml += 1
                        print(f"gnd id matched with oeml: {oeml}")
                except Exception as err:
                    print(err)
                    print(f"no match for {norm_id} found.")
                try:
                    # custom = oebl
                    wd = gnd_to_wikidata_custom(norm_id, "P6194")
                    if len(wd["custom"]) > 0:
                        oebl = f'https://www.biographien.ac.at/oebl/oebl_{wd["custom"]}.xml'
                        update[field_name_update["oebl"]] = oebl
                        v_oebl += 1
                        print(f"gnd id matched with oebl: {oebl}")
                except Exception as err:
                    print(err)
                    print(f"no oebl match for {norm_id} found.")
                try:
                    wd = gnd_to_wikidata_custom(norm_id, "P12483")
                    if len(wd["custom"]) > 0:
                        pmb = wd["custom"]
                        update[field_name_update["pmb"]] = (
                            f"https://pmb.acdh.oeaw.ac.at/entity/{pmb}"
                        )
                        v_pmb += 1
                        print(
                            f"gnd id matched with pmb: https://pmb.acdh.oeaw.ac.at/entity/{pmb}"
                        )
                except Exception as err:
                    print(err)
                    print(f"no pmb match for {norm_id} found.")
        if uri == "geonames":
            if (
                len(x[field_name_input["geonames"]])
                and len(x[field_name_input["wikidata"]]) == 0
            ):
                norm_id = get_normalized_uri(x[field_name_input["geonames"]])
                print(norm_id)
                update[field_name_update["geonames"]] = norm_id
                try:
                    geo = geonames_to_gnd(norm_id)
                    gnd = geo["gnd"]
                    update[field_name_update["gnd"]] = f"https://d-nb.info/gnd/{gnd}"
                    wd = geo["wikidata"]
                    update[field_name_update["wikidata"]] = wd
                    v_geo += 1
                    print(f"geonames id matched with gnd: {gnd} and wikidata: {wd}")
                except Exception:
                    try:
                        wd = geonames_to_wikidata(norm_id)
                        wd = wd["wikidata"]
                        update[field_name_update["wikidata"]] = wd
                    except Exception:
                        print(f"no wikidata match for {norm_id} found.")
                    print(f"no gnd match for {norm_id} found.")
        if update:
            row_id = x["id"]
            url = f"{br_rows_url}{row_id}/?user_field_names=true"
            try:
                requests.patch(
                    url,
                    headers={
                        "Authorization": f"Token {BASEROW_TOKEN}",
                        "Content-Type": "application/json",
                    },
                    json=update,
                )
                print(f"{url} : updated")
            except Exception as err:
                print(err)
        sleep(0.25)
    print(
        f"{v_wd} wikidata uri and {v_geo} geonames uri of {len(table)} table rows matched"
    )


def geonames_to_location(br_table_id, user, field_name_input, field_name_update):
    table = [x for x in br_client.yield_rows(br_table_id=br_table_id)]
    br_rows_url = f"{BASEROW_URL}database/rows/table/{br_table_id}/"
    geo_u = 0
    for x in table:
        update = {}
        if len(x[field_name_input["geonames"]]) > 0 and x["updated"] is False:
            norm_id = get_normalized_uri(x[field_name_input["geonames"]])
            print(norm_id)
            geo_id = norm_id.split("/")[-2]
            try:
                g = geocoder.geonames(geo_id, method="details", key=user)
            except Exception as err:
                print(f"no match for {norm_id} found. Error {err}")
            if g:
                lat = g.lat
                lng = g.lng
                typ = g.class_description
                typ_c = g.feature_class
                ctry_c = g.country_code
                ctry = g.country
                if lat and lng:
                    update[field_name_update["coordinates"]] = f"{lat}, {lng}"
                if typ:
                    update[field_name_update["place_type"]] = typ
                if typ_c:
                    update[field_name_update["place_type_class"]] = typ_c
                if ctry:
                    update[field_name_update["country"]] = ctry
                if ctry_c:
                    update[field_name_update["country_code"]] = ctry_c
                print(f"geonames id {geo_id} found. Updating lat: {lat} and lng: {lng}")
                geo_u += 1
        if update:
            update["updated"] = True
            row_id = x["id"]
            url = f"{br_rows_url}{row_id}/?user_field_names=true"
            try:
                requests.patch(
                    url,
                    headers={
                        "Authorization": f"Token {BASEROW_TOKEN}",
                        "Content-Type": "application/json",
                    },
                    json=update,
                )
                print(f"{url} : updated")
            except Exception as err:
                print(err)
        sleep(0.25)
    print(f"{geo_u} geonames uri and of {len(table)} table rows matched")


def make_xml(input, fn, clmn, temp):
    with open(input, "rb") as f:
        file = json.load(f)
    arr = []
    for f in file:
        obj = file[f]
        try:
            any_id = obj[clmn]
            norm_id = get_normalized_uri(any_id)
            obj[clmn] = norm_id
        except KeyError as err:
            print(err)
        arr.append(obj)
    filename = fn
    template_file = f"templates/{temp}.xml"
    obj_cl = ObjectToXml(br_input=arr, filename=filename, template_path=template_file)
    tei = obj_cl.make_xml_single(save=True)
    print(f"{fn}.xml created")
    return tei


def _geojson_coordinates(value):
    try:
        latitude, longitude = (float(part.strip()) for part in value.split(","))
    except (AttributeError, ValueError):
        return None
    return [longitude, latitude]


def make_geojson(input, fn, clmn1, clmn2, clm3):
    geojson = {"type": "FeatureCollection", "features": []}
    with open(input, "rb") as f:
        file = json.load(f)
    for f in file:
        obj = file[f]
        try:
            loc = obj[clmn1]
        except KeyError as err:
            print(err)
            loc = False
        if loc:
            coords = _geojson_coordinates(loc)
            if coords is not None:
                feature_point = {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": coords},
                    "properties": {
                        "title": obj["ortsname"],
                        "id": obj["hsl_id"],
                        "country_code": obj["country_code"],
                    },
                }
                geojson["features"].append(feature_point)
        try:
            loc = obj[clmn2]
        except KeyError as err:
            print(err)
            loc = False
        if loc:
            coords = _geojson_coordinates(loc)
            if coords is not None:
                feature_point = {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": coords},
                    "properties": {
                        "title": obj["ortsname"],
                        "id": obj["hsl_id"],
                        "country_code": obj["country_code"],
                    },
                }
                geojson["features"].append(feature_point)
        try:
            loc = obj[clm3]
        except KeyError as err:
            print(err)
            loc = []
        if len(loc) > 0:
            nm = obj["ortsname"]
            o_id = obj["hsl_id"]
            for x in loc:
                coords = _geojson_coordinates(x["data"].get(clmn1))
                if coords:
                    feature_point = {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": coords},
                        "properties": {
                            "title": nm,
                            "id": o_id,
                            "title_plc": x["data"]["ortsname"],
                            "id_plc": x["data"]["hsl_id"],
                            "country_code": x["data"]["country_code"],
                        },
                    }
                    geojson["features"].append(feature_point)
                else:
                    coords = _geojson_coordinates(x["data"].get(clmn2))
                    if coords is not None:
                        feature_point = {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": coords},
                            "properties": {
                                "title": nm,
                                "id": o_id,
                                "title_plc": x["data"]["name"],
                                "id_plc": x["data"]["hsl_id"],
                                "country_code": x["data"]["country_code"],
                            },
                        }
                        geojson["features"].append(feature_point)
    with open(f"out/{fn}.geojson", "w") as f:
        json.dump(geojson, f)
    return geojson


def load_lockup(path, mapping):
    files = {}
    for x in mapping:
        ldn = mapping[x].split(".")[0]
        with open(f"{path}/{mapping[x]}", "rb") as fb:
            files[ldn] = json.load(fb)
    with open(f"{path}/test_{mapping[x]}", "w") as fb:
        json.dump(files, fb)
    return files


def load_base(fn):
    with open(fn, "rb") as fb:
        data = json.load(fb)
    return data


def denormalize_json(fn, path, mapping):
    save_and_open = f"{path}/{fn}.json"
    print(f"updating {save_and_open}")
    # load mapping file
    mpg = mapping
    # load lockup file to match with
    files = load_lockup(path, mpg)
    # load base json file for matching
    dta = load_base(save_and_open)
    for m in mpg:
        # if mapping key is found in base json
        for d in dta:
            if dta[d][m]:
                # get filename without ext
                ldn = mpg[m].split(".")[0]
                # get specific mapping from lockup file
                lockup = files[ldn]
                # iterate over mapping entity array
                for i in dta[d][m]:
                    i_id = i["id"]
                    # use id for lockup file
                    i_upt = lockup[str(i_id)]
                    # create normalized data
                    norm = {
                        n: i_upt[n]
                        for n in i_upt
                        if not isinstance(i_upt[n], list) and n != "id" and n != "order"
                    }
                    i["data"] = norm
                    i["data"]["filename"] = mpg[m]
    with open(save_and_open, "w") as w:
        json.dump(dta, w)
    print(f"finished update of {save_and_open} and save as {save_and_open}.")
    return dta


def _fetch_gnd_titles(gnd_id):
    """Fetch the preferred and variant titles of a GND record via lobid.org."""
    url = LOBID_GND_URL.format(gnd_id)
    try:
        r = requests.get(url, headers={"User-Agent": TITLES_USER_AGENT}, timeout=30)
        r.raise_for_status()
        record = r.json()
    except Exception as err:
        print(f"no GND record found for {gnd_id}: {err}")
        return None
    return {
        "preferred": record.get("preferredName", ""),
        "variants": record.get("variantName", []),
    }


def _fetch_wikidata_titles(qid):
    """Fetch the labels and aliases of a Wikidata item, keyed by language code."""
    params = {
        "action": "wbgetentities",
        "format": "json",
        "ids": qid,
        "props": "labels|aliases",
    }
    try:
        r = requests.get(
            WIKIDATA_API_URL,
            params=params,
            headers={"User-Agent": TITLES_USER_AGENT},
            timeout=30,
        )
        r.raise_for_status()
        entity = r.json().get("entities", {}).get(qid, {})
    except Exception as err:
        print(f"no Wikidata record found for {qid}: {err}")
        return None
    labels = {lang: v["value"] for lang, v in entity.get("labels", {}).items()}
    aliases = {
        lang: [a["value"] for a in values]
        for lang, values in entity.get("aliases", {}).items()
    }
    return {"labels": labels, "aliases": aliases}


def add_alternative_titles(
    input_path="json_dumps/Werke.json", output_path=None, sleep_seconds=0.2
):
    """
    Enrich a dump of the Werke table with alternative titles resolved from the
    GND and Wikidata URIs already present in the `gnd` and `wikidata` columns.

    Adds, to every work:
    - `titel_original`: the GND preferred name (the catalogued title in the
      work's original language).
    - `titel_de`: German labels/aliases found on Wikidata.
    - `titel_en`: English labels/aliases found on Wikidata.
    - `titel_sonstige`: remaining GND variant titles not already covered above.
    """
    output_path = output_path or input_path
    with open(input_path, "rb") as f:
        data = json.load(f)

    gnd_cache = {}
    wikidata_cache = {}
    enriched = 0

    for record in data.values():
        name = (record.get("name") or "").strip()
        gnd_url = (record.get("gnd") or "").strip()
        wikidata_url = (record.get("wikidata") or "").strip()

        gnd_info = None
        if gnd_url:
            gnd_id = get_norm_id(gnd_url)
            if gnd_id not in gnd_cache:
                gnd_cache[gnd_id] = _fetch_gnd_titles(gnd_id)
                sleep(sleep_seconds)
            gnd_info = gnd_cache[gnd_id]

        wikidata_info = None
        if wikidata_url:
            qid = normalize_wikidata_id(wikidata_url)
            if qid not in wikidata_cache:
                wikidata_cache[qid] = _fetch_wikidata_titles(qid)
                sleep(sleep_seconds)
            wikidata_info = wikidata_cache[qid]

        # tracks titles already assigned to a field, to avoid duplicates across fields
        seen = {name.casefold()} if name else set()

        def _dedupe(values):
            result = []
            for value in values:
                value = (value or "").strip()
                key = value.casefold()
                if not value or key in seen:
                    continue
                seen.add(key)
                result.append(value)
            return result

        titel_original = ""
        if gnd_info:
            titel_original = "; ".join(_dedupe([gnd_info["preferred"]]))

        titel_de = ""
        titel_en = ""
        if wikidata_info:
            de_values = [wikidata_info["labels"].get("de", "")] + wikidata_info[
                "aliases"
            ].get("de", [])
            titel_de = "; ".join(_dedupe(de_values))
            en_values = [wikidata_info["labels"].get("en", "")] + wikidata_info[
                "aliases"
            ].get("en", [])
            titel_en = "; ".join(_dedupe(en_values))

        titel_sonstige = ""
        if gnd_info:
            titel_sonstige = "; ".join(_dedupe(gnd_info["variants"]))

        record["titel_original"] = titel_original
        record["titel_original_type"] = "alias"
        record["titel_de"] = titel_de
        record["titel_de_type"] = "alias"
        record["titel_en"] = titel_en
        record["titel_en_type"] = "alias"
        record["titel_sonstige"] = titel_sonstige
        record["titel_sonstige_type"] = "alias"

        if gnd_info or wikidata_info:
            enriched += 1

    with open(output_path, "w") as f:
        json.dump(data, f)
    print(
        f"{enriched} of {len(data)} works enriched with alternative titles. javed to {output_path}"
    )
    return data

def _load_person_dates_cache(path=PERSON_DATES_CACHE):
    """Load the person-date cache, creating it if necessary."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not path.exists():
        path.write_text("{}", encoding="utf-8")

    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _save_person_dates_cache(cache, path=PERSON_DATES_CACHE):
    """Save cache atomically."""
    path = Path(path)
    temp_path = path.with_suffix(".tmp")

    temp_path.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temp_path.replace(path)


def merge_person_dates(persons_path="json_dumps/Personen.json", cache_path=PERSON_DATES_CACHE):
    """Persist cached person dates where the person record has no value."""
    cache_path = Path(cache_path)
    if not cache_path.exists():
        print(f"Person date cache {cache_path} not found; skipping date merge.")
        return

    with open(persons_path, encoding="utf-8") as f:
        persons = json.load(f)
    with cache_path.open(encoding="utf-8") as f:
        cache = json.load(f)

    changed = False
    for person in persons.values():
        cached = cache.get(person.get("hsl_id"), {})
        for field in ("Geburtsdatum", "Todesdatum", "Lebensdaten"):
            if not person.get(field) and cached.get(field):
                person[field] = cached[field]
                changed = True

    if changed:
        with open(persons_path, "w", encoding="utf-8") as f:
            json.dump(persons, f)
    print(f"Merged cached person dates into {persons_path}.")


def _get_cached_person_dates(cache, source, identifier, fetcher):
    """Return cached dates or fetch and cache newly found dates."""
    identifier = str(identifier)
    source_cache = cache.setdefault(source, {})

    cached = source_cache.get(identifier, {})
    if any(cached.get(field) for field in ("Geburtsdatum", "Todesdatum")):
        print(f"{source}: cache hit for {identifier}")
        return cached

    print(f"{source}: fetching {identifier}")
    result = fetcher(identifier)

    # Do not cache failed lookups or empty results.
    if not result or not any(
        result.get(field) for field in ("Geburtsdatum", "Todesdatum")
    ):
        return {}

    # Persist only dates actually found.
    source_cache[identifier] = {
        field: result[field]
        for field in ("Geburtsdatum", "Todesdatum")
        if result.get(field)
    }
    _save_person_dates_cache(cache)

    return source_cache[identifier]


def _fetch_gnd_dates(gnd_id, attempts=3):
    """Fetch dates of birth and death from lobid GND."""
    url = LOBID_GND_URL.format(gnd_id)

    for attempt in range(attempts):
        try:
            r = requests.get(url, headers={"User-Agent": TITLES_USER_AGENT}, timeout=15)
            r.raise_for_status()
            record = r.json()

            return {
                "Geburtsdatum": _complete_iso_date(record.get("dateOfBirth")),
                "Todesdatum": _complete_iso_date(record.get("dateOfDeath")),
            }

        except requests.exceptions.HTTPError as err:
            status = err.response.status_code

            if status not in (429, 500, 502, 503, 504):
                print(f"GND lookup failed for {gnd_id}: {err}")
                return None

            print(
                f"GND server error ({status}) for {gnd_id}, "
                f"attempt {attempt + 1}/{attempts}"
            )

        except requests.exceptions.RequestException as err:
            print(
                f"GND connection error for {gnd_id}, "
                f"attempt {attempt + 1}/{attempts}: {err}"
            )

        except ValueError as err:
            print(f"Invalid GND JSON for {gnd_id}: {err}")
            return None

        if attempt < attempts - 1:
            sleep(2**attempt)

    print(f"GND unavailable for {gnd_id}. Trying fallback sources.")
    return None


def _complete_iso_date(value):
    """Return a complete YYYY-MM-DD date, otherwise None."""
    if not value:
        return None

    value = str(value).strip()

    try:
        from datetime import date

        parsed = date.fromisoformat(value)
        return parsed.isoformat()
    except ValueError:
        return None


def _candidate_year(value):
    """Return the 4-digit year of a value that is either a complete
    YYYY-MM-DD date or a bare YYYY year, otherwise None."""
    if not value:
        return None

    value = str(value).strip()

    if re.fullmatch(r"[0-9]{4}", value):
        return value

    date = _complete_iso_date(value)
    return date[:4] if date else None


def _fetch_wikidata_dates(qid):
    """Fetch complete dates of birth and death from Wikidata."""
    params = {
        "action": "wbgetentities",
        "format": "json",
        "ids": qid,
        "props": "claims",
    }

    try:
        r = requests.get(
            WIKIDATA_API_URL,
            params=params,
            headers={"User-Agent": TITLES_USER_AGENT},
            timeout=30,
        )
        r.raise_for_status()
        entity = r.json().get("entities", {}).get(qid, {})
    except Exception as err:
        print(f"Wikidata lookup failed for {qid}: {err}")
        return None

    result = {}

    properties = {"Geburtsdatum": "P569", "Todesdatum": "P570"}

    for field, prop in properties.items():
        claims = entity.get("claims", {}).get(prop, [])

        # Prefer preferred-rank statements; otherwise use normal rank.
        claims = sorted(
            claims,
            key=lambda claim: (
                claim.get("rank") != "preferred",
                claim.get("rank") == "deprecated",
            ),
        )

        for claim in claims:
            if claim.get("rank") == "deprecated":
                continue

            mainsnak = claim.get("mainsnak", {})
            datavalue = mainsnak.get("datavalue", {})

            if datavalue.get("type") != "time":
                continue

            date_value = datavalue["value"]

            # Only Gregorian dates with day precision.
            if date_value.get("precision") != 11:
                continue

            if not date_value.get("calendarmodel", "").endswith("Q1985727"):
                continue

            iso_date = _complete_iso_date(
                date_value.get("time", "").split("T")[0].lstrip("+")
            )

            if iso_date:
                result[field] = iso_date
                break

    return result


def _fetch_pmb_dates(pmb_id):
    """Fetch birth and death dates from a PMB person record."""
    url = PMB_API_URL.format("person", pmb_id)

    try:
        r = requests.get(url, headers={"User-Agent": TITLES_USER_AGENT}, timeout=30)
        r.raise_for_status()
        record = r.json()
    except Exception as err:
        print(f"PMB lookup failed for {pmb_id}: {err}")
        return None

    return {
        "Geburtsdatum": _complete_iso_date(record.get("start_date")),
        "Todesdatum": _complete_iso_date(record.get("end_date")),
    }


def _fetch_html(url, attempts=3):
    """Fetch a page's HTML, retrying transient errors."""
    for attempt in range(attempts):
        try:
            r = requests.get(url, headers={"User-Agent": TITLES_USER_AGENT}, timeout=30)
            r.raise_for_status()
            return r.text

        except requests.exceptions.HTTPError as err:
            status = err.response.status_code

            if status not in (429, 500, 502, 503, 504):
                print(f"Lookup failed for {url}: {err}")
                return None

            print(f"Server error ({status}) for {url}, attempt {attempt + 1}/{attempts}")

        except requests.exceptions.RequestException as err:
            print(f"Connection error for {url}, attempt {attempt + 1}/{attempts}: {err}")

        if attempt < attempts - 1:
            sleep(2**attempt)

    print(f"Unavailable: {url}.")
    return None


def _parse_oeml_dates(html):
    """Parse Geburtsdatum and Todesdatum from an OEML biography page."""
    if not html:
        return {}

    result = {}

    # OEML pages embed RDFa dates as hidden ISO-formatted spans.
    patterns = {
        "Geburtsdatum": r'property="schema:birthDate[^"]*"[^>]*>([^<]*)<',
        "Todesdatum": r'property="schema:deathDate[^"]*"[^>]*>([^<]*)<',
    }

    for field, pattern in patterns.items():
        match = re.search(pattern, html)
        if not match:
            continue

        # Some records contain a stray space, e.g. "1829 -11-16".
        raw = re.sub(r"\s+", "", match.group(1))
        date = _complete_iso_date(raw)

        if date:
            result[field] = date

    return result


def _fetch_oeml_dates(url):
    """Fetch birth and death dates from an OEML biography page."""
    if not url:
        return None

    html = _fetch_html(url)
    return _parse_oeml_dates(html) if html else None


# Matches German "d. m. yyyy" dates, e.g. "23. 2. 1865".
_OEBL_DATE_RE = re.compile(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})")


def _parse_oebl_dates(html):
    """Parse Geburtsdatum and Todesdatum from an OEBL biography page."""
    if not html:
        return {}

    # The lead sentence with birth/death info is the first "lemmatext" span.
    match = re.search(r'<span class="lemmatext">(.*?)</span>', html, re.DOTALL)
    if not match:
        return {}

    text = match.group(1)
    result = {}

    # Birth is marked by "Geb." or "*"; death by "gest." or "†".
    segments = {
        "Geburtsdatum": re.search(r"(?:Geb\.|\*)(.*?)(?=gest\.|†|$)", text, re.DOTALL),
        "Todesdatum": re.search(r"(?:gest\.|†)(.*?)(?=;|$)", text, re.DOTALL),
    }

    for field, segment in segments.items():
        if not segment:
            continue

        date_match = _OEBL_DATE_RE.search(segment.group(1))
        if not date_match:
            continue

        day, month, year = date_match.groups()
        date = _complete_iso_date(f"{year}-{int(month):02d}-{int(day):02d}")

        if date:
            result[field] = date

    return result


def _fetch_oebl_dates(url):
    """Fetch birth and death dates from an OEBL biography page."""
    if not url:
        return None

    html = _fetch_html(url)
    return _parse_oebl_dates(html) if html else None


# Hyphen, en dash, and em dash are all used as birth-death range separators.
_DASH_CHARS = "-\u2013\u2014"
_DASH_RE = f"[{_DASH_CHARS}]"
_DATE_LIKE_RE = re.compile(
    rf"[0-9]{{4}}|[0-9]{{1,2}}\s*[./{_DASH_CHARS}]\s*[0-9]{{1,2}}"
)


def _parse_lifespan(value):
    """Return birth and death years from a year range, or False for unknowns."""
    if not isinstance(value, str):
        return False, False

    match = re.fullmatch(rf"\s*([0-9]{{4}})\s*{_DASH_RE}\s*([0-9]{{4}})\s*", value)
    if match:
        return match.group(1), match.group(2)

    match = re.fullmatch(rf"\s*([0-9]{{4}})\s*{_DASH_RE}\s*(.*?)\s*", value)
    if match and not _DATE_LIKE_RE.search(match.group(2)):
        return match.group(1), False

    match = re.fullmatch(rf"\s*(.*?)\s*{_DASH_RE}\s*([0-9]{{4}})\s*", value)
    if match and not _DATE_LIKE_RE.search(match.group(1)):
        return False, match.group(2)

    return False, False


def fill_person_dates(br_table_id, overwrite=False, sleep_seconds=0.25):
    """
    Fill Geburtsdatum and Todesdatum in a Baserow person table.

    Cache entries are keyed by hsl_id and contain the two date fields
    (when resolved) plus a "Lebensdaten" field with the raw lebensdaten
    text, which is always recorded regardless of whether dates were
    resolved.

    Check each candidate date against its lebensdaten year. A field whose
    lebensdaten year is missing or unparseable (e.g. BCE lifespans) is left
    empty rather than filled from an unverifiable source. Existing Baserow
    dates are preserved unless overwrite=True.

    Lookup order: cache, OEML, OEBL, PMB, GND, Wikidata. Any unresolved
    field with a known lebensdaten year is filled with the bare YYYY year
    instead of a full ISO date.
    """
    cache = _load_person_dates_cache()
    table = _load_table_rows(br_table_id)
    br_rows_url = f"{BASEROW_URL}database/rows/table/{br_table_id}/"

    updated_rows = 0
    updated_birth = 0
    updated_death = 0

    for row in table:
        hsl_id = str(row["hsl_id"])
        birth = row.get("Geburtsdatum")
        death = row.get("Todesdatum")
        lebensdaten = row.get("lebensdaten")
        birth_year, death_year = _parse_lifespan(lebensdaten)
        years = {"Geburtsdatum": birth_year, "Todesdatum": death_year}

        cached = cache.get(hsl_id, {})

        # Neither field can ever be verified without a lebensdaten year,
        # so skip external lookups entirely rather than query them in vain.
        # The raw lebensdaten text is still cached for future reference.
        if not birth_year and not death_year:
            print(
                f"{hsl_id}: lebensdaten {lebensdaten!r} has no parseable "
                "year; leaving Geburtsdatum/Todesdatum empty."
            )
            cache_entry = {"Lebensdaten": lebensdaten}

            if cache_entry != cached:
                cache[hsl_id] = cache_entry
                _save_person_dates_cache(cache)

            continue

        dates = {"Geburtsdatum": None, "Todesdatum": None}

        def add_dates(candidates, source):
            for field in dates:
                # Without a lebensdaten year to validate against, a
                # candidate cannot be verified, so leave the field empty.
                if not years[field]:
                    continue
                candidate = candidates.get(field)
                if dates[field] or not candidate:
                    continue
                candidate_year = _candidate_year(candidate)
                if not candidate_year or candidate_year != years[field]:
                    print(
                        f"{source}: {field} {candidate} does not match "
                        f"lebensdaten year {years[field]} for {hsl_id}"
                    )
                    continue
                dates[field] = candidate

        add_dates(cached, "Cache")

        # Preserve existing Baserow values unless overwrite=True.
        if not overwrite:
            if birth:
                dates["Geburtsdatum"] = birth
            if death:
                dates["Todesdatum"] = death

        # 1. OEML: fetch only dates still missing.
        if not dates["Geburtsdatum"] or not dates["Todesdatum"]:
            oeml_url = row.get("oeml") or ""

            if oeml_url:
                try:
                    oeml_dates = _fetch_oeml_dates(oeml_url)

                    if oeml_dates:
                        add_dates(oeml_dates, "OEML")

                    sleep(sleep_seconds)

                except Exception as err:
                    print(f"OEML processing error: {err}")

        # 2. OEBL: fetch only dates still missing.
        if not dates["Geburtsdatum"] or not dates["Todesdatum"]:
            oebl_url = row.get("oebl") or ""

            if oebl_url:
                try:
                    oebl_dates = _fetch_oebl_dates(oebl_url)

                    if oebl_dates:
                        add_dates(oebl_dates, "OEBL")

                    sleep(sleep_seconds)

                except Exception as err:
                    print(f"OEBL processing error: {err}")

        # 3. PMB: fetch only dates still missing.
        if not dates["Geburtsdatum"] or not dates["Todesdatum"]:
            pmb_url = row.get("pmb") or ""

            if pmb_url:
                try:
                    pmb_id = get_norm_id(pmb_url)
                    pmb_dates = _fetch_pmb_dates(pmb_id)

                    if pmb_dates:
                        add_dates(pmb_dates, "PMB")

                    sleep(sleep_seconds)

                except Exception as err:
                    print(f"PMB processing error: {err}")

        # 4. GND: fetch only dates still missing.
        if not dates["Geburtsdatum"] or not dates["Todesdatum"]:
            gnd_url = row.get("gnd") or ""

            if gnd_url:
                try:
                    gnd_id = get_norm_id(gnd_url)
                    gnd_dates = _fetch_gnd_dates(gnd_id)

                    if gnd_dates:
                        add_dates(gnd_dates, "GND")

                    sleep(sleep_seconds)

                except Exception as err:
                    print(f"GND processing error: {err}")

        # 5. Wikidata: fetch only dates still missing.
        if not dates["Geburtsdatum"] or not dates["Todesdatum"]:
            wikidata_url = row.get("wikidata") or ""

            if wikidata_url:
                try:
                    qid = normalize_wikidata_id(wikidata_url)
                    wd_dates = _fetch_wikidata_dates(qid)

                    if wd_dates:
                        add_dates(wd_dates, "Wikidata")

                    sleep(sleep_seconds)

                except Exception as err:
                    print(f"Wikidata processing error: {err}")

        # 6. Use known lebensdaten years for fields not resolved elsewhere.
        for field in dates:
            if not dates[field] and years[field]:
                dates[field] = years[field]

        # Save resolved dates under hsl_id, regardless of their source.
        # The raw lebensdaten text is always cached alongside them.
        cache_entry = {
            field: dates[field]
            for field in ("Geburtsdatum", "Todesdatum")
            if dates.get(field)
        }
        cache_entry["Lebensdaten"] = lebensdaten

        if cache_entry != cached:
            cache[hsl_id] = cache_entry
            _save_person_dates_cache(cache)

        # Update only previously empty fields, unless overwrite=True.
        update = {}

        if dates["Geburtsdatum"] and (overwrite or not birth):
            update["Geburtsdatum"] = dates["Geburtsdatum"]

        if dates["Todesdatum"] and (overwrite or not death):
            update["Todesdatum"] = dates["Todesdatum"]

        if not update:
            continue

        row_id = row["id"]
        url = f"{br_rows_url}{row_id}/?user_field_names=true"

        try:
            response = requests.patch(
                url,
                headers={
                    "Authorization": f"Token {BASEROW_TOKEN}",
                    "Content-Type": "application/json",
                },
                json=update,
                timeout=30,
            )
            response.raise_for_status()

            updated_rows += 1
            updated_birth += "Geburtsdatum" in update
            updated_death += "Todesdatum" in update

            print(f"Row {row_id} (hsl_id {hsl_id}): {update}")

        except Exception as err:
            print(f"Failed to update row {row_id}: {err}")

        sleep(sleep_seconds)

    print(
        f"Finished: {updated_rows} rows updated, "
        f"{updated_birth} birth dates and "
        f"{updated_death} death dates."
    )
