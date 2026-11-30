web: gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 64 --timeout 120 --no-control-socket wsgi:app
migrate: flask --app wsgi db upgrade
