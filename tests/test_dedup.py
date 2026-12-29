from types import SimpleNamespace

from app.dedup import canonical_url, find_duplicate


def job(title, company, location="", url=""):
    return SimpleNamespace(title=title, company=company, location=location, job_url=url)


def test_canonical_url_strips_tracking():
    a = canonical_url("https://www.shine.com/jobs/x/123?jobtype=cr&position_in_results=9")
    b = canonical_url("https://shine.com/jobs/x/123/")
    assert a == b


def test_same_url_is_duplicate():
    existing = [job("Odoo Developer", "Foss Infotech", "Chennai", "https://example.com/jobs/1")]
    assert find_duplicate(job("Python Dev", "Other", "", "https://example.com/jobs/1?utm_source=x"), existing)


def test_same_company_and_title_with_suffix_differences():
    existing = [job("Odoo Developer", "Foss Infotech Private Limited", "Chennai, India")]
    assert find_duplicate(job("Odoo Developer", "FOSS INFOTECH Pvt Ltd", "Chennai"), existing)


def test_different_roles_are_not_duplicates():
    existing = [job("Odoo Developer", "Browseinfo", "Ahmedabad")]
    assert find_duplicate(job("Odoo Functional Consultant", "Browseinfo", "Ahmedabad"), existing) is None


def test_the_same_job_in_another_language_of_the_site_is_one_job():
    """29 Dec: Callista's Odoo careers page listed the job at /jobs/… and at /bg/jobs/… (no location on the second)."""
    from types import SimpleNamespace as J
    from app.dedup import canonical_url, find_duplicate
    assert canonical_url("https://www.callista.be/bg/jobs/odoo-developer-m-v-x-3") == canonical_url(
        "https://callista.be/jobs/odoo-developer-m-v-x-3/")
    assert canonical_url("https://x.example/fr_BE/jobs/7") == canonical_url("https://x.example/nl/jobs/7")
    assert canonical_url("https://x.example/pt-br/jobs/7") == canonical_url("https://x.example/jobs/7")
    assert canonical_url("https://x.example/jobs/7") != canonical_url("https://x.example/jobs/8")
    assert canonical_url("https://x.example/it-jobs/7") != canonical_url("https://x.example/jobs/7")  # not a language
    first = J(title="Odoo Developer (m/v/x)", company="Callista", location="Kalmthout, Belgium",
              job_url="https://www.callista.be/jobs/odoo-developer-m-v-x-3")
    again = J(title="Odoo Developer (m/v/x)", company="Callista", location="",
              job_url="https://www.callista.be/bg/jobs/odoo-developer-m-v-x-3")
    assert find_duplicate(again, [first]) is first
