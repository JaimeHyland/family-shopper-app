release: python manage.py migrate
web: daphne -b 0.0.0.0 -p $PORT family_shopping_list.asgi:application