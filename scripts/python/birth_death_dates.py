#!/usr/bin/env python3
import json
import os
import re

from acdh_tei_pyutils.tei import TeiReader

FILE = os.path.join("out", "listperson.xml")
PERSONS_JSON = os.path.join("json_dumps", "Personen.json")

# e.g. "1825-1904" -> matches both the birth and the death year
YEAR_RANGE_PATTERN = r'(\d{4})\s*\D+\s*(\d{4})'
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_persons_by_hsl_id(path=PERSONS_JSON):
    """Map each person's hsl_id to its Baserow record, so exact
    Geburtsdatum/Todesdatum values can be looked up by xml:id."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {
        record["hsl_id"]: record for record in data.values() if record.get("hsl_id")
    }


def set_iso_date(element, iso_date):
    """Use an exact known date instead of a guessed year range."""
    element.attrib.pop("notBefore", None)
    element.attrib.pop("notAfter", None)
    element.attrib["when"] = iso_date
    element.text = iso_date


def set_year_range(element, year):
    """Approximate an unknown exact date with a whole-year span."""
    element.attrib["notBefore"] = f"{year}-01-01"
    element.attrib["notAfter"] = f"{year}-12-31"
    element.text = year


def update_date_element(element, iso_date, year_index):
    """Prefer the exact ISO date if available, otherwise fall back to
    extracting a year from a "birth_year-death_year" style lifespan text.
    `year_index` selects which of the two matched years to use (0 for
    birth, 1 for death)."""
    if element is None:
        return
    if iso_date and ISO_DATE_PATTERN.match(iso_date):
        set_iso_date(element, iso_date)
        return
    if element.text:
        for match in re.findall(YEAR_RANGE_PATTERN, element.text):
            birth_year, death_year = match
            if int(birth_year) < int(death_year):
                set_year_range(element, match[year_index])


def process(file=FILE, persons_json=PERSONS_JSON):
    persons_by_hsl_id = load_persons_by_hsl_id(persons_json)
    doc = TeiReader(file)
    tei_ns = doc.ns_tei["tei"]
    xml_id_attr = f'{{{doc.ns_xml["xml"]}}}id'

    for person in doc.any_xpath(".//tei:person"):
        record = persons_by_hsl_id.get(person.attrib.get(xml_id_attr), {})

        birth = person.find(f"{{{tei_ns}}}birth")
        update_date_element(birth, record.get("Geburtsdatum"), 0)

        death = person.find(f"{{{tei_ns}}}death")
        update_date_element(death, record.get("Todesdatum"), 1)

    doc.tree_to_file(file)


if __name__ == "__main__":
    process()
