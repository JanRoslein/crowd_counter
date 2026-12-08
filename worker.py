from app import create_app
from app.tasks import celery

# Ensure Flask app context is available for tasks that use it
app = create_app()
