"""i18n: LocaleMiddleware auto-detection, the setlang cookie, and catalogs."""

from pathlib import Path
from typing import ClassVar

from django.conf import settings
from django.test import TestCase
from django.urls import reverse


class LocaleSettingsTests(TestCase):
    def test_locale_middleware_between_session_and_common(self) -> None:
        mw = settings.MIDDLEWARE
        self.assertIn("django.middleware.locale.LocaleMiddleware", mw)
        self.assertLess(
            mw.index("django.contrib.sessions.middleware.SessionMiddleware"),
            mw.index("django.middleware.locale.LocaleMiddleware"),
        )
        self.assertLess(
            mw.index("django.middleware.locale.LocaleMiddleware"),
            mw.index("django.middleware.common.CommonMiddleware"),
        )

    def test_supported_languages(self) -> None:
        codes = [code for code, _name in settings.LANGUAGES]
        for code in ("en", "it", "fr", "de", "es"):
            self.assertIn(code, codes)

    def test_locale_paths_point_at_project_locale_dir(self) -> None:
        self.assertTrue(any(str(p).endswith("locale") for p in settings.LOCALE_PATHS))


class LanguageDetectionTests(TestCase):
    def test_accept_language_header_selects_language(self) -> None:
        cases = {
            "it": "it",
            "it-IT,it;q=0.9,en;q=0.8": "it",
            "fr-CA,fr;q=0.9": "fr",
            "de-DE,de;q=0.9,en;q=0.5": "de",
            "es-ES,es;q=0.8": "es",
        }
        for header, expected in cases.items():
            with self.subTest(header=header):
                response = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE=header)
                self.assertEqual(response["Content-Language"], expected)

    def test_unsupported_language_falls_back_to_default(self) -> None:
        response = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE="ja,ko;q=0.8")
        self.assertEqual(response["Content-Language"], settings.LANGUAGE_CODE)

    def test_language_cookie_wins_over_accept_language(self) -> None:
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "de"
        response = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE="it")
        self.assertEqual(response["Content-Language"], "de")

    def test_setlang_post_sets_cookie_and_it_sticks(self) -> None:
        response = self.client.post("/i18n/setlang/", {"language": "it", "next": reverse("login")})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.cookies[settings.LANGUAGE_COOKIE_NAME].value, "it")
        response = self.client.get(reverse("login"))
        self.assertEqual(response["Content-Language"], "it")

    def test_setlang_rejects_unknown_language(self) -> None:
        response = self.client.post("/i18n/setlang/", {"language": "xx", "next": reverse("login")})
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, response.cookies)


class TranslationContentTests(TestCase):
    """The login page must render translated strings per detected language."""

    CASES: ClassVar[dict[str, str]] = {
        "en": "Log in",
        "it": "Accedi",
        "fr": "Connexion",
        "de": "Anmelden",
        "es": "Iniciar sesión",
    }

    def test_login_page_is_translated(self) -> None:
        for lang, needle in self.CASES.items():
            with self.subTest(lang=lang):
                response = self.client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE=lang)
                self.assertEqual(response["Content-Language"], lang)
                self.assertContains(response, needle)

    def test_landing_page_is_translated(self) -> None:
        needles = {
            "en": "Paste a job posting",
            "it": "Incolla un annuncio di lavoro",
            "fr": "Collez une offre d'emploi",
            "de": " Stellenanzeige einfügen",
            "es": "Pega una oferta de trabajo",
        }
        for lang, needle in needles.items():
            with self.subTest(lang=lang):
                response = self.client.get(reverse("core:landing"), HTTP_ACCEPT_LANGUAGE=lang)
                self.assertContains(response, needle.strip())


def _po_entries(path: Path) -> list[tuple[str, str]]:
    """Minimal .po parser: returns (msgid, msgstr) pairs, multiline-aware."""
    entries: list[tuple[str, str]] = []
    msgid: list[str] = []
    msgstr: list[str] = []
    target: list[str] | None = None

    def flush() -> None:
        nonlocal msgid, msgstr, target
        if msgid or msgstr:
            entries.append(("".join(msgid), "".join(msgstr)))
        msgid, msgstr, target = [], [], None

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("msgid "):
            flush()
            msgid.append(line[6:].strip().strip('"'))
            target = msgid
        elif line.startswith("msgstr"):
            msgstr.append(line.split(" ", 1)[1].strip().strip('"') if " " in line else "")
            target = msgstr
        elif line.startswith('"') and target is not None:
            target.append(line.strip('"'))
        elif not line or line.startswith("#"):
            continue
    flush()
    return entries


class CatalogCompletenessTests(TestCase):
    """Every msgid in the four locale catalogs must have a non-empty msgstr."""

    def test_no_untranslated_entries(self) -> None:
        locale_dir = Path(settings.BASE_DIR) / "locale"
        for lang in ("it", "fr", "de", "es"):
            po = locale_dir / lang / "LC_MESSAGES" / "django.po"
            with self.subTest(lang=lang):
                self.assertTrue(po.exists(), f"missing catalog {po}")
                entries = _po_entries(po)
                self.assertGreater(len(entries), 50, f"{lang}: catalog suspiciously small")
                untranslated = [mid for mid, msgstr in entries if mid and not msgstr]
                self.assertEqual(untranslated, [])

    def test_compiled_catalogs_exist(self) -> None:
        locale_dir = Path(settings.BASE_DIR) / "locale"
        for lang in ("it", "fr", "de", "es"):
            with self.subTest(lang=lang):
                mo = locale_dir / lang / "LC_MESSAGES" / "django.mo"
                self.assertTrue(mo.exists(), f"missing compiled catalog {mo}")
