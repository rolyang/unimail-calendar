# Developing UniMail Calendar

## Set up on Windows

Use Windows x64, a full 64-bit CPython 3.12 installation with Tcl/Tk optional, and the .NET Framework 4.x C# compiler for the launcher and tray. The build looks for `csc.exe` under `%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319`. Pillow generates the application icon. The tzdata package supplies the Europe/Berlin time zone on Windows.

Run these commands from the repository root in PowerShell.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
~~~

The unit tests use temporary databases, generated MIME messages and simulated IMAP, SMTP and OpenAI responses. They run without a mailbox or API key. Keep private mail samples outside your clone.

## Build the Windows package

~~~powershell
.\.venv\Scripts\python.exe tools\build.py
~~~

The build stages the app in a temporary directory, compiles the C# launcher, and writes `dist/UniMail-Windows-x64.zip`. The ZIP contains the Python runtime, time-zone data, frontend assets and English startup instructions. The source checkout works independently of any existing installation.

For interactive development without using your everyday mailbox, run the web UI host with a separate data directory. Headless mode omits the native tray and leaves the server in the foreground.

~~~powershell
.\.venv\Scripts\python.exe UniMail\app\main.py --headless --data-dir .dev-profile
~~~

From another PowerShell window in the repository root, open the local session.

~~~powershell
Start-Process (Get-Content .dev-profile\session.json -Raw | ConvertFrom-Json).url
~~~

A custom data directory gets a separate SQLite database and a separate Windows Credential Manager namespace. Leave the account and API fields empty for an offline preview. The normal desktop launch uses the current user's UniMail profile. The session URL grants access to the local UI while the host is running. Use **Settings → Quit** to stop the host.

## Exercise the packaged UI

Build the ZIP first. The optional smoke test needs Node.js, Playwright and Microsoft Edge. PowerShell example for an x64 Windows installation with Edge in its usual location:

~~~powershell
npm install --no-save --package-lock=false playwright
$env:UNIMAIL_TEST_NODE = (Get-Command node).Source
$env:UNIMAIL_TEST_PLAYWRIGHT = (Resolve-Path node_modules/playwright).Path
$env:UNIMAIL_TEST_EDGE = Join-Path ${env:ProgramFiles(x86)} 'Microsoft/Edge/Application/msedge.exe'
.\.venv\Scripts\python.exe tests\portable_smoke.py
~~~

The test extracts the ZIP into a temporary directory, seeds synthetic mail, runs the actual executable and drives the UI. It checks read indicators, calendar changes, draft editing, reopening the window, attachments, languages, backup and restore. To exercise native tray behavior, run `tests/background_smoke.py` with the same environment in an interactive Windows session.

## Find the code

| Area | Entry points |
| --- | --- |
| Local host and settings | [main.py](UniMail/app/main.py) starts the worker, local HTTP API and tray. [vault.py](UniMail/app/vault.py) accesses per-user credentials |
| Incoming mail and read status | [sync.py](UniMail/app/sync.py) fetches with IMAP and reconciles flags. [background.py](UniMail/app/background.py) handles IDLE, explicit read writes and sent-folder retries |
| MIME, analysis and calendar decisions | [Calendar rules guide](docs/calendar-rules.md), including the worked example for adapting thesis talks to company meetings |
| Drafts, replies and delivery | [outgoing.py](UniMail/app/outgoing.py). Check delivery state before retrying SMTP when acknowledgement is uncertain |
| User interface | [app.js](UniMail/app/ui/app.js) handles navigation and badges. [mailbox.js](UniMail/app/ui/mailbox.js) owns list filters and in-window reading position. [locale.js](UniMail/app/ui/locale.js) contains the three interface languages |
| Desktop and packaging | [Launcher.cs](tools/Launcher.cs), [Tray.cs](tools/Tray.cs) and [build.py](tools/build.py) |

Keep the default Notifications counter consistent with its list filter. Opening mail marks it read, while reading a time proposal leaves it pending. Closing the window to the tray discards the in-window scroll position. A calendar decision affects the local calendar and sends no RSVP.

## Where a second mail provider would fit

Additional providers are planned for the next release. Current connections use the University of Stuttgart servers and a single configured account.

- **Settings and credentials.** `App.save` in [main.py](UniMail/app/main.py) validates university addresses. [settings.js](UniMail/app/ui/settings.js) renders the account fields and current server. Extend both when adding a provider preset or login method.
- **Receiving.** `inbox` in [sync.py](UniMail/app/sync.py) uses a fixed IMAP server and the local part of the email address as the login name. `fetch_new` stores one active account’s UID cursor. Independent accounts will need separate cursors, UID validity and polling state.
- **Sending.** `Outbox.submit` in [outgoing.py](UniMail/app/outgoing.py) selects SMTP over implicit TLS and uses a short username. Check authentication, sent-folder discovery and which account owns a reply or draft.
- **Storage and background tasks.** Incoming messages already have an account field. `Store.snapshot` currently presents one combined local collection. [background.py](UniMail/app/background.py) and the scheduler in [main.py](UniMail/app/main.py) consume one selected account. Test that reading a message or retrying a sent-folder copy targets its original mailbox.

## Publish the first GitHub release

Create an empty GitHub repository under the account you intend to use. From **this repository's root**, inspect the tracked files and connect the remote. Replace `YOUR-OWNER` with your GitHub account or organization.

~~~powershell
git status
git ls-files
git remote add origin https://github.com/YOUR-OWNER/unimail-calendar.git
git push -u origin main
~~~

Use this English description for the repository’s **About** field:

> A Windows email client for University of Stuttgart accounts. It adds confirmed meetings and thesis presentations to a local calendar and flags proposed times for review. Support for additional email providers is planned for the next release.

For a downloadable release, build and test a clean checkout of the commit you intend to publish. Create a Git tag for that commit, then attach the tested `dist/UniMail-Windows-x64.zip` to its GitHub Release. Repository source and downloadable Windows packages can then be traced to the same revision.
