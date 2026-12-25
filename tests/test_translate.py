"""Jobs in another language, in English: detected without a package, translated with the chosen AI, original kept."""
from app import translate
from app.db import Job

DE = ("Wir suchen eine erfahrene Person für unser Team. Sie sind verantwortlich für die Einführung und Betreuung von "
      "Odoo und arbeiten mit unseren Kunden. Ihre Erfahrung mit Python und PostgreSQL ist von Vorteil. ") * 3
FR = "Nous recherchons un consultant Odoo pour notre équipe. Vous êtes responsable de la mise en place des modules avec nos clients. " * 2


def test_the_language_is_recognised():
    assert translate.detect(DE) == "de" and translate.detect(FR) == "fr"
    assert translate.detect("We are hiring an Odoo developer to join our team and work with Python.") == "en"
    assert translate.detect("Odoo Python PostgreSQL") == "en"  # too little to tell: left as it is


def test_a_german_job_is_translated_and_the_original_kept():
    job = Job(title="ERP Projektleiter (m/w/d)", company="Acme", location="Lenzburg", description=DE)
    asked = []

    def ai(system, user):
        asked.append(user)
        return {"title": "ERP Project Manager (m/f/d)", "text": "We are looking for an experienced person for our team. "
                "You are responsible for introducing and supporting Odoo and work with our customers. Experience with "
                "Python and PostgreSQL is an advantage. " * 3}
    assert translate.translate_job(job, ask=ai) == ""
    assert job.lang == "de" and job.description_original == DE and job.description.startswith("We are looking")
    assert job.title == "ERP Projektleiter (m/w/d)" and job.title_en == "ERP Project Manager (m/f/d)"  # the title stays as posted
    assert "python" in job.score_json  # scored on the English text
    assert translate.translate_job(job, ask=ai) == "" and len(asked) == 1  # never twice


def test_an_incomplete_translation_is_not_used():
    job = Job(title="ERP Support", company="Acme", location="Aesch", description=DE)
    why = translate.translate_job(job, ask=lambda s, u: {"title": "ERP Support", "text": "Short."})
    assert "incomplete" in why and job.description == DE and not job.description_original


def test_long_postings_go_in_whole_paragraphs():
    parts = translate._chunks(("Absatz eins. " * 60 + "\n\n") * 5)
    assert len(parts) > 1 and all(len(p) <= translate.CHUNK + 800 for p in parts)
    assert "".join(parts) == ("Absatz eins. " * 60 + "\n\n") * 5  # nothing lost


def test_an_answer_still_in_the_original_language_is_retried_then_refused():
    job = Job(title="ERP Support", company="Acme", location="Aesch", description=DE)
    calls = []

    def lazy(system, user):  # answers in German both times
        calls.append(system)
        return {"title": "ERP Support", "text": DE}
    why = translate.translate_job(job, ask=lazy)
    assert "original language" in why and job.description == DE and len(calls) == 2 and "not in English" in calls[1]


def test_the_translation_model_needs_no_ai_and_keeps_the_original(monkeypatch):
    from app import ai, mt
    monkeypatch.setattr(mt, "available", lambda: True)
    monkeypatch.setattr(ai, "ai_status", lambda: {"available": False, "message": "No AI.", "model": ""})
    english = {"Wir suchen für unser Team in der Region eine Person mit Erfahrung und Kenntnisse bei Odoo, die mit uns wächst.":
               "We are looking for a person with experience and knowledge of Odoo for our team in the region, who grows with us.",
               "Du schulst die Anwender und betreust das Projekt.": "You train the users and look after the project.",
               "Odoo Berater": "Odoo Consultant"}
    monkeypatch.setattr(mt, "_model", lambda lang: type("M", (), {"translate": lambda self, s: [english[x] for x in s]})())
    job = Job(title="Odoo Berater", company="X",
              description="Wir suchen für unser Team in der Region eine Person mit Erfahrung und Kenntnisse bei Odoo, die mit uns wächst.\n- Du schulst die Anwender und betreust das Projekt.\nVisa sponsorship is available for this role.")
    assert translate.translate_job(job) == ""
    assert job.description == ("We are looking for a person with experience and knowledge of Odoo for our team in the region, "
                               "who grows with us.\n- You train the users and look after the project.\n"
                               "Visa sponsorship is available for this role.")  # list marks kept, English left as it is
    assert job.title_en == "Odoo Consultant" and job.description_original.startswith("Wir suchen")
