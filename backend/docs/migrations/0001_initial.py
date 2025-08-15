from django.db import migrations, models
import uuid
import django.contrib.postgres.fields
from django.conf import settings


class Migration(migrations.Migration):
	initial = True

	dependencies = [
		migrations.swappable_dependency(settings.AUTH_USER_MODEL),
	]

	operations = [
		migrations.CreateModel(
			name='Document',
			fields=[
				('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
				('title', models.CharField(max_length=255)),
				('scope', models.CharField(max_length=16, choices=[('global', 'Global'), ('personal', 'Personal')], default='global')),
				('mime_type', models.CharField(max_length=128, blank=True, default='')),
				('size_bytes', models.BigIntegerField(default=0)),
				('sha256', models.CharField(max_length=64, db_index=True)),
				('tags', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=64), size=None, default=list, blank=True)),
				('metadata', models.JSONField(default=dict, blank=True)),
				('openai_file_id', models.CharField(max_length=128, blank=True, default='')),
				('openai_vector_store_id', models.CharField(max_length=128, blank=True, default='')),
				('status', models.CharField(max_length=16, choices=[('uploaded', 'Uploaded'), ('indexed', 'Indexed'), ('failed', 'Failed')], default='uploaded')),
				('created_at', models.DateTimeField(auto_now_add=True)),
				('updated_at', models.DateTimeField(auto_now=True)),
				('owner', models.ForeignKey(null=True, blank=True, on_delete=models.deletion.CASCADE, related_name='documents', to=settings.AUTH_USER_MODEL)),
			],
		),
		migrations.AddIndex(
			model_name='document',
			index=models.Index(fields=['owner', 'created_at'], name='docs_doc_own_created_idx'),
		),
		migrations.CreateModel(
			name='VectorStoreBinding',
			fields=[
				('id', models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
				('scope', models.CharField(max_length=16, choices=[('global', 'Global'), ('personal', 'Personal')])),
				('vector_store_id', models.CharField(max_length=128, unique=True)),
				('created_at', models.DateTimeField(auto_now_add=True)),
				('owner', models.ForeignKey(null=True, blank=True, on_delete=models.deletion.CASCADE, related_name='vector_stores', to=settings.AUTH_USER_MODEL)),
			],
		),
		migrations.AddConstraint(
			model_name='vectorstorebinding',
			constraint=models.UniqueConstraint(fields=['scope', 'owner'], name='unique_scope_owner_store'),
		),
	]
