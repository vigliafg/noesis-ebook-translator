"""Text inside ``<a>`` links is translated, the link itself is preserved.

The engine reserves anchors so navigation targets and footnote references
survive translation. Reserving the whole element made the link text invisible
to the translator: a chapter title split as
``<a>1</a> <a>WHAT WAS REALITY?</a>`` stayed English, and so did every entry of
the printed table of contents. These tests pin the fix: prose link text is sent
to the engine wrapped in an opening/closing placeholder pair, while page
references and URLs are still kept verbatim.
"""
import os
import re
import tempfile
import unittest
import zipfile

from ebooklib import epub
from lxml import etree

from noesis_ebook_translator import book
from noesis_ebook_translator.engines.base import Base
from noesis_ebook_translator.lib.element import PageElement, create_xpath
from tests.fixtures import register_fake_engine


def build_link_epub(path: str) -> str:
    epub_book = epub.EpubBook()
    epub_book.set_identifier("noesis-links-1")
    epub_book.set_title("The Link Test")
    epub_book.set_language("en")

    chapter = epub.EpubHtml(
        title="Links", file_name="links.xhtml", lang="en")
    chapter.content = (
        "<html xmlns='http://www.w3.org/1999/xhtml'><head/><body>"
        "<h2><span><a href='index.xhtml#c1'>1</a></span> "
        "<span><a href='index.xhtml'>The Real Title</a></span></h2>"
        "<ol><li><a href='two.xhtml'>Chapter Two</a></li></ol>"
        "<p>See <a href='notes.xhtml#n1'>the note</a> and "
        "<a href='three.xhtml'>3</a> and "
        "<a href='https://example.com'>example.com</a>.</p>"
        "</body></html>")
    epub_book.add_item(chapter)
    epub_book.toc = (epub.Link("links.xhtml", "Links", "links"),)
    epub_book.add_item(epub.EpubNcx())
    epub_book.add_item(epub.EpubNav())
    epub_book.spine = ["nav", chapter]
    epub.write_epub(path, epub_book)
    return path


class TestLinkTranslation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from noesis_ebook_translator import appconfig
        from noesis_ebook_translator.lib.config import get_config

        register_fake_engine()
        appconfig.ensure_defaults()
        # The default reserves anchors; pin it so a developer config that
        # cleared ``reserve_rules`` cannot change what this test exercises.
        cls.config = get_config()
        cls.saved_reserve = cls.config.get("reserve_rules")
        cls.config.set("reserve_rules", ["a"])
        cls.config.commit()
        cls.tmp = tempfile.mkdtemp(prefix="noesis-links-")
        cls.epub = build_link_epub(os.path.join(cls.tmp, "links.epub"))
        cls.segments = book.collect_segments(
            cls.epub, engine="Fake", source_lang="English",
            target_lang="Italian")
        cls.output = book.translate_epub(
            cls.epub, os.path.join(cls.tmp, "out.epub"), engine="Fake",
            source_lang="English", target_lang="Italian",
            settings={"translation_position": "only", "cache_enabled": False})
        with zipfile.ZipFile(cls.output) as archive:
            name = [n for n in archive.namelist()
                    if n.endswith("links.xhtml")][0]
            cls.html = archive.read(name).decode("utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.config.set("reserve_rules", cls.saved_reserve)
        cls.config.commit()

    def segment_with(self, needle):
        for segment in self.segments:
            if needle in (segment.get("text") or ""):
                return segment["text"]
        self.fail(f"no segment contains {needle!r}")

    def test_title_link_text_is_part_of_the_segment(self):
        text = self.segment_with("The Real Title")
        self.assertIn("{{id_", text, "the link must be a placeholder pair")

    def test_printed_toc_entries_are_translated(self):
        # The printed contents page is a list of links only: the old code sent
        # a bare placeholder, so every entry stayed in the source language.
        text = self.segment_with("Chapter Two")
        self.assertIn("{{id_", text)

    def test_page_references_and_urls_stay_verbatim(self):
        # Page references and URLs are reserved whole: their text never goes
        # to the model, so it appears unchanged in the output.
        self.assertIn('<a href="three.xhtml">3</a>', self.html)
        self.assertIn(
            '<a href="https://example.com">example.com</a>', self.html)
        text = self.segment_with("the note")
        self.assertNotIn("example.com", text)
        self.assertEqual(text.count("{{id_"), 4,
                         "one pair for the prose link, two whole reserves")

    def test_output_keeps_links_and_is_well_formed(self):
        root = etree.fromstring(self.html.encode("utf-8"))
        assert root is not None
        self.assertIn('href="index.xhtml"', self.html)
        self.assertIn('href="notes.xhtml#n1"', self.html)
        self.assertIn('href="https://example.com"', self.html)
        self.assertIn("IT&lt;", self.html)
        # The wrapper tags are balanced around the translated text.
        self.assertRegex(
            self.html,
            r'<a href="index\.xhtml">The Real Title</a>')

    def test_prompt_asks_to_keep_link_placeholders(self):
        from noesis_ebook_translator.engines.openai import ChatgptTranslate

        saved = dict(ChatgptTranslate.config)
        try:
            ChatgptTranslate.set_config({"api_keys": ["k"], "model": "m"})
            translator = ChatgptTranslate()
            translator.set_source_lang("English")
            translator.set_target_lang("Italian")
            self.assertIn("placeholder", translator.get_prompt().lower())
        finally:
            ChatgptTranslate.set_config(saved)

    def test_reference_detection(self):
        self.assertTrue(PageElement._is_link_reference("1"))
        self.assertTrue(PageElement._is_link_reference("p. ix"))
        self.assertTrue(PageElement._is_link_reference("12–14"))
        self.assertFalse(PageElement._is_link_reference("civil"))
        self.assertFalse(PageElement._is_link_reference("The Real Title"))

    def test_a_lost_placeholder_pair_keeps_the_original(self):
        html = (
            "<h2><span><a href='x.html'>A Title</a></span></h2>")
        element = PageElement(etree.fromstring(html))
        element.set_placeholder(Base.placeholder)
        element.set_reserve_pattern(create_xpath(("a",)))
        content = element.get_content()
        self.assertEqual(content, element.get_content(),
                         "placeholder ids must be stable between calls")
        # The model dropped the closing marker: no translation is applied.
        self.assertIsNone(
            element._restore_reserve_elements(
                "{{id_00000}}Titolo tradotto"))
        # Both markers gone: the link would be lost, keep the original.
        self.assertIsNone(
            element._restore_reserve_elements("Titolo tradotto"))
        # Both markers intact: the link is rebuilt around the text.
        restored = element._restore_reserve_elements(
            "{{id_00000}}Titolo tradotto{{id_00001}}")
        self.assertEqual(
            restored, '<a href="x.html">Titolo tradotto</a>')


if __name__ == "__main__":
    unittest.main()
