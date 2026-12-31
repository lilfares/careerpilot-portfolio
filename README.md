# CareerPilot

**Local-first job-search and application workflow for Windows.** Built with AI-assisted development to reduce the time spent researching suitable employers, checking previous outreach, composing relevant applications, and following up.

This is a standalone portfolio version of the 27 December 2026 desktop build, including the December 28 bulk-search and quota-saving updates. It does not include the developer's Gmail account, contacts database, CV, keys, tokens, or previous private repository history. This is a prototype, not a production hiring platform.

## Get started (Windows)

1. Install [Python 3.11+](https://www.python.org/downloads/) from its official website. On Windows, enable the PATH option in the Python installer.
2. On GitHub, select **Code → Download ZIP** and extract it. No Git installation is necessary.
3. Double-click **Start-CareerPilot.cmd** in the extracted folder. The first launch creates a virtual environment and installs the Python packages; subsequent launches reuse it.
4. The browser opens at **http://127.0.0.1:8765**. Keep the terminal open while using the dashboard. If port 8765 is already in use, close the other local CareerPilot instance before launching.

Manual installation (PowerShell, in the extracted folder):

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe HQ2\server.py
```

No AI account or model is needed for the **Local ranking** option. Try the dashboard with a fictional profile first.

## Choose how AI works

### Option A: Free local model (recommended for testing)

- Install [Ollama](https://ollama.com/download/windows).
- Open PowerShell and run:

```powershell
ollama pull qwen3.5:4b
```

- Keep Ollama running, open CareerPilot and select **Ollama · Local model** in the Tailoring dropdown. Local model downloads use disk space and compute; there is no per-request API fee. The default 4B model is about 3–4 GB on disk. Performance depends on RAM, GPU and CPU.
- To use a different installed Ollama model, replace the model tag in **ollama-model.txt** (for example `qwen3.5:2b`, a lighter variant), save it, and select the same local option. You can also set `CAREERPILOT_OLLAMA_MODEL` before launch. Check the exact model tag using `ollama list`.
- [Model documentation](https://ollama.com/library/qwen3.5)

Local AI helps select evidence from your profile and the public job listing; the app constructs the draft and falls back to deterministic ranking when the model is unavailable or returns an invalid result. The model never chooses email recipients or authorizes sending.

### Option B: Bring your own AI API

In **Settings → External AI**, choose the provider, enter its model ID and API key, save, then click **Test connection**. In the Tailoring dropdown, select **External AI**.

| Provider | Chat completions endpoint |
|---|---|
| OpenAI | `https://api.openai.com/v1/chat/completions` |
| Gemini (OpenAI-compatible) | `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions` |
| Groq | `https://api.groq.com/openai/v1/chat/completions` |
| OpenRouter | `https://openrouter.ai/api/v1/chat/completions` |
| Custom | Public HTTPS endpoint ending in `/chat/completions`, using an OpenAI-compatible response and bearer API key |

For an optional free-tier API test, create a [Groq API key](https://console.groq.com/keys), then choose an available model ID from the [Groq model list](https://console.groq.com/docs/models), checking the [free-plan limits](https://console.groq.com/docs/rate-limits). Availability and quotas can change. No API key is included; provider fees can apply. External AI receives only role titles and matching skill names, after your confirmation, not the full CV, Gmail contents or recipient list. The model selection must be compatible with the provider's chat-completions API; not all AI APIs are supported natively.

## Connect Gmail (optional)

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), create or select your own project and enable the Gmail API.
2. Configure the OAuth consent screen, add yourself as a test user if the app is in Testing, and create an OAuth client of type **Desktop app**.
3. Download the OAuth client JSON, then use **Connect Gmail** in CareerPilot and select this local JSON file. Complete Google authorization in your browser. Do not upload the file to GitHub.
4. Scan Sent history to populate the local deduplication database, then later run incremental scans for new recipients.
5. Test with your own address before sending real applications. Review each draft and its intended recipient, then approve the batch in the dashboard. A Gmail send receipt indicates provider acceptance, not proof of delivery or reading.

### Import and export contacts (CSV)

Open **Send applications** in the dashboard.

- **Export all Sent CSV** refreshes Gmail Sent (the first scan may take time), then downloads a UTF-8 CSV with the columns `email,company`, one row per distinct recipient. The export includes mail sent using Gmail itself, not just CareerPilot. Employer names captured from imported contacts, new applications, or organization-like Gmail recipient labels are retained. Use **Rescan all** to backfill labels from older headers. If no name can be established, the domain is a transparent fallback (personal-email domains are left blank); the app does not invent employer identities.
- **Import contacts CSV** accepts UTF-8 CSVs, including Excel's CSV UTF-8 format and Arabic/English column labels. The required column is `Email` (also `To`, `Recipient` or `Address`); `Company`, `Role`, `Location`, `Evidence` and `Source URL` are optional. The dashboard refreshes the Sent index when needed; imported contacts are stored separately, and invalid, repeated and already-contacted addresses are skipped, and never marks an import as sent.
- Import up to 20,000 rows (2 MB). Select a number from 1–50, click **Add next contacts**, and review the batch. Remaining contacts stay saved locally for later batches. All imported contacts require human review; a general address is not a verified vacancy. Attach your CV, prepare drafts, check Sent and approve before sending. Gmail's actual limits still apply.
- The CSV data and Gmail connection remain local, per connected account, and are never uploaded to GitHub. The export contains no message bodies or authentication tokens.

Example CSV:

```csv
Email,Company,Role,Location
careers@example.org,Example Company,General inquiry,Riyadh
jobs@example.net,Another Example,Junior Systems Analyst,Riyadh
```

### One-click Windows update

If you are already running CareerPilot, close its server window. Download the updated [source ZIP](https://github.com/lilfares/careerpilot-portfolio/archive/refs/heads/main.zip), extract it, and copy the new `Update-CareerPilot.cmd` into your existing CareerPilot folder beside `Start-CareerPilot.cmd`. Double-click the updater. It downloads the latest repository archive, checks required files, backs up the previous project, updates the code and launches CareerPilot. It does not overwrite Gmail credentials, the local contacts database, or your configured model file. No Git command is required. For a completely new installation, extract the ZIP and double-click `Start-CareerPilot.cmd` instead. Keep the backup if you have customized the code.

You can search without Gmail. Connect and scan Sent before sending; without that scan, previous recipients are not excluded. Google's API verification, testing limits and user consent requirements apply.

## Main workflow

- Search for relevant jobs and employer career pages, prioritizing smaller Saudi employers and Riyadh, Jeddah and Dammam. Search is evidence-driven: it checks candidate pages and excludes unsuitable or unconfirmed addresses where possible. Results may be fewer than the requested target.
- A broad company search explores multiple sectors, official company pages, and a bounded sample of the Saudi Odoo partner directory. It uses a target-driven queue; source results are inspected concurrently and duplicate domains are filtered. A requested result count is a goal, not a guarantee.
- For jobs, the app filters search result pages, checks posting dates and flags missing evidence. A published employer address is not a confirmed opening.
- Add an accurate profile or use local CV analysis (text-based PDF, DOCX or TXT) and rank by role and skills.
- Import Gmail Sent recipient headers and maintain the local SQLite contact history; avoid sending to an already-contacted address.
- Generate and edit tailored drafts with either built-in ranking, a local Ollama model or a compatible external API.
- Attach a CV, prepare drafts and select **Check Sent & continue to send**. The final **Send** button appears only after the checks. Review alone sends nothing.
- Review follow-up signals (potential interviews, assessments, recruiter responses and delivery failures). Optional weekly search and follow-up checks run while the app is open.

Search requires internet access for public results; AI can remain local. The optional SearXNG launcher in HQ2 is for people who already have Docker Desktop; it is not required for normal setup. Search engines can rate-limit or return incomplete results. Never assume that a published address is deliverable or that a company is hiring.

## Search providers and credit usage

The dashboard separates published recruitment contacts from **general corporate inboxes for individual review** and official application forms. General inboxes are not bulk-selected; do not treat them as HR inboxes. DNS/MX validation rejects known unusable mail routes, but cannot prove a mailbox exists or that a message will be delivered.

- Enable **Save search API credits** (the default). The search uses free DDGS/DuckDuckGo plus the employer directory, and optional SearXNG or Serper. Tavily is used selectively, at most 6–25 reserved attempts per employer-search run, depending on the target. Disable this checkbox if you prefer API-first searches and accept higher use of your own quota.
- Search candidate URLs and short snippets are cached locally for 24 hours (one hour for jobs); source and eligibility checks still run. A repeated query can reuse its cached candidates without spending API credits.
- **Tavily**: [free account](https://app.tavily.com/) offers 1,000 monthly credits as of December 28, 2026. Add your own key in Settings; this app uses basic searches and caps its local monthly reservations at 900. The cap does not account for other apps using the same key.
- **Serper**: [initial 2,500 free queries](https://serper.dev/) without a card, not a recurring allowance. Add your own key in Settings. Local use is capped at 2,400 requests; the adapter has offline mocked tests but needs a real key for a live connection test.
- Neither provider is necessary for the local app. Provider limits and terms can change. Never put API keys into source control. Keys are encrypted using Windows DPAPI and stored outside the repository.
- An empty search result does not prove there are no suitable jobs. Review separate application links and page evidence.

The Google OAuth and Gmail client use the operating system's trusted certificate store on Windows; certificate verification is not disabled.

## Technical overview

| Layer | Implementation |
|---|---|
| Frontend | HTML, CSS, JavaScript; single dashboard |
| Backend | Python, FastAPI, Uvicorn, REST/JSON |
| Discovery | Public search adapters, source validation, role/skill ranking |
| Email | Gmail API with desktop OAuth; approval tickets before sending |
| Data | Local SQLite contact history; Windows DPAPI-protected credentials |
| AI | Deterministic ranking, local Ollama, optional OpenAI-compatible API |
| Security | Loopback-only server, same-origin request checks, no credentials committed |

```text
Browser dashboard → FastAPI → discovery / ranking / drafting
                      ├── public web search
                      ├── optional Ollama or external AI
                      ├── Gmail (user-authorized)
                      └── local SQLite history
```

## Offline smoke tests

Run `.venv\\Scripts\\python.exe -m unittest discover -s tests -v` from the project folder. The tests cover dashboard access, the API guard, contact deduplication, local model configuration, draft generation, broad employer searches and job filtering. They use temporary storage and mocked pages; they do not send messages or make live web requests.

## What I would improve next

- Improve source coverage when a search returns fewer than the requested number of verified, relevant contacts; benchmark using a reproducible test set rather than promising a fixed yield.
- Improve recovery from invalid addresses and reconcile delayed notices with final bounce signals.
- Add a portable, platform-neutral credential store and broader automated end-to-end tests using mocked search and Gmail.
- Keep the human approval boundary for outgoing communications and explain search evidence more clearly.

The portfolio excludes personal profiles, mailbox data and saved contact examples. Offline tests do not establish live search accuracy, Gmail delivery or successful setup on every machine.
