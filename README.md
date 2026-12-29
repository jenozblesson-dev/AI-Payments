# AI Payments

**A payments app for a pensions and investments company. It checks every payment before it goes to the bank, and matches the bank's file with the company's own record each morning. An AI model reads and explains, and a person releases the money.**

Part of [my portfolio](https://jenozblesson-dev.github.io/#payments) of AML and AI projects.

![The home page of the Payments Manager, with the most urgent payment first](screenshots/home-page.png)

> This is a personal project. The company, Fernhaven Wealth, its clients and its bank are made up. No real money moves. The AI makes mistakes, so check what it suggests. It is not financial or legal advice.

## The problem

A payments team sends money to clients and receives money from them. A payment can go to the wrong account or go out twice. Money can arrive without a client number, or come back with a short, unclear note from the bank. Finding out what happened means comparing long lists by hand.

This app does the comparing. Staff only look at what doesn't fit.

## What it does

- **Checks every payment 7 times,** for example the approvals, the bank account, and whether the same payment was sent before.
- **Prepares one list each day.** The Payments Manager looks at it and releases it with one click.
- **Matches every bank line** with the company's record, and shows each difference with a name and a time limit.
- **Finds out who sent money.** Clear cases are booked by fixed rules. For the others, the AI model suggests a client and says why.
- **Reads and explains.** The AI model reads why a payment came back, explains a difference in plain English, and drafts the question to a client.

<img src="how-it-works.png" width="760" alt="Flow chart: an approved payment arrives, the program checks it, a person releases the list, the bank answers, the program matches the bank's file, and a person decides about what doesn't fit, with a suggestion from the AI model">

**What a person decides:** whether a list is sent, who gets money that isn't clear, and what happens after a payment came back. The AI model never sends, books or changes a payment, and never sees a full account number.

## See it work

**Today's list, ready to release**

![Today's list with four payments, the release button and the six release checks](screenshots/todays-list.png)

**Money without a client number**

![Money that arrived without a client number, with the two clients who could have sent it](screenshots/money-in.png)

## Results

These are results on practice cases that were used while building, with made-up data. The AI named the right sender, or rightly said that it wasn't clear, in 18 of 20 cases. It understood why a payment came back in 11 of 12 cases. Its explanations of differences were right in 9 of 10 cases, and its short texts in 14 of 14, both after corrections. The parts without AI, such as the payment checks, the matching and the sums, got every practice case right.

## Limitations

- **It can suggest the wrong client.** A person must check before the money is booked.
- **It uses a small AI model,** so that it fits on a laptop. An answer can take a while.
- **The bank is a small practice program.** The app isn't connected to a real bank and can't send real money.
- **The other company apps are stand-ins in this copy.** The approved withdrawals, the compensation payments and the clients' notes are practice data that comes with the app.
- **It is a demo on one computer.** The main data always stays on 4 January 2027. A test copy inside the app can move to later days.

## At a glance

| | |
| --- | --- |
| **Type** | Payment checks and bank matching, with an AI model for reading and explaining |
| **AI model** | Google's Gemma 4 (`gemma4:e4b`), an open model |
| **Built with** | Python, FastAPI, SQLite and plain web pages |
| **Runs on** | A Windows laptop, with Ollama. No paid service, and no internet after the first download |

## Part of one company

This app is one of six for the same made-up company, Fernhaven Wealth. Five of them pass news to each other, with the CRM in the middle.

![The apps in order: a new client applies in the CRM, Policy admin opens the account, Payments matches the money, the client signs in to the Client portal, the Complaints agent handles a complaint, and the CRM shows the news from all of them](screenshots/apps-together.png)

When a client asks to take money out in the portal, Policy admin handles the request and Payments sends the money.

All five run together on my laptop. This download runs on its own, and practice data takes the place of the other apps.

## My other projects

| Project | What it does |
| --- | --- |
| [Company assistant](https://github.com/jenozblesson-dev/AI-RAG-Assistant) | Answers staff questions from the company's documents, and shows the source |
| [CRM](https://github.com/jenozblesson-dev/AI-CRM) | Keeps one record for each client, reads papers and takes on new clients |
| [Policy admin](https://github.com/jenozblesson-dev/AI-Policy-Admin) | Keeps the accounts, withdrawals and charges, and the money laundering reviews |
| [Client portal](https://github.com/jenozblesson-dev/AI-Client-Portal) | Clients see their account and send requests |
| [Complaints agent](https://github.com/jenozblesson-dev/AI-Complaints-Agent) | Logs complaints, tracks deadlines and prepares the reply |
| [UK AML language model](https://github.com/jenozblesson-dev/AI-UK-AML) | A small language model about UK money laundering rules, trained from scratch. A separate project |

## Run it on your own computer

You need Windows, Python 3.13 and [Ollama](https://ollama.com/).

1. Download this repository.
2. Get the AI model: `ollama pull gemma4:e4b`. This is a download of several gigabytes.
3. In the folder `App/Programs`, run `python -m venv .venv` and then `.venv\Scripts\pip install -r requirements.txt`.
4. Double-click `Start payments.bat`. It also starts the practice bank in a second window, which you find in the taskbar. Keep both windows open. On the first start, one button creates the made-up accounts and shows their passwords once. Note the one for `payments`.
5. Sign in as `payments`. Open "Today's list", press "Close a list now", and then "Release". After a few seconds, reload the page to see the bank's answer.

**To pay money in,** open `http://127.0.0.1:8016` and use the client number `FW2001`. The app books it by itself and shows it under "Done by the AI". Leave the number out, and it waits for a decision under "Money in".

**To see the matching of a whole day,** open "Tests" and press "Make a test copy". Move its clock to 4 January at 13:05, release the list, and then move it to 5 January at 08:30. The result is under "Matching".

**To stop,** close both windows.

## Sources and licence

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). The full list of sources is in `App/Shared/CREDITS.md`. Gemma 4 is used under the Apache 2.0 licence, and is not part of this repository.
