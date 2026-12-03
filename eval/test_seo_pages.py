"""Bounded directory pagination and crawlable metadata, without production DB/API calls."""
import json
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from unittest.mock import patch

from fastapi import HTTPException
from app import pages


ROWS = [{"content_id": i + 1, "title": f"합성 여행지 {i + 1}", "addr": "서울 종로구 예시로",
         "area_code": 1, "content_type": 12, "image_url": None, "lat": None, "lon": None,
         "event_start": None, "event_end": None} for i in range(50)]


class Parsed(HTMLParser):
    def __init__(self, source):
        super().__init__(); self.links = []; self.canonical = []; self.scripts = []; self.jsonld = False
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a": self.links.append(attrs.get("href"))
        if tag == "link" and attrs.get("rel") == "canonical": self.canonical.append(attrs.get("href"))
        if tag == "script": self.jsonld = attrs.get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script": self.jsonld = False

    def handle_data(self, data):
        if self.jsonld: self.scripts.append(json.loads(data))


class Conn:
    def __init__(self): self.queries = []; self.query = ""; self.params = {}
    def execute(self, query, params=None):
        self.query = query; self.params = params or {}; self.queries.append((query, params)); return self
    def fetchone(self): return {"n": len(ROWS)}
    def fetchall(self):
        if "GROUP BY" in self.query: return [{"area_code": 1, "n": len(ROWS)}]
        if "SELECT p.content_id FROM" in self.query: return [{"content_id": r["content_id"]} for r in ROWS]
        return ROWS[self.params["offset"]:self.params["offset"] + self.params["limit"]]


class SeoPageTests(unittest.TestCase):
    def render(self, number):
        conn = Conn()
        with patch.object(pages, "cached", side_effect=lambda _, build: build(conn)):
            source = pages.area_places("seoul", number).body.decode()
        return Parsed(source), source, conn

    def test_every_place_is_linked_once_across_stable_pages(self):
        visited = []
        for number, count in [(1, 24), (2, 24), (3, 2)]:
            parsed, source, conn = self.render(number)
            places = [u for u in parsed.links if u.startswith("/place/")]
            self.assertEqual(len(places), count)
            visited.extend(places)
            self.assertEqual(parsed.canonical, [f"{pages.SITE}/area/seoul/places/{number}"])
            listing = next(j for j in parsed.scripts if j["@type"] == "ItemList")
            self.assertEqual(listing["numberOfItems"], count)
            self.assertEqual([j["position"] for j in listing["itemListElement"]], list(range(1, count + 1)))
            if number > 1: self.assertIn('href="/area/seoul/places/1"', source)
            else: self.assertIn('aria-current="page">1</span>', source)
            if number < 3: self.assertIn(f'href="/area/seoul/places/{number + 1}" rel="next"', source)
            if number > 1: self.assertIn(f'href="/area/seoul/places/{number - 1}" rel="prev"', source)
            self.assertEqual(conn.queries[-1][1]["limit"], 24)
            self.assertEqual(conn.queries[-1][1]["offset"], (number - 1) * 24)
        self.assertEqual(visited, [f"/place/{r['content_id']}" for r in ROWS])

    def test_invalid_area_and_out_of_range_do_not_fetch_place_rows(self):
        for slug, number in [("unknown", 1), ("seoul", 0), ("seoul", -1), ("seoul", 999999999)]:
            conn = Conn()
            with patch.object(pages, "cached", side_effect=lambda _, build: build(conn)), self.assertRaises(HTTPException) as e:
                pages.area_places(slug, number)
            self.assertEqual(e.exception.status_code, 404)
            self.assertLessEqual(len(conn.queries), 1)

    def test_sitemap_uses_canonical_months_and_directory_entries(self):
        conn = Conn()
        with patch.object(pages, "cached", side_effect=lambda _, build: build(conn)):
            source = pages.sitemap().body.decode()
        root = ET.fromstring(source)
        urls = [el.text for el in root.findall('.//{http://www.sitemaps.org/schemas/sitemap/0.9}loc')]
        self.assertIn(f"{pages.SITE}/area/seoul/places/1", urls)
        self.assertIn(f"{pages.SITE}/trip", urls)
        self.assertNotIn(f"{pages.SITE}/festival", urls)
        self.assertNotIn(f"{pages.SITE}/lab", urls)
        self.assertEqual(len([u for u in urls if "/festival/" in u]), 3)
        self.assertEqual(len(urls), len(set(urls)))
        for sql, _ in conn.queries:
            self.assertIn(pages.INDEXABLE_PLACE_SQL, sql)
        self.assertIn("event_end >=", conn.queries[-1][0])

    def test_jsonld_cannot_close_script_and_shared_ad_loader_is_used(self):
        name = 'A&B </script><script>alert(1)</script>'
        source = pages.page(name, "합성 소개", "/test", "<h1>합성 페이지</h1>", jsonld=[{"@type": "Place", "name": name}])
        parsed = Parsed(source)
        self.assertEqual(parsed.scripts[0]["name"], name)
        self.assertIn('src="/adfit.js?v=20261203"', source)
        self.assertNotIn("alert(1)</script>", source)


if __name__ == "__main__": unittest.main()
