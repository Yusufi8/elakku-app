# How job portals match people to jobs, and what Elakku should copy (research, 8 Dec 2026)

## How the big portals do it

**LinkedIn** (its engineering blog and papers):
1. **Two stages.** First *retrieval*: a fast, broad pull of possibly-right jobs (term matching plus embedding
   search). Then *ranking*: a heavier model orders those few hundred. Job matching also needs *explainable
   qualification rules* (location, work permit, years), not only "people like you clicked this".
2. **Embeddings, two towers.** A person and a job are each turned into a vector by separate models, so jobs can be
   encoded once. The match is how close the two vectors are (Pensieve).
3. **A skills graph.** Skills are pulled out of free text and mapped to one standard list (so "ERP rollout" and
   "Odoo implementation" meet), using multilingual BERT-style models.
4. **Learning from behaviour.** What a person applied to, saved or skipped, with recent actions weighted more,
   moves the ranking.
5. Newest work (2025) adds large language models for the cold start of a new person.

**Applicant tracking systems** (Greenhouse, Workday, Lever) on the employer's side:
1. They turn a CV into fields (name, titles, dates, skills). A CV they can't read is an empty CV.
2. **Knockout questions** (work permit, notice period, years, language) reject automatically: set by a recruiter.
3. Keyword ranking exists but depends on how each employer sets it up; a human usually reads the shortlist.

## Free projects on GitHub worth learning from

| Project | What it does | Take from it | Don't copy |
|---|---|---|---|
| Resume-Matcher (srbhr, Apache-2.0) | CV vs job match score, keyword highlights, local AI | Match score + missing keywords shown together | Its scores aren't validated; ours must explain each point |
| OpenResume (xitanggg) | CV builder **and** an ATS-style parser in the browser | Read every CV back as a hiring system would | — |
| Reactive Resume (MIT) | Clean, self-hostable builder, JSON CV format | Single-column, standard headings, JSON resume | — |
| SkillNer, ESCO Skill Extractor, Nesta's Open Skills (open) | Skills from job text, mapped to ESCO (EU, 28 languages) | A standard, multilingual skills list for every field (Stage 2) | — |
| JobMatchAI (paper) | BM25 keywords + MiniLM embeddings + skills graph, fused | Hybrid score: keywords and meaning together | Neo4j/Elasticsearch: far too heavy for us |
| JobSpy (MIT) | Scrapes LinkedIn, Indeed and others | — | Scraping: boards block it (429s) and their terms forbid it |
| AIHawk (AGPL) | Auto-applies on LinkedIn Easy Apply | — | Breaks LinkedIn's terms; users reported false lines in CVs |

## Where Elakku stands

| Part | Elakku now | Portals / best projects |
|---|---|---|
| Finding jobs | Careers pages, Odoo partner directories, boards with open feeds, alert emails, extension | Same idea; scrapers we won't use |
| Reading the job | Regex skills, years, salary; translation into English | Plus a standard skills list |
| Qualification rules | Location, visa, years, salary, title filters | Same, plus **knockouts like required languages** |
| Match score | Points per rule (skills 30, Odoo 25, role 15, salary 10, place 10…), every point explained | Keywords **plus meaning** (embeddings), then learned ranking |
| Learning | Your No reasons move similar jobs down | Every Yes/No/apply teaches the ranking |
| CV | Built only from your facts, truth-checked, one title, results first | Same principle; ATS read-back check |
| Applying | You approve; Apply now opens the form; extension fills it | Auto-apply bots (we won't: your OK on every application) |

## The plan

**Phase A: rules that knock jobs out (days, no new software).**
1. **Required languages.** "German speaking", "fluent French", "Arabic C1": checked against the languages in your
   profile. A job needing one you don't list is marked "Needs German" and never a Strong apply.
2. **Skill coverage on every card.** "Covers 8 of the 10 skills this job asks for", with the missing two: the
   number recruiters' tools look at.
3. **ATS read-back.** Every CV PDF is read back by Elakku's own CV reader (the one built for new people): name,
   email, every job title, company and date, and the job's skills must come back out, or the CV is flagged.

**Phase B: matching by meaning, not only by words (a week).**
4. A small open embedding model on CPU (fastembed / ONNX, about 100 MB, no GPU, works on Render's free plan),
   multilingual so European jobs match without waiting for translation.
5. Hybrid score: today's explained points stay; a "meaning" score joins them (your CV vs the job), so
   "ERP rollout" counts for "Odoo implementation". Shown as one more explained line, never a black box.
6. Measured, not guessed: your own Yes/No decisions on the 100+ saved jobs are the test set. We keep it only
   if it ranks your Yes jobs higher than today's score does.

**Phase C: learning from you (after about 30 decisions).**
7. Your Yes, No, Later and applications adjust how much each part of the score counts for you (a small
   logistic model, recent decisions weighted more), shown as "Ranked higher because you said Yes to similar jobs".

**Phase D: for other people (Stage 2).**
8. ESCO's open skills and occupations list (28 languages) as the skills list for every field, so a nurse, an
   accountant or a developer each get a proper skills match without a hand-made list.

**Never:** scraping LinkedIn or Indeed, auto-applying, or a CV line that isn't in your profile.

## Sources
- LinkedIn: [Learning to Retrieve for Job Matching (KDD 2024)](https://arxiv.org/html/2402.13435v1),
  [Pensieve](https://engineering.linkedin.com/blog/2020/pensieve),
  [Skills Graph](https://engineering.linkedin.com/blog/2023/extracting-skills-from-content-to-fuel-the-linkedin-skills-graph),
  [activity features](https://engineering.linkedin.com/blog/2022/improving-job-matching-with-machine-learned-activity-features-),
  [STAR (2025)](https://arxiv.org/abs/2507.09797v1)
- ATS: [Jobscan on applicant tracking systems](https://jobscan.co/applicant-tracking-systems),
  [UC San Diego career center](https://career.rady.ucsd.edu/blog/2022/10/20/what-is-an-applicant-tracking-system-your-questions-answered/)
- Projects: [Resume-Matcher](https://github.com/srbhr/resume-matcher), [OpenResume](https://www.github.com/xitanggg/open-resume),
  [Reactive Resume](https://github.com/AmruthPillai/Reactive-Resume), [SkillNer](https://github.com/AnasAito/SkillNER),
  [ESCO Skill Extractor](https://github.com/KonstantinosPetrakis/esco-skill-extractor),
  [Nesta skills extraction](https://nesta.org.uk/project-updates/skills-extraction-ojo),
  [JobMatchAI](https://arxiv.org/html/2603.14558v1), [ConFit v2](https://arxiv.org/pdf/2502.12361),
  [JobSpy docs](https://docsearch.algolia.com/mcp/docs/repo/speedyapply/jobspy),
  [AIHawk](https://github.com/feder-cr/jobs_applier_ai_agent_aihawk),
  [Business Insider on AIHawk](https://www.businessinsider.nl/a-free-ai-tool-can-help-you-apply-to-hundreds-of-jobs-per-day-users-said-there-are-risks-but-theyre-worth-it/)
