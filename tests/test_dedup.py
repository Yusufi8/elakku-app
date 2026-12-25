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
