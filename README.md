# Welcome to Coruscant Health Administration
***

Live site: https://98-86-228-226.sslip.io

Source code and CI/CD runs: https://github.com/zeynalli-snani/Coruscant-Health-Administration

You can sign in with any of these demo accounts. They all use the password `Coruscant-Demo-22`.

| Role | Email | Good place to start |
|---|---|---|
| Patient | patient@cha.test | Talia Venn. Her blood pressure has been coming down for two months |
| Doctor | doctor@cha.test | Dr. Kael Ordo, Talia's cardiologist |
| Doctor | vessa.tarrin@cha.test | Infectious disease. Her patient Orin Dace is getting worse |
| Department | radiology@cha.test | Radiology queue with an open STAT CT scan |
| Department | lab@cha.test | Laboratory queue |
| Emergency services | emergency@cha.test | Quick intake form |
| Administrator | admin@cha.test | Three registrations waiting for approval |

The demo data is rebuilt every night at 03:00 UTC, so feel free to click around and change things.

## Task
The Coruscant Health Administration runs the medcenters of Coruscant. The job was to rebuild its medical management system in Python and Django, with a database, a good interface, tests, cloud hosting and some CI/CD.

Five kinds of people use it, and each needs something different from the same patient record:

- Patients wear a device during the day. They need to get its readings into the system, see them, and read what their doctor tells them.
- Doctors need to see whether a patient is getting better or worse, write a report with advice, and order things like a CT scan or a blood test.
- Departments (radiology, the lab and so on) need a list of orders to work through and a way to send results back.
- Administrators approve new accounts, keep patient and doctor details, and keep the application running and up to date.
- Emergency services need to register a new arrival fast, often before they even know the person's name.

The hard parts were keeping each person inside their own slice of the data, making device readings trustworthy before they reach a doctor, and storing medical documents safely. The subject asks for encryption that follows current security standards.

## Description
### What each person can do

#### Patients
- Register, then wait until an administrator approves the account. Until then the sign-in page tells them they're still waiting.
- Get readings in two ways. They can upload the CSV or JSON file their device exports, or connect the device once and let it send readings to the system on its own, using a personal token.
- See their latest heart rate, blood pressure, glucose, oxygen and temperature. Green means normal, amber means a bit outside the normal range, red means far outside it.
- Look at a chart of any of those values over 7, 30 or 90 days, with the normal range shaded in.
- See an "Is it getting better?" box that compares this week with last week.
- Read their doctor's reports: the assessment, the advice, any prescription and the follow-up date.
- Follow their tests and scans, read the results, download result files, upload their own documents, and message their doctor.

#### Doctors
- Register with their license number, which the administrator checks before approving.
- Get a dashboard that lists their patients with the ones who need attention first. Patients with readings out of range or getting worse are at the top.
- Open a patient's full record: readings, chart, trend, reports, orders, documents and messages.
- Write a report. The patient's condition (improving, stable or worsening) is pre-selected from the readings, and the doctor can change it.
- Order a service: CT scan, PET scan, MRI, X-ray, ultrasound, blood panel, urinalysis, ECG, stress test, vaccination or quarantine screening. Each order goes straight to the right department, with a priority of routine, urgent or STAT.

#### Departments
- See a queue of only their own department's orders. STAT comes first, then urgent, then routine, oldest first within each.
- Mark an order as in progress, then close it with a written result and, if needed, a result file.
- See only what they need about the patient: name, age, allergies and the doctor's notes. They can't open the rest of the record.

#### Administrators
- Approve or reject new patients and doctors. A rejection needs a short reason. When approving a patient, they can assign a doctor right away.
- Create accounts for department staff, emergency crews and other administrators.
- Watch the system on one page:
  - whether the database is up and the schema is up to date
  - which version is running
  - how many readings came in today
  - open orders per department
  - a searchable audit log of who did what and from which IP address
- Fix raw data through the Django data admin when the normal screens don't cover something.

#### Emergency services
- Use a quick intake form where only three things are required: a triage colour (red, orange, yellow or green), a name or a description like "Unknown male", and what happened. An approximate age is fine when there's no birth date.
- Hand the patient straight to a doctor. The form clears after each save, so the next arrival can be entered immediately.

### How the trend is worked out
For each measurement there's a normal range, for example 60 to 100 bpm for heart rate. The app looks at the last 7 days and the 7 days before, and measures how far the readings were from their normal range on average. If they moved closer to normal, that value is improving. If they moved further away, it's worsening. The overall label follows whichever direction most values took. With less than two weeks of data it shows "Not enough data".

### Checking device data
Device readings are checked before anything is saved. A heart rate of 900, a temperature of 60 °C or a date in the future is rejected, and the message says exactly which row is wrong. If one row is bad, nothing from that file is saved, so a doctor never sees half an upload. Readings that are already on file are skipped, so a device can safely send the same data twice.

### Document security
- Every uploaded file is encrypted with AES-256-GCM before it touches the disk. Each file gets its own random key. That key is itself encrypted with a master key that lives only on the server, outside the code and the database. Someone who copies the files or the database still can't read a single document.
- If a stored file is changed, or swapped with another patient's file, the integrity check fails and the download is refused.
- A file must really be what its name says. A program renamed to `scan.pdf` is rejected. Only PDF, PNG, JPG, DICOM, TXT and CSV are allowed, up to 15 MB.
- Only the patient, their care team and administrators can download a document. A department can only read the files attached to its own orders. Every download is written to the audit log.
- The master key can be replaced without re-encrypting any file (`python manage.py rotate_document_keys`).

Other security measures:
- Passwords are stored with Argon2 and must be at least 10 characters long.
- Sessions end after 30 minutes without activity.
- The site is served only over HTTPS, with strict security headers.
- A device token is shown once and only a fingerprint of it is stored.

### Hosting and CI/CD
The app runs on an AWS EC2 server (Ubuntu 24.04, free tier) with PostgreSQL as the database. Gunicorn runs Django, and Caddy sits in front with a free Let's Encrypt HTTPS certificate.

Every push to GitHub runs the pipeline in `.github/workflows/ci.yml`:

1. It runs all 53 unit tests against a real PostgreSQL database. It also checks that the migrations match the models and that the production settings pass Django's security check.
2. If everything passes on `main`, GitHub logs in to AWS with a short-lived token. No passwords or keys are stored in GitHub. It then tells the server to deploy that exact commit.
3. The server installs dependencies, runs the database migrations (this is how the tables are created and upgraded), collects static files and restarts.
4. It checks that the site answers. If it doesn't, it puts the previous version back.
5. The pipeline then confirms that the live site reports the new version.

### Tests
53 unit tests cover:
- registration and approval
- who can see which record
- every role's start page
- CSV, JSON and device uploads, including bad data
- the trend logic
- the full order flow from doctor to department and back
- messaging and emergency intake
- the encryption: tampered files, swapped files, key rotation, and refusing files that aren't what they claim to be

### Project layout
```
accounts/    sign-in, registration, approvals, staff accounts, system page
clinic/      patients, readings, trends, reports, orders, messages, intake, device API
documents/   encrypted document storage
templates/   pages for every role
static/      styles, the chart and small page scripts (no frameworks)
tests/       unit tests
deploy/      server setup, release script and services
.github/     CI/CD pipeline
```

## Installation
You need Python 3.11 or newer.

```
git clone https://github.com/zeynalli-snani/Coruscant-Health-Administration.git
cd Coruscant-Health-Administration
python -m venv .venv
.venv\Scripts\activate          (on macOS or Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

Create a `.env` file next to `manage.py`. Locally it uses SQLite, so only two lines are needed:

```
DJANGO_DEBUG=true
DOCUMENT_ENCRYPTION_KEYS=local:<paste the output of: python manage.py generate_document_key>
```

Then create the tables, load the demo data and start the server:

```
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in with any of the demo accounts above. To run the tests:

```
python manage.py test
```

For production, set the variables from `.env.example`. Point `DATABASE_URL` at PostgreSQL and use a long random `DJANGO_SECRET_KEY`. `deploy/setup.sh` prepares a fresh Ubuntu server. After that, every deploy is a push to `main`.

## Usage
To try every part of the system:

1. Sign in as admin@cha.test and approve Ilsa Norr, assigning her a doctor. Then look at the System page and its audit log.
2. Sign in as vessa.tarrin@cha.test and open Orin Dace. His fever and heart rate climbed over the last few days, and the trend says "Worsening". Write him a report, or order an X-ray.
3. Sign in as radiology@cha.test, open the order, mark it in progress, then close it with a result and a PDF.
4. Sign in as patient@cha.test. See the result under Records, read Dr. Ordo's advice, and send him a message.
5. Sign in as emergency@cha.test and add a new arrival with only the three required fields.

### Uploading readings
Patients can upload a file from the dashboard. A CSV looks like this, and any cell can be left empty when the device didn't measure it:

```
recorded_at,heart_rate,systolic,diastolic,glucose,spo2,temperature,steps
2026-12-14T08:00:00,72,118,76,96,98,36.7,1200
2026-12-14T12:00:00,80,121,79,132,97,36.9,5400
```

### Connecting a device
On the Device page a patient creates a token. The device then sends JSON like this:

```
curl -X POST https://98-86-228-226.sslip.io/api/device/readings/ \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '[{"recorded_at": "2026-12-14T08:00:00Z", "heart_rate": 72, "spo2": 98}]'
```

The answer says how many readings were saved and how many were already there, for example `{"created": 1, "duplicates": 0}`.

### The Core Team
hajibala_n

<span><i>Made at <a href='https://qwasar.io'>Qwasar SV -- Software Engineering School</a></i></span>
<span><img alt='Qwasar SV -- Software Engineering School's Logo' src='https://storage.googleapis.com/qwasar-public/qwasar-logo_50x50.png' width='20px' /></span>
