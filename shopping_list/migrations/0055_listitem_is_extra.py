from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('shopping_list', '0054_family_is_solo'),
    ]

    operations = [
        migrations.AddField(
            model_name='listitem',
            name='is_extra',
            field=models.BooleanField(default=False),
        ),
    ]
