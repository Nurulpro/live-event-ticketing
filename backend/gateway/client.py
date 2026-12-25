from .models import Charge


def create_charge(ref: str, amount_bdt: int, return_url: str) -> str:
    """What a merchant would call over HTTP: registers a charge and returns its pay page."""
    Charge.objects.get_or_create(ref=ref, defaults={"amount_bdt": amount_bdt, "return_url": return_url})
    return f"/gateway/pay/{ref}"
