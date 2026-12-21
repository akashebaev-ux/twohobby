"""Tests for consent at sign-up, the legal page and agreeing to terms."""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from legal.models import Consent

SIGNUP = {
    "username": "newperson",
    "email": "new@example.com",
    "password1": "a-Strong-pass-123",
    "password2": "a-Strong-pass-123",
}


class SignupConsentTests(TestCase):
    """The sign-up form asks for age (and terms once published)."""

    @override_settings(LEGAL_PUBLISHED=False)
    def test_signup_requires_adult_confirmation(self):
        response = self.client.post(reverse("account_signup"), SIGNUP)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="newperson").exists())
        self.assertContains(response, "at least 18")

    @override_settings(LEGAL_PUBLISHED=False)
    def test_signup_records_age_before_terms_are_published(self):
        response = self.client.post(
            reverse("account_signup"), {**SIGNUP, "adult": "on"}
        )

        self.assertEqual(response.status_code, 302)
        consent = Consent.objects.get(user__username="newperson")
        self.assertTrue(consent.adult_confirmed)
        self.assertFalse(consent.accepted_terms)
        self.assertEqual(consent.version, "")

    @override_settings(LEGAL_PUBLISHED=True, LEGAL_VERSION="3")
    def test_published_signup_requires_terms_and_privacy(self):
        response = self.client.post(
            reverse("account_signup"), {**SIGNUP, "adult": "on"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="/legal/#terms"')
        self.assertFalse(User.objects.filter(username="newperson").exists())

        response = self.client.post(reverse("account_signup"), {
            **SIGNUP,
            "adult": "on",
            "accept_terms": "on",
            "accept_privacy": "on",
        })

        self.assertEqual(response.status_code, 302)
        consent = Consent.objects.get(user__username="newperson")
        self.assertEqual(consent.version, "3")
        self.assertTrue(consent.accepted_terms)
        self.assertTrue(consent.accepted_privacy)

        # Just agreed, so no extra agreement page.
        page = self.client.get("/my-profile/", HTTP_ACCEPT="text/html")
        self.assertEqual(page.status_code, 200)


class LegalPageTests(TestCase):
    """The legal page is hidden until published, except from staff."""

    def test_hidden_until_published(self):
        with self.settings(LEGAL_PUBLISHED=False):
            self.assertEqual(self.client.get("/legal/").status_code, 404)

    def test_staff_sees_draft_with_gaps_marked(self):
        User.objects.create_user("boss", password="pw", is_staff=True)
        self.client.login(username="boss", password="pw")

        with self.settings(LEGAL_PUBLISHED=False):
            response = self.client.get("/legal/")

        self.assertContains(response, "Draft preview")
        self.assertContains(response, "legal-missing")

    def test_published_page_in_each_language(self):
        details = {
            "effective_date": "1 February 2027",
            "operator": "TwoHobby LLP",
            "bin": "123456789012",
            "address": "Almaty",
            "support_email": "help@example.com",
            "privacy_email": "privacy@example.com",
            "complaints_email": "complaints@example.com",
            "copyright_email": "copyright@example.com",
        }
        headings = {
            "en": "Terms of Service",
            "ru": "Пользовательское соглашение",
            "kk": "Пайдаланушы келісімі",
            "sv": "Användarvillkor",
        }

        with self.settings(LEGAL_PUBLISHED=True, LEGAL=details):
            for language, heading in headings.items():
                response = self.client.get(
                    "/legal/", HTTP_ACCEPT_LANGUAGE=language
                )
                self.assertContains(response, heading)
                self.assertContains(response, "TwoHobby LLP")
                self.assertNotContains(response, "legal-missing")
                self.assertNotContains(response, "Draft preview")


@override_settings(LEGAL_PUBLISHED=True, LEGAL_VERSION="2")
class AcceptTermsTests(TestCase):
    """Existing users agree to the published terms once."""

    def setUp(self):
        self.user = User.objects.create_user("old", password="pw")
        self.client.login(username="old", password="pw")

    def test_page_loads_redirect_to_agreement(self):
        response = self.client.get("/my-profile/", HTTP_ACCEPT="text/html")

        self.assertRedirects(
            response,
            "/legal/accept/?next=%2Fmy-profile%2F",
            fetch_redirect_response=False,
        )

    def test_background_requests_are_not_redirected(self):
        response = self.client.get(
            "/jsi18n/", HTTP_ACCEPT="application/json"
        )
        self.assertEqual(response.status_code, 200)

    def test_agreeing_returns_to_page_and_stops_asking(self):
        response = self.client.post("/legal/accept/", {
            "next": "/my-profile/",
            "adult": "on",
            "accept_terms": "on",
            "accept_privacy": "on",
        })

        self.assertRedirects(
            response, "/my-profile/", fetch_redirect_response=False
        )
        self.assertTrue(
            Consent.objects.filter(user=self.user, version="2").exists()
        )

        page = self.client.get("/my-profile/", HTTP_ACCEPT="text/html")
        self.assertEqual(page.status_code, 200)

    def test_next_must_be_on_this_site(self):
        response = self.client.post("/legal/accept/", {
            "next": "https://evil.example.com/",
            "adult": "on",
            "accept_terms": "on",
            "accept_privacy": "on",
        })

        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_new_version_asks_again(self):
        Consent.objects.create(
            user=self.user,
            version="2",
            adult_confirmed=True,
            accepted_terms=True,
            accepted_privacy=True,
        )

        with self.settings(LEGAL_VERSION="3"):
            response = self.client.get(
                "/my-profile/", HTTP_ACCEPT="text/html"
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/legal/accept/", response.url)
