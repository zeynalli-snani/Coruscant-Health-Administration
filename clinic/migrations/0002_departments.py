from django.db import migrations

DEPARTMENTS = [
    ("Radiology", "radiology", "CT, PET, MRI, X-ray and ultrasound imaging"),
    ("Laboratory", "laboratory", "Blood panels, urinalysis and pathology"),
    ("Cardiology", "cardiology", "ECG and cardiac stress testing"),
    ("Infectious Disease", "infectious-disease", "Vaccinations and quarantine screening"),
]


def create_departments(apps, schema_editor):
    Department = apps.get_model("clinic", "Department")
    for name, slug, description in DEPARTMENTS:
        Department.objects.update_or_create(slug=slug, defaults={"name": name, "description": description})


def remove_departments(apps, schema_editor):
    apps.get_model("clinic", "Department").objects.filter(slug__in=[d[1] for d in DEPARTMENTS]).delete()


class Migration(migrations.Migration):
    dependencies = [("clinic", "0001_initial")]

    operations = [migrations.RunPython(create_departments, remove_departments)]
