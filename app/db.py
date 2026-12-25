"""Database setup: SQLite now, any SQLAlchemy URL (e.g. PostgreSQL) later."""
import os
from datetime import datetime, date

from sqlalchemy import (
    Column, Date, DateTime, Float, ForeignKey, Integer, String, Text, create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from .config import DB_PATH

DATABASE_URL = os.environ.get("ELAKKU_DATABASE_URL", f"sqlite:///{DB_PATH}")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()

# Tracker statuses, in pipeline order.
STATUSES = [
    "Discovered", "Verified", "Shortlisted", "CV Generated", "Awaiting Review", "Approved",
    "Applied", "Recruiter Contacted", "Interview Scheduled", "Interview Completed",
    "Offer Received", "Rejected", "Not Interested",
]

# Result of the last liveness check of the original job link.
VERIFY_STATES = ["unchecked", "active", "expired", "unverifiable"]


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)

    # Vacancy facts (never invented: empty when the source does not state them)
    title = Column(String(300), nullable=False)
    company = Column(String(300), nullable=False)
    location = Column(String(300), default="")
    work_arrangement = Column(String(20), default="unknown")  # remote / hybrid / onsite / unknown
    posted_date = Column(Date, nullable=True)
    job_url = Column(String(1000), default="")
    apply_url = Column(String(1000), default="")
    description = Column(Text, default="")
    experience_text = Column(String(100), default="")
    experience_min_years = Column(Float, nullable=True)
    salary_text = Column(String(200), default="")
    salary_currency = Column(String(10), default="")
    salary_min_annual = Column(Float, nullable=True)  # in salary_currency, per year
    salary_max_annual = Column(Float, nullable=True)
    sponsorship = Column(String(20), default="unstated")  # offered / not_offered / unstated / not_needed
    relocation = Column(String(20), default="unstated")  # offered / unstated
    eligibility_notes = Column(Text, default="")
    source = Column(String(100), default="manual")

    # Verification
    verify_state = Column(String(20), default="unchecked")
    last_verified = Column(DateTime, nullable=True)
    verify_note = Column(String(300), default="")

    # Scoring
    score = Column(Integer, nullable=True)
    score_json = Column(Text, default="")  # full breakdown + explanations
    recommendation = Column(String(30), default="")
    dedup_key = Column(String(600), index=True, default="")

    # Tracker
    status = Column(String(30), default="Discovered", nullable=False)
    apply_channel = Column(String(30), default="")  # how you applied: linkedin / naukri / ats / email / ...
    cv_version = Column(String(200), default="")
    applied_date = Column(Date, nullable=True)
    recruiter_contact = Column(String(300), default="")
    interview_dates = Column(String(300), default="")
    follow_up_date = Column(Date, nullable=True)
    follow_ups = Column(Integer, default=0)  # how many times you followed up (app/tracking.py stops reminding after 2)
    # Proof of the application (app/proof.py): the confirmation the employer's page showed after Submit, and its
    # screenshot (a path under output/), or "" when there was none.
    proof_text = Column(Text, default="")
    proof_image = Column(String(500), default="")
    proof_confirmed = Column(Integer, default=0)
    salary_offered = Column(String(100), default="")
    notes = Column(Text, default="")
    prep_json = Column(Text, default="")  # last AI interview-prep questions (interview.py)
    offer_json = Column(Text, default="")  # offer details for comparing take-home pay (offers.py)
    repost_count = Column(Integer, default=0)  # times the same job reappeared with a newer posting date
    reposted_on = Column(Date, nullable=True)
    snoozed_until = Column(Date, nullable=True)  # "Later" on the swipe deck: out of the deck until this day
    lang = Column(String(8), default="")  # the posting's language ("de", "fr"…); "en" or "" for English
    title_en = Column(String(300), default="")  # the title in English, when the posting isn't (the title stays as posted)
    description_original = Column(Text, default="")  # the posting's own text, when `description` is its English translation
    analysis_json = Column(Text, default="")  # the AI's second read of the posting, quotes checked (app/analysis.py)
    meaning = Column(Float, nullable=True)  # how close the job is to your work by meaning, 0-1 (app/meaning.py)

    # lazy="selectin": a list of jobs loads every job's history, contacts and CVs in one query each, not one per job
    history = relationship("StatusChange", back_populates="job", cascade="all, delete-orphan",
                           order_by="StatusChange.changed_at", lazy="selectin")
    contacts = relationship("Contact", back_populates="job", cascade="all, delete-orphan", order_by="Contact.created_at",
                            lazy="selectin")


class StatusChange(Base):
    __tablename__ = "status_changes"

    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    from_status = Column(String(30), default="")
    to_status = Column(String(30), nullable=False)
    changed_at = Column(DateTime, default=datetime.now, nullable=False)
    note = Column(String(500), default="")

    job = relationship("Job", back_populates="history")


class CVVersion(Base):
    """One generated application package (tailored CVs + letter + answers) for a job."""
    __tablename__ = "cv_versions"

    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    version = Column(Integer, nullable=False)
    base_key = Column(String(30), nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    status = Column(String(20), default="Awaiting Review", nullable=False)  # Awaiting Review / Approved / Rejected / Superseded
    folder = Column(String(500), nullable=False)
    files_json = Column(Text, default="{}")
    package_json = Column(Text, default="{}")  # comparison, letter, answers, outreach
    doc_json = Column(Text, default="")  # the editable CV document (cvdoc.py)
    review_note = Column(String(500), default="")

    job = relationship("Job", back_populates="cv_versions")


Job.cv_versions = relationship("CVVersion", back_populates="job", cascade="all, delete-orphan",
                               order_by="CVVersion.version.desc()", lazy="selectin")


class DiscoveryRun(Base):
    """One job search run (scheduled or manual)."""
    __tablename__ = "discovery_runs"

    id = Column(Integer, primary_key=True)
    started_at = Column(DateTime, default=datetime.now, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    trigger = Column(String(20), default="manual")  # manual / schedule / alert
    status = Column(String(20), default="running")  # running / done / failed
    added = Column(Integer, default=0)
    stats_json = Column(Text, default="{}")  # per-source counts and errors
    log = Column(Text, default="")


class EmailEvent(Base):
    """A job-related email seen by the Gmail connector. Only the subject, sender, date and a
    short snippet are kept, never the full email."""
    __tablename__ = "email_events"

    id = Column(Integer, primary_key=True)
    message_id = Column(String(300), unique=True, nullable=False)
    received_at = Column(DateTime, nullable=True)
    seen_at = Column(DateTime, default=datetime.now, nullable=False)
    sender = Column(String(300), default="")
    subject = Column(String(500), default="")
    snippet = Column(String(400), default="")
    platform = Column(String(40), default="")
    kind = Column(String(20), default="other")  # alert / applied / rejected / interview / other
    job_id = Column(Integer, ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True)
    suggested_status = Column(String(30), default="")
    state = Column(String(20), default="info")  # pending / accepted / dismissed / info
    jobs_found = Column(Integer, default=0)
    jobs_added = Column(Integer, default=0)

    job = relationship("Job")


class Contact(Base):
    """Someone who could refer you or tell you about a job: found by you, never scraped."""
    __tablename__ = "contacts"

    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    name = Column(String(200), nullable=False)
    link = Column(String(500), default="")        # their LinkedIn or email, as you saved it
    relation = Column(String(60), default="")     # e.g. same college, ex-colleague, recruiter, friend
    status = Column(String(30), default="To ask")  # see CONTACT_STATUSES
    asked_on = Column(Date, nullable=True)
    notes = Column(Text, default="")

    job = relationship("Job", back_populates="contacts")


CONTACT_STATUSES = ["To ask", "Asked", "Replied", "Referred me", "No reply"]


class Feedback(Base):
    """Candidate decisions the system can learn from later (Phase 6: learning loop)."""
    __tablename__ = "feedback"

    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    kind = Column(String(40), nullable=False)  # e.g. rejected_salary, shortlisted, interview
    detail = Column(String(500), default="")


class Answer(Base):
    """Your answer to an application-form question, kept so the next form asking it is filled the same way
    (app/answers.py). `company` is "" for an answer that fits every employer."""
    __tablename__ = "answers"

    id = Column(Integer, primary_key=True)
    question = Column(String(500), nullable=False)    # as the form asked it, the last time
    key = Column(String(500), nullable=False, index=True)  # normalised for matching
    answer = Column(Text, nullable=False)
    company = Column(String(200), default="", nullable=False)
    uses = Column(Integer, default=1, nullable=False)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns() -> None:
    """create_all() makes new tables but never changes existing ones; add new columns
    (with their defaults) so an older database keeps working after an upgrade."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                default = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                ddl = f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'
                if isinstance(default, str):
                    ddl += " DEFAULT '" + default.replace("'", "''") + "'"
                elif isinstance(default, (int, float)):
                    ddl += f" DEFAULT {default}"
                conn.execute(text(ddl))


def today() -> date:
    return date.today()
