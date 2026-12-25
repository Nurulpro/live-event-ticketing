from . import clock


class ServerTimeMiddleware:
    """Tells the browser the server time (ms), so that a countdown never trusts the device clock."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["X-Server-Time"] = str(int(clock.now().timestamp() * 1000))
        return response
