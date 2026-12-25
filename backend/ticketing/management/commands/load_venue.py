import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User
from ticketing.models import Event
from ticketing.services.venues import load_venue


class Command(BaseCommand):
    help = "Loads an event with its venue, prices, limits and promotions from a JSON file ('-' reads stdin)."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--organizer", required=True, help="Email of an organizer account")
        parser.add_argument(
            "--slug", help="Load a copy under another slug, for example an empty venue to test"
        )

    def handle(self, *args, file, organizer, slug, **options):
        data = json.loads(sys.stdin.read() if file == "-" else Path(file).read_text(encoding="utf-8"))
        if slug:
            data |= {"slug": slug, "name": f"{data['name']} ({slug})"}
        owner = User.objects.filter(email=organizer.lower(), role=User.Role.ORGANIZER).first()
        if owner is None:
            raise CommandError(f"No organizer has the email {organizer}.")
        if Event.objects.filter(slug=data["slug"]).exists():
            raise CommandError(f"The event {data['slug']} exists already. Use --slug to load a copy.")
        event = load_venue(data, owner)
        self.stdout.write(f"Loaded {event.name} (id {event.id}) with {event.seats.count()} seats.")
