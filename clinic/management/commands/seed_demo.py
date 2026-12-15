import math
import random
from datetime import date, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from clinic.models import AuditEvent, Department, DepartmentStaff, DoctorProfile, Message, Order, Patient, Reading, Report
from documents.models import Document

DEMO_DOMAIN = "cha.test"
DEFAULT_PASSWORD = "Coruscant-Demo-22"

DOCTORS = [
    ("vessa.tarrin", "Vessa", "Tarrin", "Infectious disease", "CHA-MD-40217", "infectious-disease"),
    ("doctor", "Kael", "Ordo", "Cardiology", "CHA-MD-38851", "cardiology"),
    ("mirel.sabe", "Mirel", "Sabe", "Internal medicine", "CHA-MD-41190", None),
]

STAFF = [
    ("radiology", "Dovan", "Hesk", "radiology"),
    ("lab", "Liss", "Arvane", "laboratory"),
    ("cardiology", "Teb", "Morrow", "cardiology"),
    ("infectious", "Yara", "Quell", "infectious-disease"),
]

PATIENTS = [
    {
        "login": "patient",
        "first": "Talia",
        "last": "Venn",
        "born": date(1981, 3, 14),
        "sex": "female",
        "blood": "A+",
        "district": "Uscru District",
        "allergies": "Penicillin",
        "conditions": "Hypertension",
        "doctor": "doctor",
        "profile": "hypertension_improving",
    },
    {
        "login": "orin.dace",
        "first": "Orin",
        "last": "Dace",
        "born": date(1994, 9, 2),
        "sex": "male",
        "blood": "O-",
        "district": "Manarai Heights",
        "allergies": "",
        "conditions": "Suspected Brainworm Rot Type A",
        "doctor": "vessa.tarrin",
        "profile": "infection_worsening",
    },
    {
        "login": "sela.marr",
        "first": "Sela",
        "last": "Marr",
        "born": date(1968, 12, 30),
        "sex": "female",
        "blood": "B+",
        "district": "Coco Town",
        "allergies": "Shellfish",
        "conditions": "Type 2 diabetes",
        "doctor": "mirel.sabe",
        "profile": "diabetes_stable",
    },
    {
        "login": "bren.kalo",
        "first": "Bren",
        "last": "Kalo",
        "born": date(2001, 6, 8),
        "sex": "male",
        "blood": "AB+",
        "district": "Galactic City",
        "allergies": "",
        "conditions": "",
        "doctor": "mirel.sabe",
        "profile": "healthy",
    },
    {
        "login": "jax.pell",
        "first": "Jax",
        "last": "Pell",
        "born": date(1976, 1, 21),
        "sex": "male",
        "blood": "O+",
        "district": "The Works",
        "allergies": "Latex",
        "conditions": "Recovering from pneumonia",
        "doctor": "vessa.tarrin",
        "profile": "recovering",
    },
    {
        "login": "nima.rho",
        "first": "Nima",
        "last": "Rho",
        "born": date(1989, 4, 17),
        "sex": "female",
        "blood": "A-",
        "district": "Federal District",
        "allergies": "",
        "conditions": "Palpitations under review",
        "doctor": "doctor",
        "profile": "palpitations",
    },
]


def email(local):
    return f"{local}@{DEMO_DOMAIN}"


def simple_pdf(title, lines):
    def escape(text):
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    body = ["BT", "/F1 16 Tf", "56 790 Td", f"({escape(title)}) Tj", "/F1 11 Tf", "0 -28 Td", "15 TL"]
    body += [f"({escape(line)}) '" for line in lines]
    body.append("ET")
    stream = "\n".join(body).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    output += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    output += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(output)


def ease(progress):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, progress)))


def vitals_for(profile, progress, hour, rng):
    jitter = rng.gauss
    day_wave = math.sin((hour - 6) / 24 * 2 * math.pi)
    hr = 70 + 6 * day_wave + jitter(0, 3)
    sys_ = 118 + 4 * day_wave + jitter(0, 4)
    dia = 77 + 2 * day_wave + jitter(0, 3)
    glucose = 95 + jitter(0, 8) + (25 if hour in (13, 19) else 0)
    spo2 = 98 + jitter(0, 0.7)
    temp = 36.7 + 0.2 * day_wave + jitter(0, 0.12)

    if profile == "hypertension_improving":
        shift = 1 - ease(progress)
        sys_ += 34 * shift
        dia += 14 * shift
        hr += 6 * shift
    elif profile == "infection_worsening":
        onset = ease((progress - 0.7) / 0.3)
        temp += 1.9 * onset
        hr += 26 * onset
        spo2 -= 5 * onset
        sys_ -= 6 * onset
    elif profile == "diabetes_stable":
        glucose += 58 + jitter(0, 14)
        sys_ += 10
    elif profile == "recovering":
        fade = 1 - ease(progress / 0.6)
        temp += 1.4 * fade
        hr += 18 * fade
        spo2 -= 4 * fade
    elif profile == "palpitations":
        if rng.random() < 0.12:
            hr += rng.uniform(30, 55)

    return {
        "heart_rate": int(round(hr)),
        "systolic": int(round(sys_)),
        "diastolic": int(round(dia)),
        "glucose": Decimal(str(round(max(55, glucose), 1))),
        "spo2": int(round(min(100, spo2))),
        "temperature": Decimal(str(round(temp, 1))),
        "steps": max(0, int(rng.gauss(1800 if hour < 10 else 4200, 900))),
    }


class Command(BaseCommand):
    help = "Fill the database with demo accounts and 60 days of patient data"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing clinical data and demo accounts first")
        parser.add_argument("--password", default=DEFAULT_PASSWORD)
        parser.add_argument("--days", type=int, default=60)

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            self.reset()
        elif User.objects.filter(email=email("admin")).exists():
            self.stdout.write("Demo data already exists. Use --reset to rebuild it.")
            return
        self.rng = random.Random(22)
        self.password = options["password"]
        self.now = timezone.now().replace(second=0, microsecond=0)
        departments = {d.slug: d for d in Department.objects.all()}

        admin = self.user("admin", "Harribore", "Onuta", User.Role.ADMIN, is_staff=True, is_superuser=True)
        doctors = {}
        for login, first, last, specialty, license_number, department in DOCTORS:
            user = self.user(login, first, last, User.Role.DOCTOR, reviewed_by=admin)
            doctors[login] = DoctorProfile.objects.create(
                user=user, specialty=specialty, license_number=license_number, department=departments.get(department)
            )
        staff = {}
        for login, first, last, slug in STAFF:
            user = self.user(login, first, last, User.Role.DEPARTMENT, reviewed_by=admin)
            DepartmentStaff.objects.create(user=user, department=departments[slug])
            staff[slug] = user
        emergency = self.user("emergency", "Corran", "Vel", User.Role.EMERGENCY, reviewed_by=admin)

        patients = {}
        for spec in PATIENTS:
            user = self.user(spec["login"], spec["first"], spec["last"], User.Role.PATIENT, reviewed_by=admin)
            patient = Patient.objects.create(
                user=user,
                first_name=spec["first"],
                last_name=spec["last"],
                date_of_birth=spec["born"],
                sex=spec["sex"],
                blood_type=spec["blood"],
                district=spec["district"],
                allergies=spec["allergies"],
                conditions=spec["conditions"],
                primary_doctor=doctors[spec["doctor"]],
                phone=f"+0 555 01{self.rng.randint(10, 99)}",
            )
            self.readings(patient, spec["profile"], options["days"])
            patients[spec["login"]] = patient

        self.clinical_history(patients, doctors, staff, departments)
        self.emergency_intakes(emergency, doctors)
        self.pending_registrations()
        self.audit_trail(admin, doctors, patients, emergency)
        self.stdout.write(self.style.SUCCESS(f"Demo data ready. Every demo account uses the password '{self.password}'."))

    def reset(self):
        Document.objects.all().delete()
        AuditEvent.objects.all().delete()
        Message.objects.all().delete()
        Report.objects.all().delete()
        Order.objects.all().delete()
        Reading.objects.all().delete()
        Patient.objects.all().delete()
        DepartmentStaff.objects.all().delete()
        DoctorProfile.objects.all().delete()
        User.objects.filter(is_superuser=False).delete()
        User.objects.filter(email__endswith=f"@{DEMO_DOMAIN}").delete()

    def user(self, login, first, last, role, status=User.Status.APPROVED, reviewed_by=None, **extra):
        user = User.objects.create_user(
            email=email(login),
            password=self.password,
            first_name=first,
            last_name=last,
            role=role,
            status=status,
            reviewed_by=reviewed_by,
            reviewed_at=self.now - timedelta(days=70) if status == User.Status.APPROVED else None,
            **extra,
        )
        User.objects.filter(pk=user.pk).update(date_joined=self.now - timedelta(days=75 if status == User.Status.APPROVED else self.rng.randint(0, 2)))
        return user

    def readings(self, patient, profile, days):
        rows = []
        start = self.now - timedelta(days=days)
        for day in range(days + 1):
            for hour in (7, 13, 19, 23):
                moment = (start + timedelta(days=day)).replace(hour=hour, minute=self.rng.randint(0, 25))
                if moment > self.now or self.rng.random() < 0.06:
                    continue
                values = vitals_for(profile, day / days, hour, self.rng)
                if hour == 23:
                    values["glucose"] = None
                    values["steps"] = None
                rows.append(Reading(patient=patient, recorded_at=moment, source=Reading.Source.DEVICE, **values))
        Reading.objects.bulk_create(rows)

    def at(self, days_ago, hour=10):
        return (self.now - timedelta(days=days_ago)).replace(hour=hour, minute=self.rng.randint(0, 59))

    def backdate(self, obj, moment, **fields):
        type(obj).objects.filter(pk=obj.pk).update(created_at=moment, **fields)

    def clinical_history(self, patients, doctors, staff, departments):
        talia, orin, sela, bren, jax, nima = (patients[k] for k in ("patient", "orin.dace", "sela.marr", "bren.kalo", "jax.pell", "nima.rho"))
        ordo, tarrin, sabe = doctors["doctor"], doctors["vessa.tarrin"], doctors["mirel.sabe"]

        reports = [
            (talia, ordo, 52, "First review of blood pressure", "worsening",
             "Home readings average 150/90 with morning peaks. No signs of organ damage on exam. Heart rate slightly raised.",
             "Cut down on salt and processed food. Walk at least 30 minutes a day. Keep sending readings four times a day so we can see the effect of the medication.",
             "Lisinopril 10 mg once a day, in the morning.", 21),
            (talia, ordo, 24, "Blood pressure follow-up", "improving",
             "Average pressure has come down to about 135/84 over three weeks. Tolerating the medication with no cough or dizziness.",
             "Good progress. Stay on the same dose and keep the evening walks. Try to sleep at regular hours, the late-night readings are the highest.",
             "Continue lisinopril 10 mg.", 21),
            (talia, ordo, 3, "Pressure is now in range", "improving",
             "Seven-day average 124/79. ECG from last week is normal. Heart rate back to resting 68 to 72.",
             "Your pressure is in the normal range now. Keep the medication and the habits that got you here. We'll review again in two months, sooner if you see readings above 140/90 several days in a row.",
             "Continue lisinopril 10 mg. Repeat prescription for 60 days.", 60),
            (orin, tarrin, 9, "Fatigue after travel through Eastport", "stable",
             "Patient came back from Eastport spaceport two weeks ago. Mild fatigue and headaches. Temperature normal, no neurological signs yet. Lives in Manarai Heights where Brainworm Rot Type A cases are up.",
             "Rest, drink plenty of water and keep the device on at night. Tell us straight away if you get a fever, confusion or trouble with your balance.",
             "", 7),
            (orin, tarrin, 1, "Fever and rising heart rate", "worsening",
             "Temperature has risen to 38.5 over four days, resting heart rate up to 95, oxygen saturation dropping to 93 percent. Pattern is consistent with early Brainworm Rot Type A. Blood panel and CT ordered as urgent.",
             "Stay home and avoid contact with others until the results are back. This is a quarantine measure, not a diagnosis. If your oxygen reading drops below 92 or you feel confused, call emergency services right away.",
             "Paracetamol 1 g up to four times a day for fever.", 2),
            (sela, sabe, 30, "Diabetes review", "stable",
             "Glucose averages around 150 mg/dL with peaks after meals. HbA1c last quarter was 7.4 percent. Feet and eyes checked, no problems.",
             "Keep taking metformin with meals. Try to keep carbohydrates at dinner smaller, your evening readings are the highest. Send the readings from your meter every day.",
             "Metformin 1000 mg twice a day.", 30),
            (jax, tarrin, 40, "Pneumonia, start of treatment", "worsening",
             "Fever 38.3, cough, oxygen saturation 94 percent. Chest X-ray shows right lower lobe consolidation.",
             "Take the full course of antibiotics even when you feel better. Rest and drink a lot. Come in if breathing gets harder.",
             "Amoxicillin 1 g three times a day for 7 days. (Patient allergic to latex, not to penicillins.)", 10),
            (jax, tarrin, 12, "Recovery check", "improving",
             "Fever gone for three weeks, saturation back to 97 to 98 percent, heart rate normal. Mild cough remains.",
             "You're recovering well. Build back up to normal activity over the next two weeks. The cough can last a few more weeks.",
             "", 30),
            (nima, ordo, 6, "Palpitations", "stable",
             "Patient reports episodes of a racing heart a few times a week. The device shows short spikes up to 120 bpm at rest. Pressure and oxygen are normal.",
             "Cut down on caffeine and note what you were doing when it happens. We've ordered an ECG and a stress test to rule out a rhythm problem.",
             "", 14),
        ]
        for patient, doctor, days_ago, title, trend, assessment, advice, prescription, follow in reports:
            report = Report.objects.create(
                patient=patient, doctor=doctor, title=title, trend=trend, assessment=assessment,
                recommendations=advice, prescription=prescription, follow_up=(self.now - timedelta(days=days_ago) + timedelta(days=follow)).date(),
            )
            self.backdate(report, self.at(days_ago))

        def order(patient, doctor, service, priority, notes, days_ago, status, result="", hours=26, handler=None, pdf=None):
            dept = departments[Order.SERVICE_DEPARTMENTS[service]]
            item = Order.objects.create(patient=patient, ordered_by=doctor, department=dept, service=service, priority=priority, clinical_notes=notes, status=status, result_summary=result)
            created = self.at(days_ago, 9)
            extra = {}
            if status in (Order.Status.IN_PROGRESS, Order.Status.COMPLETED):
                extra["handled_by"] = handler or staff[dept.slug]
                extra["started_at"] = created + timedelta(hours=2)
            if status == Order.Status.COMPLETED:
                extra["completed_at"] = created + timedelta(hours=hours)
            self.backdate(item, created, **extra)
            if pdf:
                item.refresh_from_db()
                Document.store(
                    patient=patient, order=item, uploaded_by=extra.get("handled_by"), title=f"{item.get_service_display()} result",
                    category=Document.Category.IMAGING if dept.slug == "radiology" else Document.Category.LAB_RESULT,
                    original_name=f"{service}-{patient.record_number}.pdf", content_type="application/pdf",
                    data=simple_pdf(f"Coruscant Health · {item.get_service_display()}", [f"Patient: {patient.full_name} ({patient.record_number})", f"Ordered by: {doctor}", f"Department: {dept}", ""] + pdf),
                )

        order(talia, ordo, "blood_panel", "routine", "Baseline kidney function and electrolytes before starting an ACE inhibitor.", 51, "completed",
              "Creatinine, potassium and sodium all within normal limits. Cholesterol slightly high (LDL 3.6 mmol/L).",
              pdf=["Creatinine 74 umol/L (normal)", "Potassium 4.2 mmol/L (normal)", "Sodium 139 mmol/L (normal)", "LDL cholesterol 3.6 mmol/L (slightly high)"])
        order(talia, ordo, "ecg", "routine", "Check for left ventricular hypertrophy after long-standing hypertension.", 8, "completed",
              "Sinus rhythm at 68 bpm. No signs of hypertrophy or ischaemia. Normal ECG.",
              pdf=["Rhythm: sinus, 68 bpm", "PR 160 ms, QRS 88 ms, QTc 410 ms", "No LVH criteria met", "Conclusion: normal ECG"])
        order(orin, tarrin, "blood_panel", "urgent", "Fever and fatigue after Eastport travel. Rule out Brainworm Rot Type A, check inflammatory markers.", 1, "in_progress")
        order(orin, tarrin, "ct_scan", "stat", "Head CT. Suspected Brainworm Rot Type A, look for early lesions. Patient may be infectious, use quarantine precautions.", 1, "ordered")
        order(orin, tarrin, "quarantine", "urgent", "Home quarantine assessment for patient and household in Manarai Heights.", 1, "ordered")
        order(sela, sabe, "blood_panel", "routine", "Quarterly HbA1c and lipids.", 29, "completed",
              "HbA1c 7.4 percent, unchanged from last quarter. LDL 2.9 mmol/L.", pdf=["HbA1c 7.4 % (target below 7.0)", "Fasting glucose 8.1 mmol/L", "LDL cholesterol 2.9 mmol/L"])
        order(sela, sabe, "urinalysis", "routine", "Yearly check for protein in urine.", 4, "ordered")
        order(jax, tarrin, "xray", "urgent", "Cough and fever, saturation 94 percent. Chest X-ray, look for pneumonia.", 41, "completed",
              "Right lower lobe consolidation consistent with pneumonia. No effusion.", hours=3, pdf=["Chest X-ray, PA and lateral", "Right lower lobe consolidation", "No pleural effusion, heart size normal", "Conclusion: right lower lobe pneumonia"])
        order(jax, tarrin, "xray", "routine", "Follow-up chest X-ray after pneumonia treatment.", 10, "completed",
              "Consolidation has resolved. Lungs clear.", pdf=["Chest X-ray, PA", "Previous right lower lobe consolidation has resolved", "Conclusion: clear lungs"])
        order(nima, ordo, "ecg", "urgent", "Episodes of palpitations, spikes to 120 bpm at rest on her device.", 5, "in_progress")
        order(nima, ordo, "stress_test", "routine", "Exercise stress test to look for exercise-induced arrhythmia.", 5, "ordered")
        order(bren, sabe, "vaccination", "routine", "Yearly vaccination before travel through Eastport spaceport.", 2, "ordered")

        conversations = [
            (talia, [(talia.user, 26, "Hello doctor, I've been on the tablets for three weeks. My morning readings are better but I sometimes feel a bit dizzy when I stand up quickly. Is that normal?"),
                     (ordo.user, 25, "Thanks for telling me. A little dizziness when standing is common in the first weeks while your body adjusts. Stand up slowly and drink enough water. If it gets worse or you faint, let me know straight away."),
                     (talia.user, 4, "The dizziness is gone now and the numbers look much better on the chart!"),
                     (ordo.user, 3, "Great to hear. I've written up your latest review, you can read it under your records.")]),
            (orin, [(orin.user, 2, "My fever went up again last night and I have a headache that doesn't go away. Should I come in?"),
                    (tarrin.user, 1, "I can see it on your readings. I've ordered blood tests and a scan as urgent. Please stay home for now, the department will contact you for the appointment. If you feel confused or have trouble breathing, call emergency services.")]),
            (sela, [(sela.user, 15, "Is it fine to take metformin before the meal instead of with it? I forget sometimes."),
                    (sabe.user, 14, "It's best with the meal or right after, it's easier on the stomach. Setting a reminder on your device might help.")]),
            (nima, [(nima.user, 6, "It happened again while I was sitting at my desk. My device showed 124.")]),
        ]
        for patient, messages in conversations:
            for sender, days_ago, body in messages:
                message = Message.objects.create(patient=patient, sender=sender, body=body)
                self.backdate(message, self.at(days_ago, self.rng.randint(8, 21)))

        Document.store(
            patient=talia, uploaded_by=talia.user, title="Previous prescription from Uscru clinic", category=Document.Category.PRESCRIPTION,
            original_name="uscru-prescription.pdf", content_type="application/pdf",
            data=simple_pdf("Uscru District Clinic · Prescription", [f"Patient: {talia.full_name}", "Amlodipine 5 mg once a day", "Stopped because of ankle swelling", "Signed: Dr. P. Hanlo"]),
        )
        Document.store(
            patient=orin, uploaded_by=orin.user, title="Eastport travel clearance", category=Document.Category.OTHER,
            original_name="eastport-clearance.txt", content_type="text/plain",
            data=f"EASTPORT SPACEPORT HEALTH CLEARANCE\nTraveller: {orin.full_name}\nArrival: 14 days ago\nScreening: passed, no fever at arrival\nNote: arrived through Manarai Heights transit\n".encode(),
        )

    def emergency_intakes(self, emergency, doctors):
        intakes = [
            ("Unknown male", "", None, 40, "red", "Found unconscious at an Eastport landing platform. Breathing, pulse 130.", "", ""),
            ("Ressa", "Tolan", date(1998, 2, 11), None, "orange", "Speeder collision on the Manarai skylane, suspected broken wrist and head cut.", "None known", "Manarai Heights"),
            ("Pim", "Okar", date(2016, 8, 3), None, "yellow", "High fever for two days, rash on the arms. Parents travelled through Eastport last week.", "Peanuts", "Coco Town"),
            ("Hol", "Vantis", date(1952, 11, 25), None, "green", "Fall at home, bruised hip, walking with help.", "Aspirin", "Galactic City"),
        ]
        for index, (first, last, born, age, triage, complaint, allergies, district) in enumerate(intakes):
            patient = Patient.objects.create(
                first_name=first, last_name=last, date_of_birth=born or date(self.now.year - age, 1, 1), triage=triage,
                chief_complaint=complaint, allergies=allergies, district=district, source=Patient.Source.EMERGENCY, created_by=emergency,
                primary_doctor=doctors["vessa.tarrin"] if triage in ("red", "yellow") else None, sex="male" if index in (0, 3) else "female" if index == 1 else "unknown",
            )
            Patient.objects.filter(pk=patient.pk).update(created_at=self.now - timedelta(hours=2 + index * 5))

    def pending_registrations(self):
        user = self.user("ilsa.norr", "Ilsa", "Norr", User.Role.PATIENT, status=User.Status.PENDING)
        Patient.objects.create(user=user, first_name="Ilsa", last_name="Norr", date_of_birth=date(1990, 5, 5), sex="female", district="Manarai Heights", blood_type="B-")
        user = self.user("dax.meroe", "Dax", "Meroe", User.Role.PATIENT, status=User.Status.PENDING)
        Patient.objects.create(user=user, first_name="Dax", last_name="Meroe", date_of_birth=date(1985, 10, 19), sex="male", district="The Works", allergies="Sulfa drugs")
        user = self.user("ren.adari", "Ren", "Adari", User.Role.DOCTOR, status=User.Status.PENDING)
        DoctorProfile.objects.create(user=user, specialty="Neurology", license_number="CHA-MD-44012", department=Department.objects.get(slug="infectious-disease"))

    def audit_trail(self, admin, doctors, patients, emergency):
        events = [
            (admin, "account.approved", "doctor@cha.test (doctor) was approved", None, 70),
            (admin, "account.approved", "patient@cha.test (patient) was approved", patients["patient"], 70),
            (doctors["vessa.tarrin"].user, "order.created", f"CT scan ordered for {patients['orin.dace'].full_name}", patients["orin.dace"], 1),
            (emergency, "patient.intake", "Emergency intake of Unknown male (Red: immediate)", None, 0),
        ]
        for actor, action, summary, patient, days_ago in events:
            event = AuditEvent.objects.create(actor=actor, action=action, summary=summary, patient=patient, ip_address="10.22.0.14")
            AuditEvent.objects.filter(pk=event.pk).update(created_at=self.at(days_ago, 9))
