# Research, 25 Dec 2026: the best job tools, free hosting, phone AI, free AI keys, chat apps

The research behind [plan-2027-01-anyone-free.md](plan-2027-01-anyone-free.md). Many review sites belong to
competitors, and prices change often, so prices are approximate. "n/s" means the source didn't say.

## 1. Auto-apply tools

| Tool | Best at | Price | Complaints |
|---|---|---|---|
| [LazyApply](https://www.lazyapply.com/) | Mass apply (Indeed, ZipRecruiter, Greenhouse); referral emails | $99–999 a year; no free plan | Trustpilot about 2.1–2.4; wrong form fills ([Trustpilot](https://ca.trustpilot.com/review/lazyapply.com?page=3)) |
| [JobCopilot](https://jobcopilot.com/pricing) | Company career pages, tracker, mock interviews | About $1 a day; no free plan | Billing; long forms fail ([review](https://blog.loopcv.pro/jobcopilot-review/)) |
| AIApply | Letters, CVs, interview kit, auto-apply | About $29 a month plus credits | Invented experience; wrong language or place ([review](https://jobright.ai/blog/aiapply-review-2026-how-it-works-pricing-and-honest-user-experiences/)) |
| [LoopCV](https://loopcv.pro/pricing) | Daily searches over 20+ boards; recruiter email; open and reply stats | Free plan, small cap; from €9.99 | Small free cap |
| [Jobright.ai](https://jobright.ai/) | Match score, copilot, autofill on Workday, Greenhouse, Lever; insider connections | Free tier; about $40 a month | Invented qualifications; US only ([review](https://atsverification.com/blog/jobright-ai-review-2026/)) |
| Massive | Swipe to apply (iOS) | About $117 a quarter | Trustpilot about 1.7 ([review](https://scoutify.com/blog/massive-review/)) |
| Sonara | Was a leader | Closed Feb 2024; users lost their data ([report](https://blog.loopcv.pro/what-happened-to-sonara/)) | Vendor risk |
| [Jobscan auto-apply](https://jobscan.co/blog/auto-apply-job-tools) | Drafts each one; nothing sent until you approve | Paid | n/s |

## 2. Trackers

| Tool | Best at | Price |
|---|---|---|
| [Teal](https://help.tealhq.com/en/articles/9535168-is-there-a-teal-free-trial) | Free unlimited tracker; extension on 40+ boards | Teal+ about $29 a month |
| [Huntr](https://huntr.co/pricing) | Kanban board, map, autofill | Free for 100 jobs; $40 a month |
| [Simplify](https://simplify.jobs/) | Autofill you review, then submit | Free core; about $30–40 a month |
| [Careerflow](https://www.careerflow.ai/job-autofill) | Tracker, networking, LinkedIn optimiser | Free for about 10 jobs |
| [Eztrackr](https://www.eztrackr.app/) | Kanban, AI answers, unlimited free tracking | Free |

## 3. CV builders and ATS checkers

| Tool | Best at | Price |
|---|---|---|
| [Rezi](https://rezi.ai/pricing) | Score, keyword targeting | Free: 1 CV; $29 a month |
| [Kickresume](https://www.kickresume.com/pricing) | AI writer, translation, phone apps | About $8 a month |
| [Jobscan](https://jobscan.co/video-jobscan-premium) | Match rate against the post | 5 free scans a month |
| [Resume Worded](https://resumeworded.com/get-pro?currency=USD) | Line-by-line feedback | Free score; $49 a month |
| [Reactive Resume](https://github.com/AmruthPillai/Reactive-Resume) | Open source (MIT, about 47k stars), local AI, ATS-safe, PDF and DOCX | Free |
| [OpenResume](https://github.com/xitanggg/open-resume) | Open source, in the browser, ATS parser test | Free |

## 4. Job portals and open source

- LinkedIn: Easy Apply; free Job Match shows what you meet and miss ([help](https://www.linkedin.com/help/linkedin/answer/a7120158)). Indeed: [Career Scout](https://uk.indeed.com/careerscout). Naukri: AI resume maker and the "Neo" agent ([YourStory](https://yourstory.com/2026/07/naukri-launches-ai-recruitment-platform-india)). Glassdoor: salaries and reviews. Wellfound: salary up front.
- Open source: [career-ops](https://github.com/santifer/career-ops) (scores, CVs, liveness check; never submits), [AIHawk](https://github.com/feder-cr/Jobs_Applier_AI_Agent_AIHawk) (approve once, fills forms, screenshot proof), [Resume-Matcher](https://github.com/srbhr/Resume-Matcher) (local AI, forbids invented skills), [JobSpy](https://github.com/speedyapply/JobSpy) (includes Naukri, Bayt), [JobOps](https://github.com/DaKheera47/job-ops) (reads Gmail for status), [JobFunnel](https://github.com/PaulMcInnis/JobFunnel) (archived Dec 2025 because of anti-bot measures).
- **Terms:** LinkedIn bans bots and scraping ([section 8.2](https://www.linkedin.com/legal/user-agreement)); Indeed bans automating Indeed Apply ([terms](https://www.indeed.com/legal)). Mass applying is being filtered out: about 254 applicants per job ([Fortune](https://fortune.com/2025/11/18/hiring-job-seekers-recruiters-talent-acquisition-ai-doom-loop-application-technology/)).

## 5. Free hosting with no card

| Host | Free | Card | Fit |
|---|---|---|---|
| [Render](https://render.com/docs/free) | 750 h and 5 GB out a month per account; sleeps after 15 min; mail ports blocked; **over either limit, everything is suspended until the 1st** | No | Optional website only |
| [Hugging Face Spaces](https://huggingface.co/docs/hub/spaces-overview) | Docker and Gradio Spaces need PRO now ([forum](https://discuss.huggingface.co/t/docker-sdk-now-marked-as-paid-when-creating-a-new-space/177580)) | n/a | No (the data copy is unaffected) |
| [Cloudflare Workers + D1](https://developers.cloudflare.com/workers/platform/limits) | 100k requests a day, 10 ms CPU each; D1 5 GB, 100k writes a day; over a limit, it stops until midnight UTC | No | **Best always-on relay** |
| [Vercel Hobby](https://vercel.com/docs/plans/hobby) | 1M function calls a month; over a limit, that feature stops for 30 days | No | Possible standby |
| [Google Apps Script](https://developers.google.com/apps-script/guides/services/quotas) | 20k fetches a day, 100 email recipients a day | No | Standby relay, email |
| [GitHub Actions](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features) | Scheduled runs; not allowed as a serverless app | No | Scheduled search (way 3) |
| Koyeb, Fly.io, Oracle, Deno Deploy | All need a card; Deno Deploy closes April 2027 | Yes | No |
| [Railway](https://docs.railway.com/reference/pricing/plans) | $5 a month of use, 0.5 GB | No | Too small |
| [PythonAnywhere](https://www.pythonanywhere.com/pricing/) | Outbound only to an allow-list | No | No |

## 6. AI on phones

[Google AI Edge Gallery](https://github.com/google-ai-edge/gallery) (offline, Android and iOS);
[LiteRT-LM](https://developers.google.com/edge/mediapipe/solutions/genai/llm_inference);
[Gemini Nano through ML Kit](https://developer.android.com/ai/gemini-nano) (some Android phones, native apps only);
[Apple Foundation Models](https://www.apple.com/newsroom/2025/09/apples-foundation-models-framework-unlocks-new-intelligent-app-experiences/)
(iOS 26, free on the device, native apps only); [PocketPal](https://github.com/a-ghorbani/pocketpal-ai). Mid-range
phones: 0.5–3B models at 4 bits ([Gemma 3n](https://developers.googleblog.com/en/introducing-gemma-3n-developer-guide/)
E2B about 2 GB). Playwright doesn't install on Android ([issue](https://github.com/microsoft/playwright/issues/6105)).

## 7. Free AI keys

| Provider | Free | Note |
|---|---|---|
| [Groq](https://console.groq.com/docs/rate-limits) | About 100 requests a day per model | Tighter than before |
| [Gemini](https://aistudio.google.com/docs/terms) | Flash and Flash-Lite models | **The free tier may use your text and humans may read it**; not for EEA/UK/Swiss users' apps |
| [OpenRouter free models](https://openrouter.ai/docs/api-reference/limits) | 50 a day (1,000 after a one-time $10) | Varies by model |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing) | 10k "neurons" a day | Same account as the relay |
| Mistral, GitHub Models, HF credits | No free API / closed July 2026 / none for free users | Not used |

## 8. Chat apps

| App | Cost | PDF and buttons |
|---|---|---|
| [Telegram](https://core.telegram.org/bots/api) | Free; Mini Apps for a swipe page | Yes |
| [WhatsApp Cloud API](https://developers.facebook.com/docs/whatsapp/pricing) | 1,000 free service messages a month, then paid | Yes |
| Discord | Free | Yes (20 MB) |
| Signal (signal-cli) | Free, unofficial, breaks often | No buttons |
| Viber | €100 a month per bot | n/a |
| LINE | About 200 pushes a month free | Yes |
