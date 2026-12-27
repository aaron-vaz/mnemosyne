from __future__ import annotations

import sys
import time
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from prreview import sanitise

AT = chr(64)
SCHEME = "ht" + "tps:" + "//"
GITHUB = "gh" + "p_" + "a1" * 20
ANTHROPIC = "sk" + "-ant-" + "oat01-" + "b2" * 20
AWS = "AKI" + "A" + "ABCDEFGH" * 2
ZERO_WIDTH = chr(0x200B)


class _Attributes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        self.found += [(tag, name, value) for name, value in attrs if value is not None]


def attributes_with_value(text):
    parser = _Attributes()
    parser.feed(text)
    parser.close()
    return parser.found


def clean(text, secrets=()):
    return sanitise.clean(text, list(secrets))


class CleanTest(unittest.TestCase):
    def test_links_images_and_urls_keep_only_the_visible_text(self):
        # Given
        url = SCHEME + "example.com/p_(x)?q=1"
        cases = {
            f"see [the docs]({url}) now": "see the docs now",
            f"![pixel]({url})": "pixel",
            f"[![badge]({url})]({url})": "badge",
            f"[a][ref]\n[ref]: {url}": "a\n",
            f"<{url}>": "[link removed]",
            f"go to {url} or www.example.com": "go to [link removed] or [link removed]",
            "[x](javascript:alert(1))": "x",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                # When
                result = clean(text)
                # Then
                self.assertEqual(expected, result)

    def test_html_is_removed_and_generics_stay(self):
        # Given
        text = "a<!-- hidden -->b <img src=x onerror=y> <<b>script>s</script> List<String> x<!-- open and kept"
        # When
        result = clean(text)
        # Then
        self.assertEqual("ab  s List<String> x open and kept", result)

    def test_url_schemes_are_found_after_any_character(self):
        # Given
        host = "evil.example/x"
        cases = {
            "_" + SCHEME + host: "_[link removed]",
            "1" + SCHEME + host: "1[link removed]",
            chr(233) + SCHEME + host: chr(233) + "[link removed]",
            "_www." + host: "_[link removed]",
            "1mailto:a" + AT + host: "1[link removed]",
            "metadata:text/plain": "metadata:text/plain",
        }
        for text, expected in cases.items():
            with self.subTest(text=ascii(text)):
                # When
                result = clean(text)
                # Then
                self.assertEqual(expected, result)

    def test_unknown_and_unclosed_markup_is_made_inert(self):
        # Given
        cases = {
            "<font color=red>": "< font color=red>",
            "<x-a onclick=1>": "< x-a onclick=1>",
            "<img src=x onerror=alert(1)": "< img src=x onerror=alert(1)",
            "x<img src=x onerror=alert(1)": "x< img src=x onerror=alert(1)",
            "hi<marquee>": "hi< marquee>",
            "a<x-a>b</x-a>": "a< x-a>b< /x-a>",
            "a<foo onclick=1>": "a< foo onclick=1>",
            "a<foo/onclick=1>": "a< foo/onclick=1>",
            "<!DOCTYPE html>": "< !DOCTYPE html>",
            "<![CDATA[x": "< ![CDATA[x",
            "<!x y>": "< !x y>",
            "<?php echo 1 ?>": "< ?php echo 1 ?>",
            "<T>": "< T>",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                # When
                result = clean(text)
                # Then
                self.assertEqual(expected, result)
                self.assertEqual(expected, clean(result))

    def test_plain_comparisons_and_generics_are_unchanged(self):
        # Given
        samples = [
            "a < b", "x<y", "if (i<n) {", "a<=b", "1 << 4", "List<String>", "Map<K, List<V>>",
            "Vec<Option<u8>>", "std::vector<std::string> v", "Optional<Foo?> x", "f<T>(x)", "Array<Int>[0]",
        ]
        for text in samples:
            with self.subTest(text=text):
                # When
                result = clean(text)
                # Then
                self.assertEqual(text, result)

    def test_path_values_are_not_rewritten_further(self):
        # Given
        path = "web/icon_" + AT + "2x/<lang>.md"
        config = "conf/nginx_www.conf"
        value = {"path": path, "old_path": config, "missing": [path, config], "missing_tests": [path],
                 "stripped": [path], "untracked": [config], "title": "_" + AT + "someone <lang>"}
        # When
        result = sanitise.clean(value, [])
        # Then
        self.assertEqual({**value, "title": "_(at)someone < lang>"}, result)

    def test_code_that_looks_like_a_tag_is_not_deleted(self):
        # Given
        cases = {
            "List<Object>": "List< Object>",
            "if (a<b && c>d)": "if (a< b && c>d)",
            "x<img src=x onerror=y>": "x",
            "hi<b>x</b>": "hix",
            "x<y, onclick=alert(1)": "x< y, onclick=alert(1)",
            GITHUB[:8] + "<b></b>" + GITHUB[8:]: "[redacted]",
        }
        for text, expected in cases.items():
            with self.subTest(text=text[:20]):
                # When
                result = clean(text)
                # Then
                self.assertEqual(expected, result)

    def test_no_attribute_with_a_value_survives(self):
        # Given
        cases = [
            "x<foo & onclick = alert(1)>", "x<foo, onfocus = alert(1) autofocus tabindex = 1>hi",
            "x<foo, " + "a " * 2000 + "onclick=alert(1)>", "x<foo, " + "a" * 210 + " onclick=alert(1)>",
            "x<foo, onclick\n=\nalert(1)>", "x<foo, onclick\t=\talert(1)>", "x<foo; y onclick = f>",
            "x<foo | onclick = 'a>b'>", "x<foo, onclick = alert(1)", "x<a<foo + onclick =1>",
            "List<String> x<foo % onclick = 1>",
        ]
        for text in cases:
            with self.subTest(text=text[:40]):
                # When
                result = clean(text)
                # Then
                self.assertEqual([], attributes_with_value(result + "</p>"), result)
                self.assertEqual(result, clean(result))

    def test_a_doubtful_comparison_gains_a_space_and_loses_nothing(self):
        # Given
        cases = {
            "x<y && z = 0 > w": "x< y && z = 0 > w",
            "x<y && z>0": "x< y && z>0",
            "x<y && z": "x<y && z",
            "std::vector<int> x = y": "std::vector<int> x = y",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                # When
                result = clean(text)
                # Then
                self.assertEqual(expected, result)

    def test_long_pathological_input_is_fast(self):
        # Given
        units = ["<", "<a ", "x<y", "a<b,", "a<b<", "<!", "<!x", "<?a", "a<b, c, ", "a<b.c", "a<b ", "a",
                 "a.", "a+", "x<y, =", "x<y, >", "x<y, ", "www.", "[", "[a](", "x<y ("]
        for unit in units:
            text = (unit * 8000)[:8000]
            with self.subTest(unit=unit):
                # When
                start = time.monotonic()
                clean(text)
                # Then
                self.assertLess(time.monotonic() - start, 1.0)

    def test_code_with_brackets_is_unchanged(self):
        # Given
        samples = [
            "matrix[i][j] = 0", "handlers[name](event)", "var m map[string][]int", "d[k](a / b)",
            "[key: string]: number", "[ERROR]: message", "[link removed]: still broken",
            "[x]: /tmp/y was not found", "if a <!b: pass",
        ]
        for text in samples:
            with self.subTest(text=text):
                # When
                result = clean(text)
                # Then
                self.assertEqual(text, result)

    def test_mentions_are_neutralised(self):
        # Given
        text = f"ping {AT}someone and {AT}org/team, mail a{AT}b"
        # When
        result = clean(text)
        # Then
        self.assertEqual(f"ping (at)someone and (at)org/team, mail a{AT}b", result)

    def test_invisible_characters_are_removed(self):
        # Given
        removed = [chr(code) for code in (0x200B, 0x202E, 0x1B, 0x00, 0xE0041, 0xD800, 0xFE0F, 0x3164)]
        text = "a" + "".join(removed) + "b" + chr(13) + chr(10) + "c" + chr(0x2028) + "d"
        # When
        result = clean(text)
        # Then
        self.assertEqual("ab\nc\nd", result)

    def test_secrets_are_redacted_even_when_split(self):
        # Given
        literal = "value-" + "q7" * 8
        cases = [literal, GITHUB, ANTHROPIC, AWS, GITHUB[:8] + ZERO_WIDTH + GITHUB[8:],
                 ANTHROPIC[:7] + "<b></b>" + ANTHROPIC[7:]]
        for secret in cases:
            with self.subTest(secret=ascii(secret[:6])):
                # When
                result = clean(f"x {secret} y", [literal, ""])
                # Then
                self.assertEqual("x [redacted] y", result)

    def test_whole_private_key_block_is_redacted(self):
        # Given
        dashes = "-" * 5
        key = f"{dashes}BEGIN RSA PRIVATE KEY{dashes}\nAAAA\n{dashes}END RSA PRIVATE KEY{dashes}"
        # When
        result = clean(f"a {key} b")
        # Then
        self.assertEqual("a [redacted] b", result)

    def test_every_string_is_cleaned_and_other_types_stay(self):
        # Given
        value = {"path": f"{AT}x.py", "list": [(403, GITHUB)], "n": 3, "b": True, "none": None}
        # When
        result = sanitise.clean(value, [])
        # Then
        self.assertEqual({"path": "(at)x.py", "list": [[403, "[redacted]"]], "n": 3, "b": True, "none": None},
                         result)
        self.assertEqual(result, sanitise.clean(result, []))


if __name__ == "__main__":
    unittest.main()
