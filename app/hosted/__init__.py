"""Elakku online: many people on one server, each with a private workspace.

    gateway.py     sign-up by invite, sign-in, account and privacy pages; passes every other request
                   to the signed-in person's own workspace
    workspaces.py  starts one Elakku process per person (own database, profile and files), stops idle ones
    store.py       accounts and invite codes (a small SQLite file)
    jobs.py        daily job search for everyone, and backups

Run `python -m app.hosted --help`.
"""
