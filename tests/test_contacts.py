from types import SimpleNamespace as P

from src.gtm.mapping import to_properties
from src.gtm.salesforce import to_sf
from src.live.contacts import business_email


def page(html, text="", url="https://pizzeriaroma.ca/contact"):
    return P(url=url, html=html, text=text)


def test_prefers_role_inbox_on_own_domain():
    pages = [page('<a href="mailto:marco@pizzeriaroma.ca">Marco</a> <a href="mailto:info@pizzeriaroma.ca?subject=Hi">x</a>')]
    assert business_email(pages, "https://www.pizzeriaroma.ca/") == ("info@pizzeriaroma.ca", pages[0].url)


def test_branded_free_mail_is_kept_but_personal_free_mail_is_not():
    assert business_email([page("", "Email us: PizzeriaRoma.Van@gmail.com")], "https://pizzeriaroma.ca")[0] == \
        "pizzeriaroma.van@gmail.com"
    assert business_email([page("", "Questions? jane.smith1987@gmail.com")], "https://pizzeriaroma.ca") is None


def test_ignores_platform_template_and_image_addresses():
    pages = [page('<img src="logo@2x.png"> <a href="mailto:user@example.com">x</a>',
                  "support@toasttab.com 605a7baede844d278b89dc95ae0a9123@sentry-next.wixpress.com")]
    assert business_email(pages, "https://pizzeriaroma.ca") is None


def test_other_company_domain_is_not_the_restaurants():
    assert business_email([page("", "Site by hello@webagency.com")], "https://pizzeriaroma.ca") is None


def test_email_reaches_both_crms_and_is_never_wiped():
    ok = {"status": "ok", "scoring_model": "v1", "summary": {"fit_score": 50, "tier": "medium", "confidence": "low",
                                                              "business_email": "info@pizzeriaroma.ca"}}
    assert to_properties(ok)["ra_business_email"] == "info@pizzeriaroma.ca"
    assert to_sf({"ra_business_email": "info@pizzeriaroma.ca"}) == {"Email": "info@pizzeriaroma.ca"}
    ok["summary"]["business_email"] = None
    assert "ra_business_email" not in to_properties(ok)


def test_role_inbox_on_a_sister_domain_with_the_same_name():
    pages = [page("", "Catering: events@romagroup.com")]
    assert business_email(pages, "https://pizzeriaroma.ca", "Roma Pizzeria")[0] == "events@romagroup.com"
    assert business_email([page("", "jobs@romagroup.com")], "https://pizzeriaroma.ca", "Roma Pizzeria") is None
