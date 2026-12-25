from rest_framework import authentication


class SessionAuthentication(authentication.SessionAuthentication):
    """Answers 401, not 403, when nobody is signed in."""

    def authenticate_header(self, request):
        return "Session"
