# UniMail Calendar

[简体中文](README.zh-CN.md)

UniMail Calendar is a portable Windows email client for University of Stuttgart accounts. It puts confirmed appointments and thesis presentations on a local calendar. Suggested meeting times stay in a review list until you decide, and announcements stay in the inbox.

## Getting started

1. Extract the entire Windows x64 release ZIP and open `UniMail.exe`. Keep the `app` and `runtime` folders beside it. To build a ZIP from this repository, follow the [developer instructions](CONTRIBUTING.md#build-the-windows-package).
2. Open **Settings** (设置 on first launch) and select English, German or Chinese. You can create calendar events before connecting an account.
3. Enter your University of Stuttgart mailbox address and password, test the connection, and choose **Sync now**. The first import covers 30 days by default.
4. For emails that need language interpretation, enter your own OpenAI API key in Settings. Calendar data and local rules handle recognized messages directly. Messages that need a key keep their original content and can be retried later.

## How mail appears

| Mail | Where to find it |
| --- | --- |
| A confirmed supervisor appointment or dated thesis presentation | In the calendar, with a link to the original message |
| A suggestion offering one or more times | In **Proposed dates**. Choose a time or dismiss the proposal locally |
| An optional invitation | In **Notifications**, with an add-to-calendar action when a time is available |
| A deadline or expiry date | In the mail list with a date label |
| A confirmed reschedule | The updated event and a faded, struck-through entry at its previous time |

The sidebar counts unread notifications and unresolved proposals separately. Opening the original email syncs its read status. Reading a proposal leaves it pending. You can also add, edit and delete events manually.

Compose, reply, reply all or forward with attachments. Drafts are stored on this PC. After the SMTP server accepts a message, the app saves a copy in the university sent folder. Closing the window keeps the app in the system tray for incoming mail. Right-click the tray icon to quit. The app starts manually.

## Data and privacy

Original messages, attachments, calendar entries and drafts are stored in SQLite under `%LOCALAPPDATA%\UniMail Calendar`. Windows Credential Manager holds the mailbox password and API key. Backups contain mail and attachments, so keep them private. When moving to another PC, restore your backup and enter the credentials on that PC.

When AI analysis is needed, the app sends excerpts of the subject, body, relevant earlier messages and parsed calendar fields to the OpenAI API. It masks recognizable password patterns and links. Attachments are stored locally. The UI preserves the original language of the mail.

## Roadmap

**Next release — Additional email providers.** Add support for other IMAP/SMTP accounts while keeping the University of Stuttgart preset for quick setup. The current version supports one configured university mailbox.

## Development

- [Build, test and publish the Windows app](CONTRIBUTING.md)
- [Maintain calendar classification and adapt the university rules to a workplace](docs/calendar-rules.md)
- [Find the current mailbox-provider assumptions](CONTRIBUTING.md#where-a-second-mail-provider-would-fit)
