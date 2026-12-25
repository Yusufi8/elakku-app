# DPDP readiness checklist (online version)

India's Digital Personal Data Protection Act 2023 and the DPDP Rules 2025 (notified November 2025) apply to
anyone running the online version for other people. Most duties apply from about **May 2027**; the Data
Protection Board already exists.

**This is a working checklist, not legal advice.** Have a lawyer review it, together with the privacy notice
(`app/templates/hosted/privacy.html`) and terms (`terms.html`, `refunds.html`), before opening to the public.

## What the code already does

| Duty | Where |
|---|---|
| Clear notice: what's collected, why, who processes it, rights, how to complain | `/privacy`, linked on every page and at sign-up |
| Consent before use, recorded with time and notice version; asked again when the notice changes | Sign-up checkboxes; `PRIVACY_VERSION` and `CONSENT_CHANGES` in `app/hosted/gateway.py`; `/consent` |
| Withdrawing consent is as easy as giving it | Account → Delete my account (immediate); stop email forwarding; disconnect Telegram |
| Right to access and to a copy | Account → Download my data (one zip of everything stored) |
| Right to correction | Profile and jobs are editable; Account → Ask about your data → correction |
| Right to erasure | Delete my account removes the person's folder at once; backups age out after `ELAKKU_BACKUP_KEEP` days (7), here and off-site |
| Grievance redressal | Account → Ask about your data: recorded, answered from `/admin`, answer shown to the person |
| Right to nominate | Same form, "Nominate someone to act for me" |
| Children | Sign-up requires confirming 18 or over; under-18s aren't accepted |
| Security safeguards | HTTPS (Caddy), scrypt password hashes, signed sessions, rate-limited sign-in, one workspace process and folder per person, secrets kept as hashes, nightly backups |
| Data minimisation | Forwarded emails keep subject, sender, date and a snippet; payments keep ids, amount and status, never card or bank details |
| Telling people about an incident | `/admin` → Notice to everyone (shown on every page until cleared) |

## What you must do as the operator

1. **Name a contact** for data questions: set `ELAKKU_OPERATOR`, `ELAKKU_CONTACT_EMAIL` and
   `ELAKKU_OPERATOR_ADDRESS`. Answer requests in `/admin`. The Rules set an outer limit for grievances (check
   the current number with your lawyer); the notice says you aim for 7 days.
2. **Legal review** of the privacy notice, terms and refund policy. Whenever you change the notice in a way that
   matters, raise `PRIVACY_VERSION` and describe the change in `CONSENT_CHANGES`, so everyone is asked again.
3. **Contracts with processors**: accept the data processing terms of your server host (Oracle Cloud), Cloudflare
   (email forwarding), Razorpay (payments) and, if used, Telegram. Keep a copy.
4. **Where data lives**: pick an Indian region for the server (e.g. Oracle Mumbai or Hyderabad) and say it in
   `ELAKKU_SERVER_REGION`. Note that Cloudflare, Telegram and Razorpay may process some data elsewhere; the
   notice lists them.
5. **Log retention**: the Rules expect logs of processing to be kept for a minimum period for investigations.
   Elakku's logs are small rotating files today. Decide the period with your lawyer, then keep the server's
   logs (and the backups of them) that long.
6. **If there is a breach**: (a) stop it and keep evidence; (b) tell the Data Protection Board without delay, with
   a detailed report within 72 hours; (c) tell every affected person without delay what happened, what data, what
   you're doing and what they should do (post it as the admin notice and email them, using
   `python -m app.hosted users` for the list); (d) write down what happened and what you changed.
7. **Inactive accounts**: decide how long you keep accounts nobody uses, and say it in the notice. List them with
   `python -m app.hosted users` (last sign-in column).
8. **Money and tax**: Razorpay needs KYC (PAN, bank account, business details). GST registration becomes
   compulsory above a turnover threshold (₹20 lakh for most services); ask a chartered accountant about GST,
   invoices and income tax before charging.

## Before May 2027

- [ ] Lawyer has reviewed the notice, terms and refund policy
- [ ] Contact details set; someone checks `/admin` requests every week
- [ ] Processor terms accepted and saved
- [ ] Log retention period decided and set up
- [ ] Breach steps above rehearsed once (who does what)
- [ ] Inactive-account period decided and written into the notice
