from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("shopping_list", "0055_listitem_is_extra"),
    ]

    operations = [
        migrations.AddField(
            model_name="shop",
            name="address",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
        migrations.AddField(
            model_name="shop",
            name="starter_branch_key",
            field=models.CharField(blank=True, max_length=64, null=True),
        ),
        migrations.AddConstraint(
            model_name="shop",
            constraint=models.UniqueConstraint(
                fields=("family", "starter_branch_key"),
                name="unique_starter_branch_per_family",
            ),
        ),
    ]
